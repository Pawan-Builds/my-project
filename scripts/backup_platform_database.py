#!/usr/bin/env python3
"""Create and verify a single PostgreSQL custom-format backup.

Credentials are read from an environment variable containing a PostgreSQL URL;
passwords are passed to libpq through PGPASSWORD, never as command arguments.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


class BackupError(RuntimeError):
    pass


def parse_database_url(value: str) -> tuple[str, dict[str, str]]:
    parsed = urlsplit(value.replace("postgresql+psycopg://", "postgresql://", 1))
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname or not parsed.path.strip("/"):
        raise BackupError("A PostgreSQL DATABASE_URL with host and database name is required")
    database = unquote(parsed.path.lstrip("/"))
    if "/" in database or not re.fullmatch(r"[A-Za-z0-9_.-]{1,63}", database):
        raise BackupError("Database name contains unsupported characters")
    query = parse_qs(parsed.query)
    environment = {
        "PGHOST": parsed.hostname,
        "PGPORT": str(parsed.port or 5432),
        "PGDATABASE": database,
        "PGCONNECT_TIMEOUT": query.get("connect_timeout", ["10"])[0],
        "PGAPPNAME": "byoc-platform-backup",
    }
    if parsed.username:
        environment["PGUSER"] = unquote(parsed.username)
    if parsed.password:
        environment["PGPASSWORD"] = unquote(parsed.password)
    elif os.environ.get("PGPASSWORD"):
        environment["PGPASSWORD"] = os.environ["PGPASSWORD"]
    for key in ("sslmode", "sslrootcert", "sslcert", "sslkey"):
        if query.get(key):
            environment[{"sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT",
                         "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY"}[key]] = query[key][0]
    return database, environment


def run_checked(args: list[str], *, env: dict[str, str], timeout: int = 3600) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, env=env, text=True, capture_output=True, check=False,
                                timeout=timeout, shell=False)
    except FileNotFoundError as exc:
        raise BackupError(f"Required PostgreSQL utility is missing: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError(f"PostgreSQL utility timed out: {args[0]}") from exc
    if result.returncode != 0:
        # Do not echo URLs or the credential environment into diagnostic output.
        detail = (result.stderr or result.stdout or "command failed").strip()[-1500:]
        raise BackupError(f"{args[0]} failed (exit {result.returncode}): {detail}")
    return result


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def public_table_count(env: dict[str, str]) -> int:
    sql = "SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')"
    result = run_checked(["psql", "--no-password", "--no-psqlrc", "--tuples-only", "--no-align",
                          "--set=ON_ERROR_STOP=1", "--command", sql], env=env, timeout=60)
    try:
        return int(result.stdout.strip())
    except ValueError as exc:
        raise BackupError("Could not determine the number of user tables in the source database") from exc


def create_backup(database_url: str, database_name: str, output_dir: Path, *, age_recipient: str | None = None, require_encryption: bool = False) -> Path:
    _database, pg_env = parse_database_url(database_url)
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output_dir, 0o700)
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", database_name)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if require_encryption and not age_recipient:
        raise BackupError("Production backups require an age recipient; refusing to write a plaintext backup")
    dump_path = output_dir / (f"{safe_name}_{timestamp}.dump.age" if age_recipient else f"{safe_name}_{timestamp}.dump")
    manifest_path = output_dir / f"{safe_name}_{timestamp}.manifest.json"
    fd, temp_name = tempfile.mkstemp(prefix=f".{safe_name}-", suffix=".dump.tmp", dir=output_dir)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        run_checked(["pg_dump", "--no-password", "--format=custom", "--compress=6",
                     "--no-owner", "--no-acl", "--file", str(temp_path)], env=pg_env)
        os.chmod(temp_path, 0o600)
        # A zero exit from pg_dump is not enough: verify the archive catalogue can be read.
        listing = run_checked(["pg_restore", "--list", str(temp_path)], env=pg_env, timeout=120)
        entries = [line for line in listing.stdout.splitlines() if line.strip() and not line.lstrip().startswith(";")]
        if not entries:
            raise BackupError("pg_restore found no objects in the backup archive")
        table_count = public_table_count(pg_env)
        if age_recipient:
            encrypted_fd, encrypted_name = tempfile.mkstemp(prefix=f".{safe_name}-", suffix=".age.tmp", dir=output_dir)
            os.close(encrypted_fd)
            encrypted_path = Path(encrypted_name)
            try:
                run_checked(["age", "--recipient", age_recipient, "--output", str(encrypted_path), str(temp_path)],
                            env=pg_env, timeout=3600)
                os.chmod(encrypted_path, 0o600)
                os.replace(encrypted_path, dump_path)
            finally:
                encrypted_path.unlink(missing_ok=True)
            temp_path.unlink(missing_ok=True)
        else:
            os.replace(temp_path, dump_path)
        digest = sha256_file(dump_path)
        manifest = {
            "format": "byoc.postgresql-backup.v1",
            "database_name": safe_name,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "file_name": dump_path.name,
            "size_bytes": dump_path.stat().st_size,
            "sha256": digest,
            "source_user_table_count": table_count,
            "archive_catalog_entries": len(entries),
            "archive_verification": "pg_restore --list passed before encryption",
            "encryption": "age" if age_recipient else "none",
        }
        manifest_tmp = manifest_path.with_suffix(".json.tmp")
        manifest_tmp.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(manifest_tmp, 0o600)
        os.replace(manifest_tmp, manifest_path)
        os.chmod(dump_path, 0o600)
        return manifest_path
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True, help="Non-secret logical name, e.g. deployments")
    parser.add_argument("--database-url-env", default="DATABASE_URL", help="Environment variable holding PostgreSQL URL")
    parser.add_argument("--output-dir", default="/var/backups/byoc")
    parser.add_argument("--age-recipient", help="Encrypt the backup to this age recipient (public key)")
    parser.add_argument("--require-encryption", action="store_true", help="Fail unless --age-recipient is provided")
    args = parser.parse_args()
    try:
        url = os.environ.get(args.database_url_env, "")
        if not url:
            raise BackupError(f"Environment variable {args.database_url_env} is empty")
        manifest = create_backup(
            url, args.database_name, Path(args.output_dir).expanduser(),
            age_recipient=args.age_recipient, require_encryption=args.require_encryption,
        )
        print(f"Backup and archive verification succeeded: {manifest}")
        return 0
    except BackupError as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
