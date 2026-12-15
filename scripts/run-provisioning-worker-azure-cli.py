#!/usr/bin/env python3
"""Run the provisioning worker on the WSL host using a local Azure CLI session.

This is a development-only helper. It stops the Docker worker first to avoid two
workers claiming the same jobs. Restart the Docker worker after Ctrl+C.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote_plus

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from _env_tools import load_project_env  # noqa: E402


def fail(message: str, code: int = 2) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(code)


def main() -> None:
    load_project_env(ROOT)
    if os.getenv("APP_ENV", "development").lower() == "production":
        fail("Azure CLI worker mode is development-only; production must use workload identity.")
    tenant_id = os.getenv("AZURE_TENANT_ID", "").strip()
    if not tenant_id:
        fail("Set AZURE_TENANT_ID to the BYOC managing-tenant ID in .env.")
    if not shutil.which("az"):
        fail("Azure CLI 'az' is not installed in WSL. Install Azure CLI, then run az login --tenant <TENANT_ID>.")
    terraform_bin = os.getenv("TERRAFORM_BIN", "terraform")
    if not shutil.which(terraform_bin):
        fail("Terraform is not installed on the WSL host or TERRAFORM_BIN is not on PATH.")
    az = subprocess.run(["az", "account", "show", "--output", "json"], capture_output=True, text=True)
    if az.returncode:
        fail("No active Azure CLI session. Run: az login --tenant <AZURE_TENANT_ID>")
    account = json.loads(az.stdout)
    active_tenant = str(account.get("tenantId", "")).lower()
    if active_tenant != tenant_id.lower():
        fail("The active Azure CLI tenant does not match AZURE_TENANT_ID. Run az login --tenant with the BYOC managing tenant.")
    user = os.getenv("POSTGRES_USER", "byoc")
    password = os.getenv("POSTGRES_PASSWORD", "")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not password:
        fail("POSTGRES_PASSWORD is empty. Read the local database password from your ignored .env.")
    db_url = os.getenv("PROVISIONING_HOST_DATABASE_URL") or (
        f"postgresql+psycopg://{quote_plus(user)}:{quote_plus(password)}@127.0.0.1:{port}/provisioning"
    )
    subprocess.run(["docker", "compose", "stop", "provisioning-worker"], cwd=ROOT, check=True)
    os.environ["DATABASE_URL"] = db_url
    os.environ["AZURE_AUTH_MODE"] = "azure_cli"
    os.environ["PROVISIONING_AZURE_ENABLED"] = "true"
    os.environ["APP_ENV"] = "development"
    os.environ.setdefault("TERRAFORM_BIN", terraform_bin)
    service_path = ROOT / "services" / "provisioning-service"
    sys.path.insert(0, str(service_path))
    sys.path.insert(0, str(ROOT / "packages" / "platform-common"))
    os.chdir(service_path)
    print("Azure CLI tenant verified. Docker provisioning-worker is stopped.")
    print("Starting host worker. Press Ctrl+C to stop; then run docker compose start provisioning-worker.")
    from app.worker import main as worker_main
    worker_main()

if __name__ == "__main__":
    main()
