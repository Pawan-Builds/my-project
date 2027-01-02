#!/usr/bin/env python3
"""Run the mandatory v0.28 PostgreSQL integration gate safely.

If BYOC_PROVISIONING_TEST_DATABASE_URL is supplied (CI), the caller owns that
already-migrated disposable database and the test is run against it.

For local runs, this helper starts only the Compose PostgreSQL service, creates
an unpredictable one-off database, applies provisioning migrations 0001-0009,
runs the real PostgreSQL test, and drops only the database it created. It never
uses or modifies the application's existing `provisioning` database.
"""
from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DIR = ROOT / "services" / "provisioning-service" / "migrations"
TEST_PATH = ROOT / "services" / "provisioning-service" / "tests" / "test_postgres_execution_safety_v028.py"
DATABASE_NAME_RE = re.compile(r"^byoc_prov_test_[a-f0-9]{20}$")


class GateError(RuntimeError):
    pass


def new_database_name(token: str | None = None) -> str:
    suffix = token or secrets.token_hex(10)
    if not re.fullmatch(r"[a-f0-9]{20}", suffix):
        raise ValueError("temporary database token must be 20 lowercase hexadecimal characters")
    return f"byoc_prov_test_{suffix}"


def parse_published_port(output: str) -> int:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines:
        raise GateError("Docker Compose did not publish PostgreSQL port 5432")
    match = re.search(r":(\d+)$", lines[-1])
    if not match:
        raise GateError(f"Could not parse Docker Compose PostgreSQL port mapping: {lines[-1]!r}")
    port = int(match.group(1))
    if not 1 <= port <= 65535:
        raise GateError("Published PostgreSQL port is outside the valid TCP port range")
    return port


def build_database_url(*, username: str, password: str, port: int, database: str) -> str:
    return URL.create(
        "postgresql+psycopg",
        username=username,
        password=password,
        host="127.0.0.1",
        port=port,
        database=database,
    ).render_as_string(hide_password=False)


def migration_paths() -> list[Path]:
    raw_limit = os.getenv("BYOC_PROVISIONING_MIGRATION_MAX", "9").strip()
    try:
        migration_max = int(raw_limit)
    except ValueError as exc:
        raise GateError("BYOC_PROVISIONING_MIGRATION_MAX must be a positive integer") from exc
    if not 1 <= migration_max <= 9999:
        raise GateError("BYOC_PROVISIONING_MIGRATION_MAX must be between 1 and 9999")
    all_paths = sorted(MIGRATION_DIR.glob("*.sql"))
    paths = [path for path in all_paths if re.match(r"^\d{4}_", path.name)
             and int(path.name[:4]) <= migration_max]
    names = [path.name for path in paths]
    expected = [f"{number:04d}_" for number in range(1, migration_max + 1)]
    missing = [prefix for prefix in expected if not any(name.startswith(prefix) for name in names)]
    if missing:
        raise GateError("Provisioning PostgreSQL gate cannot run; missing migrations: " + ", ".join(missing))
    if len(paths) != migration_max:
        raise GateError("Provisioning PostgreSQL migration chain contains unexpected duplicate or out-of-order migration numbers")
    return paths


def _run(args: Sequence[str], *, input_text: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            list(args), cwd=ROOT, input=input_text, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False,
        )
    except FileNotFoundError as exc:
        raise GateError(f"Required executable is unavailable: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise GateError(f"Command timed out: {' '.join(args[:4])}") from exc
    if result.returncode != 0:
        # Do not print command environment or database URLs. Keep enough stderr
        # for troubleshooting, but never log connection credentials.
        detail = (result.stderr or result.stdout or "no diagnostic output").strip()
        raise GateError(f"Command failed ({result.returncode}): {' '.join(args[:4])}\n{detail[-4000:]}")
    return result


def _compose(*args: str, input_text: str | None = None, timeout: int = 120) -> str:
    return _run(["docker", "compose", *args], input_text=input_text, timeout=timeout).stdout.strip()


def _compose_env() -> tuple[str, str, str]:
    output = _compose(
        "exec", "-T", "postgres", "sh", "-lc",
        'printf "%s\\n%s\\n%s\\n" "$POSTGRES_USER" "$POSTGRES_PASSWORD" "$POSTGRES_DB"',
    )
    fields = output.splitlines()
    if len(fields) != 3 or not fields[0] or not fields[2]:
        raise GateError("Could not read POSTGRES_USER, POSTGRES_PASSWORD and POSTGRES_DB from the local Compose PostgreSQL container")
    return fields[0], fields[1], fields[2]


def _wait_for_postgres() -> None:
    last_error = "PostgreSQL has not become ready"
    for _ in range(60):
        try:
            _compose(
                "exec", "-T", "postgres", "sh", "-lc",
                f'pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
                timeout=10,
            )
            return
        except GateError as exc:
            last_error = str(exc)
            time.sleep(1)
    raise GateError("Compose PostgreSQL did not become ready within 60 seconds: " + last_error)


def _create_database(database: str) -> None:
    if not DATABASE_NAME_RE.fullmatch(database):
        raise GateError("Refusing to create a database whose name is outside the generated disposable-test pattern")
    _compose(
        "exec", "-T", "-e", f"BYOC_TEST_DB_NAME={database}", "postgres", "sh", "-lc",
        'createdb -U "$POSTGRES_USER" "$BYOC_TEST_DB_NAME"',
    )


def _apply_migrations(database: str) -> None:
    if not DATABASE_NAME_RE.fullmatch(database):
        raise GateError("Refusing to apply migrations to a database outside the generated disposable-test pattern")
    for migration in migration_paths():
        sql = migration.read_text(encoding="utf-8")
        _compose(
            "exec", "-T", "-e", f"BYOC_TEST_DB_NAME={database}", "postgres", "sh", "-lc",
            'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$BYOC_TEST_DB_NAME"',
            input_text=sql,
            timeout=120,
        )
        print(f"PASS applied disposable PostgreSQL migration {migration.name}")


def _drop_database(database: str) -> None:
    if not DATABASE_NAME_RE.fullmatch(database):
        raise GateError("Refusing to drop a database outside the generated disposable-test pattern")
    _compose(
        "exec", "-T", "-e", f"BYOC_TEST_DB_NAME={database}", "postgres", "sh", "-lc",
        'dropdb --if-exists --force -U "$POSTGRES_USER" "$BYOC_TEST_DB_NAME"',
        timeout=60,
    )


def _run_postgres_pytest(database_url: str) -> None:
    parsed_url = make_url(database_url)
    if not parsed_url.drivername.startswith("postgresql"):
        raise GateError("BYOC_PROVISIONING_TEST_DATABASE_URL must use a PostgreSQL driver; SQLite is not accepted by this release gate")
    environment = os.environ.copy()
    environment["BYOC_PROVISIONING_TEST_DATABASE_URL"] = database_url
    service_path = str(ROOT / "services" / "provisioning-service")
    common_path = str(ROOT / "packages" / "platform-common")
    existing = environment.get("PYTHONPATH", "")
    environment["PYTHONPATH"] = os.pathsep.join(part for part in (service_path, common_path, existing) if part)
    command = [sys.executable, "-m", "pytest", "-q", str(TEST_PATH.relative_to(ROOT))]
    try:
        subprocess.run(command, cwd=ROOT, env=environment, check=True)
    except subprocess.CalledProcessError as exc:
        raise GateError(f"Mandatory real PostgreSQL provisioning test failed with exit code {exc.returncode}") from exc


def run_local_disposable_gate() -> None:
    print("Starting the local Compose PostgreSQL service for an isolated release test...")
    _compose("up", "-d", "postgres", timeout=180)
    _wait_for_postgres()
    user, password, _admin_database = _compose_env()
    port = parse_published_port(_compose("port", "postgres", "5432"))
    database = new_database_name()
    created = False
    try:
        _create_database(database)
        created = True
        _apply_migrations(database)
        database_url = build_database_url(username=user, password=password, port=port, database=database)
        # Fail before pytest with a precise connectivity error, rather than
        # allowing a misleading test skip or an opaque fixture failure.
        engine = create_engine(database_url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
        try:
            with engine.connect() as connection:
                version = connection.execute(text("SHOW server_version_num")).scalar_one()
                if int(version) < 120000:
                    raise GateError("The disposable PostgreSQL release-test instance must be PostgreSQL 12 or newer")
        finally:
            engine.dispose()
        print(f"PASS connected to a disposable PostgreSQL {int(version) // 10000} test database")
        _run_postgres_pytest(database_url)
    finally:
        if created:
            try:
                _drop_database(database)
                print("PASS dropped only the disposable PostgreSQL database created for this test")
            except GateError as exc:
                print(f"ERROR: disposable test database cleanup failed: {exc}", file=sys.stderr)
                raise


def main() -> int:
    configured_url = os.getenv("BYOC_PROVISIONING_TEST_DATABASE_URL", "").strip()
    if configured_url:
        print("Using the explicitly configured BYOC_PROVISIONING_TEST_DATABASE_URL for the mandatory PostgreSQL integration test.")
        _run_postgres_pytest(configured_url)
        return 0
    run_local_disposable_gate()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except GateError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "Local automatic setup requires Docker Compose, a healthy Compose `postgres` service, "
            "and its published host port. Alternatively set BYOC_PROVISIONING_TEST_DATABASE_URL "
            "to an already-migrated disposable PostgreSQL database.",
            file=sys.stderr,
        )
        raise SystemExit(2)
