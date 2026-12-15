#!/usr/bin/env python3
"""Safely re-encrypt local provisioning artifacts under a new Fernet key.

Stop provisioning-service and provisioning-worker first. This tool is for local
APP_ENV=development/test databases; production uses AWS KMS envelope encryption.
"""
from __future__ import annotations

import argparse
from getpass import getpass
from pathlib import Path
import os
import sys
from urllib.parse import quote_plus

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from _env_tools import load_project_env  # noqa: E402

TABLES = {
    "provisioning_targets": ("id", "external_id_ciphertext"),
    "provisioning_plans": ("id", "encrypted_plan"),
    "provisioning_deliveries": ("id", "callback_token_ciphertext"),
}


def database_url() -> str:
    explicit = os.getenv("PROVISIONING_DATABASE_URL") or os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    user = os.getenv("POSTGRES_USER", "byoc")
    password = os.getenv("POSTGRES_PASSWORD", "")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is required in .env or set PROVISIONING_DATABASE_URL")
    return f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@127.0.0.1:{port}/provisioning"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Commit the re-encryption. Without this flag, performs a dry run.")
    parser.add_argument("--key-file", default="secrets/provisioning-plan-encryption-key.next", help="Secure file path for the generated replacement key.")
    args = parser.parse_args()
    load_project_env(ROOT)
    if os.getenv("APP_ENV", "development").lower() == "production":
        print("Refusing to rotate a production KMS database with this Fernet-only tool.", file=sys.stderr)
        return 2
    old_text = getpass("Current PROVISIONING_PLAN_ENCRYPTION_KEY: ").strip()
    try:
        old_cipher = Fernet(old_text.encode("ascii"))
    except Exception:
        print("Current key is not a valid Fernet key.", file=sys.stderr)
        return 2
    new_key = Fernet.generate_key()
    new_cipher = Fernet(new_key)
    key_path = ROOT / args.key_file
    engine = create_engine(database_url(), pool_pre_ping=True)
    counts = {table: 0 for table in TABLES}
    updates: list[tuple[str, str, str]] = []
    try:
        with engine.connect() as conn:
            for table, (id_col, value_col) in TABLES.items():
                rows = conn.execute(text(f"SELECT {id_col}, {value_col} FROM {table}")).all()
                for row_id, stored in rows:
                    if not stored:
                        continue
                    if stored.startswith("kms:"):
                        raise RuntimeError(f"{table}.{value_col} contains a KMS artifact; Fernet rotation cannot change KMS rows")
                    if not stored.startswith("fernet:"):
                        raise RuntimeError(f"{table}.{value_col} contains an unknown encryption format; refusing to skip it")
                    plaintext = old_cipher.decrypt(stored[7:].encode("ascii"))
                    replacement = "fernet:" + new_cipher.encrypt(plaintext).decode("ascii")
                    updates.append((table, str(row_id), replacement))
                    counts[table] += 1
        print("Rows to re-encrypt:")
        for table, count in counts.items():
            print(f"  {table}: {count}")
        if not args.apply:
            print("Dry run only. No database values changed. Re-run with --apply after stopping both provisioning containers and backing up the provisioning database.")
            return 0
        key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(new_key + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        confirm = input(f"Type ROTATE to re-encrypt {sum(counts.values())} values and commit: ").strip()
        if confirm != "ROTATE":
            key_path.unlink(missing_ok=True)
            print("Cancelled; no database values changed.")
            return 1
        with engine.begin() as conn:
            for table, row_id, replacement in updates:
                id_col, value_col = TABLES[table]
                conn.execute(text(f"UPDATE {table} SET {value_col} = :value WHERE {id_col} = :id"), {"value": replacement, "id": row_id})
        print(f"Re-encryption complete. Replacement key saved with mode 0600 at: {key_path}")
        print("Copy that key into the single PROVISIONING_PLAN_ENCRYPTION_KEY entry in .env, restart the services, then securely delete the .next file.")
        return 0
    except (InvalidToken, RuntimeError, OSError, Exception) as exc:
        print(f"Rotation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()

if __name__ == "__main__":
    raise SystemExit(main())
