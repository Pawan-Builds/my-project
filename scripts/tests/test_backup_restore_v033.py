from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from scripts import backup_platform_database as backup
from scripts import restore_test_platform_database as restore


def completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def test_database_url_is_converted_to_libpq_environment_without_credential_arguments():
    database, env = backup.parse_database_url(
        "postgresql+psycopg://byoc:p%40ss%3Aword@db.internal:5434/deployments?sslmode=require&connect_timeout=12"
    )
    assert database == "deployments"
    assert env["PGPASSWORD"] == "p@ss:word"
    assert env["PGHOST"] == "db.internal"
    assert env["PGPORT"] == "5434"
    assert env["PGSSLMODE"] == "require"
    assert env["PGCONNECT_TIMEOUT"] == "12"
    assert "p@ss" not in " ".join(env.keys())


def test_backup_is_atomic_private_and_archive_catalogue_verified(tmp_path: Path):
    def fake_run(args, *, env, text, capture_output, check, timeout, shell):
        if args[0] == "pg_dump":
            destination = Path(args[args.index("--file") + 1])
            destination.write_bytes(b"test-postgres-custom-format")
            return completed()
        if args[:2] == ["pg_restore", "--list"]:
            return completed("; Archive created at ...\n; Dump Version: ...\nTABLE public app_records app_records\n")
        if args[0] == "psql":
            return completed("2\n")
        raise AssertionError(args)

    with patch.object(backup.subprocess, "run", side_effect=fake_run):
        manifest_path = backup.create_backup(
            "postgresql://user:password@localhost:5432/appdb", "deployment-db", tmp_path / "backups"
        )
    manifest = json.loads(manifest_path.read_text())
    archive = manifest_path.parent / manifest["file_name"]
    assert manifest["format"] == "byoc.postgresql-backup.v1"
    assert manifest["archive_verification"].startswith("pg_restore --list passed")
    assert manifest["source_user_table_count"] == 2
    assert manifest["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert archive.stat().st_mode & 0o777 == 0o600
    assert manifest_path.stat().st_mode & 0o777 == 0o600
    assert manifest_path.parent.stat().st_mode & 0o777 == 0o700


def test_restore_refuses_nonempty_target_before_running_pg_restore(tmp_path: Path):
    payload = b"verified-backup"
    archive = tmp_path / "appdb.dump"
    archive.write_bytes(payload)
    manifest = {
        "format": "byoc.postgresql-backup.v1", "database_name": "appdb",
        "file_name": archive.name, "sha256": hashlib.sha256(payload).hexdigest(),
        "source_user_table_count": 1,
    }
    manifest_path = tmp_path / "appdb.manifest.json"
    manifest_path.write_text(json.dumps(manifest))

    def fake_run(args, *, env, text, capture_output, check, timeout, shell):
        if args[0] == "psql":
            return completed("1\n")
        raise AssertionError("Restore utility must not run against a non-empty target")

    with patch.object(backup.subprocess, "run", side_effect=fake_run):
        try:
            restore.restore_test(manifest_path, "postgresql://u:p@localhost:5432/target", "RESTORE_URL", True)
        except backup.BackupError as exc:
            assert "not empty" in str(exc)
        else:
            raise AssertionError("Non-empty target was not rejected")


def test_restore_creates_evidence_only_after_successful_restore_and_table_count_match(tmp_path: Path):
    payload = b"verified-backup"
    archive = tmp_path / "appdb.dump"
    archive.write_bytes(payload)
    manifest = {
        "format": "byoc.postgresql-backup.v1", "database_name": "appdb",
        "file_name": archive.name, "sha256": hashlib.sha256(payload).hexdigest(),
        "source_user_table_count": 2,
    }
    manifest_path = tmp_path / "appdb.manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    psql_calls = 0
    restore_calls = 0

    def fake_run(args, *, env, text, capture_output, check, timeout, shell):
        nonlocal psql_calls, restore_calls
        if args[0] == "psql":
            psql_calls += 1
            if "--tuples-only" in args:
                return completed("0\n" if psql_calls == 1 else "2\n")
            return completed("1\n")
        if args[:2] == ["pg_restore", "--list"]:
            return completed("TABLE public app_records app_records\n")
        if args[0] == "pg_restore":
            restore_calls += 1
            assert "--single-transaction" in args and "--clean" not in args
            return completed()
        raise AssertionError(args)

    with patch.object(backup.subprocess, "run", side_effect=fake_run):
        evidence = restore.restore_test(
            manifest_path, "postgresql://u:p@localhost:5432/restore_target", "RESTORE_TEST_DATABASE_URL", True
        )
    record = json.loads(evidence.read_text())
    assert restore_calls == 1
    assert record["status"] == "passed"
    assert record["restored_user_table_count"] == 2
    assert evidence.stat().st_mode & 0o777 == 0o600


def test_production_backup_refuses_plaintext_when_encryption_is_required(tmp_path: Path):
    try:
        backup.create_backup(
            "postgresql://user:password@localhost:5432/appdb", "appdb", tmp_path,
            require_encryption=True,
        )
    except backup.BackupError as exc:
        assert "refusing to write a plaintext backup" in str(exc)
    else:
        raise AssertionError("A production backup without encryption was accepted")


def test_encrypted_backup_uses_age_and_manifest_hashes_ciphertext(tmp_path: Path):
    def fake_run(args, *, env, text, capture_output, check, timeout, shell):
        if args[0] == "pg_dump":
            Path(args[args.index("--file") + 1]).write_bytes(b"plaintext-dump")
            return completed()
        if args[:2] == ["pg_restore", "--list"]:
            return completed("TABLE public app_records app_records\n")
        if args[0] == "psql":
            return completed("1\n")
        if args[0] == "age":
            Path(args[args.index("--output") + 1]).write_bytes(b"age-encrypted-dump")
            return completed()
        raise AssertionError(args)

    with patch.object(backup.subprocess, "run", side_effect=fake_run):
        manifest_path = backup.create_backup(
            "postgresql://user:password@localhost:5432/appdb", "appdb", tmp_path,
            age_recipient="age1publicrecipient", require_encryption=True,
        )
    manifest = json.loads(manifest_path.read_text())
    archive = manifest_path.parent / manifest["file_name"]
    assert manifest["encryption"] == "age"
    assert archive.suffix == ".age"
    assert manifest["sha256"] == hashlib.sha256(b"age-encrypted-dump").hexdigest()
    assert not list(tmp_path.glob("*.dump"))


def test_encrypted_restore_deletes_temporary_plaintext_even_on_nonempty_target(tmp_path: Path):
    encrypted = b"age-ciphertext"
    archive = tmp_path / "appdb.dump.age"
    archive.write_bytes(encrypted)
    manifest_path = tmp_path / "appdb.manifest.json"
    manifest_path.write_text(json.dumps({
        "format": "byoc.postgresql-backup.v1", "database_name": "appdb",
        "file_name": archive.name, "sha256": hashlib.sha256(encrypted).hexdigest(),
        "source_user_table_count": 1, "encryption": "age",
    }))
    decrypted_paths = []

    def fake_run(args, *, env, text, capture_output, check, timeout, shell):
        if args[0] == "age":
            output = Path(args[args.index("--output") + 1])
            output.write_bytes(b"plaintext-dump")
            decrypted_paths.append(output)
            return completed()
        if args[0] == "psql":
            return completed("2\n")
        raise AssertionError("Restore must stop before invoking pg_restore for a non-empty target")

    with patch.object(backup.subprocess, "run", side_effect=fake_run):
        try:
            restore.restore_test(
                manifest_path, "postgresql://u:p@localhost:5432/target", "RESTORE_URL", True,
                age_identity_path="/secure/key.txt",
            )
        except backup.BackupError as exc:
            assert "not empty" in str(exc)
        else:
            raise AssertionError("Non-empty target was not rejected")
    assert decrypted_paths and not decrypted_paths[0].exists()
