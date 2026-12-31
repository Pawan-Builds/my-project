#!/usr/bin/env python3
"""Restore a verified PostgreSQL backup into an explicitly empty test database."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

try:
    from .backup_platform_database import BackupError, parse_database_url, run_checked, sha256_file
except ImportError:  # Direct CLI execution places the scripts directory on sys.path.
    from backup_platform_database import BackupError, parse_database_url, run_checked, sha256_file


def restore_test(
    manifest_path: Path,
    target_url: str,
    target_url_env: str,
    confirm_empty: bool,
    age_identity_path: str | None = None,
) -> Path:
    if not confirm_empty:
        raise BackupError("Pass --confirm-empty only after creating a dedicated empty restore-test database")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != "byoc.postgresql-backup.v1":
        raise BackupError("Unsupported backup manifest format")
    filename = manifest.get("file_name")
    if not isinstance(filename, str) or Path(filename).name != filename:
        raise BackupError("Backup manifest contains an unsafe file name")
    dump_path = manifest_path.parent / filename
    if not dump_path.is_file():
        raise BackupError("Backup archive referenced by the manifest is missing")
    actual_sha = sha256_file(dump_path)
    if not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("sha256", ""))) or actual_sha != manifest["sha256"]:
        raise BackupError("Backup SHA-256 does not match its manifest")

    database, pg_env = parse_database_url(target_url)
    plaintext_temp: Path | None = None
    restore_archive = dump_path
    try:
        if manifest.get("encryption") == "age":
            if not age_identity_path:
                raise BackupError("This backup is age-encrypted; provide an age identity file")
            fd, name = tempfile.mkstemp(prefix="byoc-restore-", suffix=".dump", dir=manifest_path.parent)
            os.close(fd)
            plaintext_temp = Path(name)
            os.chmod(plaintext_temp, 0o600)
            run_checked(["age", "--decrypt", "--identity", age_identity_path,
                         "--output", str(plaintext_temp), str(dump_path)], env=pg_env, timeout=3600)
            restore_archive = plaintext_temp
        elif manifest.get("encryption") not in {None, "none"}:
            raise BackupError("Unsupported backup encryption format")

        # This tool never uses pg_restore --clean and refuses populated targets.
        count_sql = "SELECT count(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')"
        count_result = run_checked(["psql", "--no-password", "--no-psqlrc", "--tuples-only", "--no-align",
                                    "--set=ON_ERROR_STOP=1", "--command", count_sql], env=pg_env, timeout=60)
        try:
            existing_tables = int(count_result.stdout.strip())
        except ValueError as exc:
            raise BackupError("Could not establish whether the restore target is empty") from exc
        if existing_tables != 0:
            raise BackupError("Restore target is not empty; refusing to overwrite existing data")

        run_checked(["pg_restore", "--list", str(restore_archive)], env=pg_env, timeout=120)
        run_checked(["pg_restore", "--exit-on-error", "--no-owner", "--no-acl",
                     "--single-transaction", "--dbname", database, str(restore_archive)], env=pg_env)
        run_checked(["psql", "--no-password", "--no-psqlrc", "--set=ON_ERROR_STOP=1",
                     "--command", "SELECT 1"], env=pg_env, timeout=60)
        verify = run_checked(["psql", "--no-password", "--no-psqlrc", "--tuples-only", "--no-align",
                              "--set=ON_ERROR_STOP=1", "--command", count_sql], env=pg_env, timeout=60)
        try:
            restored_count = int(verify.stdout.strip())
        except ValueError as exc:
            raise BackupError("Could not verify the restored user-table count") from exc
        expected_count = int(manifest.get("source_user_table_count", -1))
        if restored_count != expected_count:
            raise BackupError(f"Restore verification failed: expected {expected_count} user tables, found {restored_count}")

        evidence_path = manifest_path.parent / f"restore-evidence-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        evidence = {
            "format": "byoc.postgresql-restore-evidence.v1",
            "restored_at": datetime.now(timezone.utc).isoformat(),
            "source_backup_manifest": manifest_path.name,
            "source_backup_sha256": actual_sha,
            "target_database_name": database,
            "target_database_url_env": target_url_env,
            "restored_user_table_count": restored_count,
            "verification": "pg_restore completed in a single transaction; SELECT 1 passed; user-table count matched source manifest",
            "status": "passed",
        }
        temp = evidence_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temp, 0o600)
        os.replace(temp, evidence_path)
        os.chmod(evidence_path, 0o600)
        return evidence_path
    finally:
        if plaintext_temp is not None:
            plaintext_temp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--target-database-url-env", default="RESTORE_TEST_DATABASE_URL")
    parser.add_argument("--confirm-empty", action="store_true")
    parser.add_argument("--age-identity-env", help="Environment variable containing the age identity file path")
    args = parser.parse_args()
    try:
        target_url = os.environ.get(args.target_database_url_env, "")
        if not target_url:
            raise BackupError(f"Environment variable {args.target_database_url_env} is empty")
        identity_path = os.environ.get(args.age_identity_env, "") if args.age_identity_env else None
        if args.age_identity_env and not identity_path:
            raise BackupError(f"Environment variable {args.age_identity_env} is empty")
        result = restore_test(
            args.manifest, target_url, args.target_database_url_env, args.confirm_empty,
            age_identity_path=identity_path or None,
        )
        print(f"Restore test succeeded; evidence written to {result}")
        return 0
    except (BackupError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Restore test failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
