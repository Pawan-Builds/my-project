#!/usr/bin/env python3
"""Fail-closed, read-only schema and PostgreSQL readiness gate for production.

The required connection variables are BYOC_PROD_DB_URL_<SERVICE>. URLs must be
provided by the operator/secret manager; this tool never accepts them on argv or
writes them to the report. SQLAlchemy metadata is loaded from the actual service
models so the check follows the deployed application schema contract.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {
    "organizations": "services/organization-service/app/db.py",
    "entitlements": "services/entitlements-service/app/db.py",
    "architecture_advisor": "services/architecture-advisor-service/app/db.py",
    "github_integrations": "services/github-integration-service/app/db.py",
    "infrastructure": "services/infrastructure-service/app/db.py",
    "pipelines": "services/pipeline-service/app/db.py",
    "deployments": "services/deployment-service/app/db.py",
    "provisioning": "services/provisioning-service/app/db.py",
}


class GateError(RuntimeError):
    pass


def load_service_metadata(service: str, relative_path: str):
    path = ROOT / relative_path
    if not path.is_file():
        raise GateError(f"Schema model file is missing for {service}")
    module_name = f"_byoc_schema_contract_{service}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise GateError(f"Could not load schema model for {service}")
    module = importlib.util.module_from_spec(spec)
    # SQLAlchemy resolves postponed Mapped[...] annotations through sys.modules.
    # Keep the uniquely named module registered for as long as its metadata lives.
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    base = getattr(module, "Base", None)
    metadata = getattr(base, "metadata", None)
    if metadata is None or not metadata.tables:
        raise GateError(f"No SQLAlchemy schema metadata found for {service}")
    return metadata


def load_schema_contract(service: str, relative_path: str) -> dict[str, set[str]]:
    metadata = load_service_metadata(service, relative_path)
    return {table.name: {column.name for column in table.columns} for table in metadata.sorted_tables}


def inspect_database(
    service: str,
    database_url: str,
    expected_schema: dict[str, set[str]],
    *,
    require_tls: bool = True,
    engine_factory=create_engine,
) -> dict[str, Any]:
    if not database_url.startswith(("postgresql://", "postgresql+psycopg://")):
        raise GateError(f"{service}: production database URL must use PostgreSQL")
    engine: Engine | None = None
    try:
        engine = engine_factory(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 8})
        with engine.connect() as connection:
            details = connection.execute(text(
                "SELECT current_database(), current_setting('server_version_num')::integer, "
                "COALESCE((SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()), false)"
            )).one()
            database_name, server_version_num, tls_enabled = str(details[0]), int(details[1]), bool(details[2])
            if server_version_num < 140000:
                raise GateError(f"{service}: PostgreSQL 14 or newer is required")
            if require_tls and not tls_enabled:
                raise GateError(f"{service}: database connection is not using TLS")
            inspector = inspect(connection)
            available_tables = set(inspector.get_table_names())
            missing_tables = sorted(set(expected_schema) - available_tables)
            missing_columns: dict[str, list[str]] = {}
            for table_name in sorted(set(expected_schema) & available_tables):
                present = {column["name"] for column in inspector.get_columns(table_name)}
                absent = sorted(expected_schema[table_name] - present)
                if absent:
                    missing_columns[table_name] = absent
            if missing_tables or missing_columns:
                raise GateError(
                    f"{service}: schema is behind the release contract; "
                    f"missing_tables={missing_tables}, missing_columns={missing_columns}"
                )
            contract_rows = [f"{table}:{','.join(sorted(columns))}" for table, columns in sorted(expected_schema.items())]
            fingerprint = hashlib.sha256("\n".join(contract_rows).encode()).hexdigest()
            return {
                "service": service,
                "status": "PASS",
                "database_name": database_name,
                "postgres_major": server_version_num // 10000,
                "tls": tls_enabled,
                "required_tables": len(expected_schema),
                "schema_contract_sha256": fingerprint,
            }
    except GateError:
        raise
    except Exception as exc:
        raise GateError(f"{service}: database connection or schema inspection failed ({type(exc).__name__})") from exc
    finally:
        if engine is not None:
            engine.dispose()


def run_gate(*, require_tls: bool = True, environ: dict[str, str] | None = None) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    missing = [service for service in SERVICES if not env.get(f"BYOC_PROD_DB_URL_{service.upper()}")]
    if missing:
        raise GateError("Missing required database connection variables: " + ", ".join(missing))
    checks = []
    for service, relative_path in SERVICES.items():
        contract = load_schema_contract(service, relative_path)
        checks.append(inspect_database(
            service,
            env[f"BYOC_PROD_DB_URL_{service.upper()}"],
            contract,
            require_tls=require_tls,
        ))
    return {
        "format": "byoc.production-database-gate.v1",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "PASS",
        "require_tls": require_tls,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--environment", choices=("production", "staging"), default="production")
    parser.add_argument("--allow-non-tls-for-staging", action="store_true")
    parser.add_argument("--json-report", type=Path)
    args = parser.parse_args(argv)
    if args.allow_non_tls_for_staging and args.environment != "staging":
        parser.error("--allow-non-tls-for-staging is permitted only with --environment staging")
    try:
        report = run_gate(require_tls=not args.allow_non_tls_for_staging)
        for check in report["checks"]:
            print(f"PASS {check['service']}: {check['required_tables']} required tables; PostgreSQL {check['postgres_major']}; TLS={check['tls']}")
        if args.json_report:
            args.json_report.parent.mkdir(parents=True, exist_ok=True)
            temporary = args.json_report.with_name(args.json_report.name + ".tmp")
            temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(temporary, 0o600)
            temporary.replace(args.json_report)
            os.chmod(args.json_report, 0o600)
        print("PASS all production PostgreSQL schema contracts")
        return 0
    except (GateError, OSError) as exc:
        print(f"FAIL DATABASE_RELEASE_GATE: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
