#!/usr/bin/env python3
"""Apply every service SQL migration to isolated temporary PostgreSQL DBs.

The script requires a disposable PostgreSQL admin URL via
BYOC_RELEASE_TEST_ADMIN_DATABASE_URL. It creates uniquely named databases,
creates the service's SQLAlchemy baseline schema, applies the service's ordered
SQL migrations with psql, verifies the final model contract, then drops only
those databases it created. It never connects to a production DB by default.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

try:  # Support both ``python scripts/...py`` and ``python -m scripts...``.
    from scripts.backup_platform_database import parse_database_url
    from scripts.verify_release_databases_v034 import (
        ROOT, SERVICES, GateError, inspect_database, load_schema_contract, load_service_metadata,
    )
except ModuleNotFoundError as exc:
    if exc.name != "scripts":
        raise
    from backup_platform_database import parse_database_url
    from verify_release_databases_v034 import (
        ROOT, SERVICES, GateError, inspect_database, load_schema_contract, load_service_metadata,
    )


class MigrationAcceptanceError(RuntimeError):
    pass


def _validate_admin_url(value: str):
    if not value.startswith(("postgresql://", "postgresql+psycopg://")):
        raise MigrationAcceptanceError("Disposable migration-test admin URL must use PostgreSQL")
    try:
        parsed = make_url(value)
    except Exception as exc:
        raise MigrationAcceptanceError("Disposable migration-test admin URL is invalid") from exc
    if not parsed.host or not parsed.database:
        raise MigrationAcceptanceError("Disposable migration-test admin URL must include host and database")
    return parsed


def _make_database_name(service: str, token: str) -> str:
    safe = re.sub(r"[^a-z0-9_]", "_", service.lower())
    name = f"byoc_v034_{token[:10]}_{safe}"
    if len(name) > 63:
        raise MigrationAcceptanceError("Generated PostgreSQL test database identifier is too long")
    return name


def _run_migration(path: Path, database_url: str, *, timeout: int = 180) -> None:
    _database, pg_env = parse_database_url(database_url)
    pg_env["PGAPPNAME"] = "byoc-v034-migration-acceptance"
    try:
        result = subprocess.run(
            ["psql", "--no-password", "--no-psqlrc", "--set=ON_ERROR_STOP=1", "--file", str(path)],
            text=True, capture_output=True, check=False, timeout=timeout, shell=False, env=pg_env,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise MigrationAcceptanceError(f"PostgreSQL migration utility unavailable or timed out: {path.name}") from exc
    if result.returncode != 0:
        # SQL diagnostics may include data. Do not print them into CI logs.
        raise MigrationAcceptanceError(f"Migration failed for {path.parent.parent.name}/{path.name} (exit {result.returncode})")


def run_acceptance(
    admin_url: str, *, confirm_host: str, confirm_database: str,
    disposable_confirmed: bool, json_report: Path | None = None,
) -> dict[str, Any]:
    admin = _validate_admin_url(admin_url)
    if not disposable_confirmed:
        raise MigrationAcceptanceError(
            "Set BYOC_RELEASE_TEST_INSTANCE_DISPOSABLE=true only for an isolated disposable PostgreSQL instance"
        )
    if not confirm_host or admin.host != confirm_host:
        raise MigrationAcceptanceError("Confirmation host must exactly match the PostgreSQL admin URL host")
    if not confirm_database or admin.database != confirm_database:
        raise MigrationAcceptanceError("Confirmation database must exactly match the PostgreSQL admin URL database")
    admin_engine = create_engine(admin_url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
    token = uuid.uuid4().hex
    created: dict[str, str] = {}
    checks: list[dict[str, Any]] = []
    postgres_major = 0
    failure: Exception | None = None
    cleanup_errors: list[str] = []
    try:
        with admin_engine.connect() as connection:
            server_version_num = int(connection.execute(text("SELECT current_setting('server_version_num')::integer")).scalar_one())
            postgres_major = server_version_num // 10000
            if postgres_major < 14:
                raise MigrationAcceptanceError("PostgreSQL 14 or newer is required for the release migration gate")
        for service, relative_path in SERVICES.items():
            database_name = _make_database_name(service, token)
            quoted_name = '"' + database_name.replace('"', '""') + '"'
            with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql(f"CREATE DATABASE {quoted_name}")
            created[service] = database_name
            database_url = admin.set(database=database_name).render_as_string(hide_password=False)

            metadata = load_service_metadata(service, relative_path)
            engine = create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
            try:
                metadata.create_all(engine, checkfirst=True)
            finally:
                engine.dispose()

            migration_dir = ROOT / Path(relative_path).parent.parent / "migrations"
            migration_files = sorted(migration_dir.glob("*.sql")) if migration_dir.is_dir() else []
            for migration in migration_files:
                _run_migration(migration, database_url)

            contract = load_schema_contract(service, relative_path)
            check = inspect_database(service, database_url, contract, require_tls=False)
            checks.append({**check, "database_name": database_name,
                           "migrations_applied": [item.name for item in migration_files]})
    except Exception as exc:
        failure = exc
    finally:
        for service, database_name in reversed(list(created.items())):
            quoted_name = '"' + database_name.replace('"', '""') + '"'
            try:
                with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                    connection.execute(
                        text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                             "WHERE datname = :database_name AND pid <> pg_backend_pid()"),
                        {"database_name": database_name},
                    )
                    connection.exec_driver_sql(f"DROP DATABASE IF EXISTS {quoted_name}")
            except Exception:
                cleanup_errors.append(database_name)
        admin_engine.dispose()

    if cleanup_errors:
        raise MigrationAcceptanceError(
            "Could not remove temporary migration databases; inspect and drop these isolated test DBs: "
            + ", ".join(cleanup_errors)
        ) from failure
    if failure is not None:
        if isinstance(failure, (MigrationAcceptanceError, GateError, OSError)):
            raise MigrationAcceptanceError(str(failure)) from failure
        raise MigrationAcceptanceError(f"Migration acceptance failed ({type(failure).__name__})") from failure

    report = {
        "format": "byoc.postgresql-migration-acceptance.v1",
        "status": "PASS",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "postgres_host": admin.host,
        "postgres_major_tested": postgres_major,
        "services": checks,
        "temporary_databases_removed": True,
    }
    if json_report:
        json_report.parent.mkdir(parents=True, exist_ok=True)
        temporary = json_report.with_name(json_report.name + ".tmp")
        temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temporary, 0o600)
        temporary.replace(json_report)
        os.chmod(json_report, 0o600)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-url-env", default="BYOC_RELEASE_TEST_ADMIN_DATABASE_URL")
    parser.add_argument("--confirm-host-env", default="BYOC_RELEASE_TEST_ADMIN_HOST_CONFIRM")
    parser.add_argument("--confirm-database-env", default="BYOC_RELEASE_TEST_ADMIN_DATABASE_CONFIRM")
    parser.add_argument("--disposable-env", default="BYOC_RELEASE_TEST_INSTANCE_DISPOSABLE")
    parser.add_argument("--json-report", type=Path, default=Path("artifacts/acceptance/postgres-migrations.json"))
    args = parser.parse_args(argv)
    try:
        admin_url = os.environ.get(args.admin_url_env, "")
        if not admin_url:
            raise MigrationAcceptanceError(f"Set {args.admin_url_env} to a disposable PostgreSQL admin URL")
        report = run_acceptance(
            admin_url,
            confirm_host=os.environ.get(args.confirm_host_env, ""),
            confirm_database=os.environ.get(args.confirm_database_env, ""),
            disposable_confirmed=os.environ.get(args.disposable_env, "").lower() == "true",
            json_report=args.json_report,
        )
        print(f"PASS PostgreSQL migrations and schema validation: {len(report['services'])} isolated service databases")
        return 0
    except (MigrationAcceptanceError, OSError) as exc:
        print(f"FAIL POSTGRES_RELEASE_MIGRATIONS: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
