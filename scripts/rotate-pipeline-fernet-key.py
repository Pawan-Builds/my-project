#!/usr/bin/env python3
"""Safely re-encrypt pipeline registry passwords under a new local Fernet key.

Stop pipeline-service and pipeline-worker first. Production uses KMS and is not
handled by this local Fernet-only helper.
"""
from __future__ import annotations

import argparse
from getpass import getpass
from pathlib import Path
import os
import sys
from urllib.parse import quote_plus

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from _env_tools import load_project_env  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the re-encryption. Without this flag, performs a dry run.")
    parser.add_argument("--key-file", default="secrets/pipeline-secret-encryption-key.next")
    args = parser.parse_args()
    load_project_env(ROOT)
    if os.getenv("APP_ENV", "development").lower() == "production" or os.getenv("PIPELINE_AWS_KMS_KEY_ID"):
        print("Refusing to rotate a production/KMS pipeline database with this Fernet-only tool.", file=sys.stderr)
        return 2
    old_text = getpass("Current PIPELINE_SECRET_ENCRYPTION_KEY: ").strip()
    try:
        old_cipher = Fernet(old_text.encode("ascii"))
    except Exception:
        print("Current key is not a valid Fernet key.", file=sys.stderr)
        return 2
    new_key = Fernet.generate_key()
    new_cipher = Fernet(new_key)
    user = os.getenv("POSTGRES_USER", "byoc")
    password = os.getenv("POSTGRES_PASSWORD", "")
    port = os.getenv("POSTGRES_PORT", "5432")
    url = os.getenv("PIPELINE_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        if not password:
            print("POSTGRES_PASSWORD is missing from .env or PIPELINE_DATABASE_URL was not provided.", file=sys.stderr)
            return 2
        url = f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@127.0.0.1:{port}/pipelines"
    engine = create_engine(url, pool_pre_ping=True)
    key_path = ROOT / args.key_file
    try:
        with engine.connect() as conn:
            rows = conn.execute(text("SELECT id, password_ciphertext FROM pipeline_registry_connections")).all()
        updates = []
        for row_id, stored in rows:
            if not stored:
                continue
            if stored.startswith("kms:"):
                raise RuntimeError("A KMS-encrypted registry password exists; do not use this local Fernet rotator")
            if not stored.startswith("fernet:"):
                raise RuntimeError("An unknown registry password encryption format exists; refusing to skip it")
            plain = old_cipher.decrypt(stored[7:].encode("ascii"))
            updates.append((str(row_id), "fernet:" + new_cipher.encrypt(plain).decode("ascii")))
        print(f"Registry credentials to re-encrypt: {len(updates)}")
        if not args.apply:
            print("Dry run only. No database values changed. Stop pipeline-service and pipeline-worker, back up the pipelines database, then re-run with --apply.")
            return 0
        key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(new_key + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        if input("Type ROTATE to commit: ").strip() != "ROTATE":
            key_path.unlink(missing_ok=True)
            print("Cancelled; no database values changed.")
            return 1
        with engine.begin() as conn:
            for row_id, replacement in updates:
                conn.execute(text("UPDATE pipeline_registry_connections SET password_ciphertext=:value WHERE id=:id"), {"value": replacement, "id": row_id})
        print(f"Rotation complete. Copy the key at {key_path} into the single PIPELINE_SECRET_ENCRYPTION_KEY entry, restart services, then securely delete the .next file.")
        return 0
    except Exception as exc:
        print(f"Rotation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()

if __name__ == "__main__":
    raise SystemExit(main())
