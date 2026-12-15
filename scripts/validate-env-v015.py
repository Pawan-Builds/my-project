#!/usr/bin/env python3
"""Audit .env formatting and v0.15 variables without printing secret values."""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import argparse
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
URL_KEYS = {
    "OIDC_ISSUER", "OIDC_JWKS_URL", "NEXT_PUBLIC_CATALOG_API", "NEXT_PUBLIC_ADVISOR_API",
    "NEXT_PUBLIC_ORGANIZATIONS_API", "NEXT_PUBLIC_OIDC_URL", "CORS_ORIGINS",
    "GITHUB_CALLBACK_URL", "GITHUB_DASHBOARD_CALLBACK_URL", "GITHUB_API_BASE_URL",
    "GITHUB_OAUTH_AUTHORIZE_URL", "NEXT_PUBLIC_GITHUB_API", "NEXT_PUBLIC_PIPELINES_API",
    "NEXT_PUBLIC_DEPLOYMENTS_API", "NEXT_PUBLIC_ADVISOR_API", "NEXT_PUBLIC_INFRASTRUCTURE_API",
    "NEXT_PUBLIC_PROVISIONING_API", "GITHUB_INTEGRATION_URL",
}
REQUIRED_UNIQUE = {
    "PROVISIONING_PORT", "NEXT_PUBLIC_PROVISIONING_API", "PROVISIONING_AUTO_CREATE_SCHEMA",
    "PROVISIONING_EXTERNAL_ID_SECRET", "PROVISIONING_PLAN_ENCRYPTION_KEY", "PROVISIONING_KMS_KEY_ID",
    "PROVISIONING_PLATFORM_PRINCIPAL_ARN", "AWS_DEFAULT_REGION", "PROVISIONING_WORKER_POLL_SECONDS",
    "PROVISIONING_WORKER_LEASE_SECONDS", "PROVISIONING_WORKER_TIMEOUT_SECONDS",
    "PROVISIONING_PLAN_TTL_SECONDS", "PROVISIONING_MAX_ATTEMPTS",
}

SECRET_KEYS = {
    "POSTGRES_PASSWORD", "KEYCLOAK_ADMIN_PASSWORD", "INTERNAL_SERVICE_KEY",
    "GITHUB_WEBHOOK_SECRET", "GITHUB_CLIENT_SECRET", "INFRA_WORKER_SERVICE_KEY", "PROVISIONING_EXTERNAL_ID_SECRET",
    "DEPLOYMENT_AGENT_TOKEN_PEPPER", "INFRA_AGENT_TOKEN_PEPPER",
    "PROVISIONING_PLAN_ENCRYPTION_KEY", "PIPELINE_SECRET_ENCRYPTION_KEY",
    "GITHUB_STATE_ENCRYPTION_KEY", "ARCHITECTURE_PRICING_IMPORT_TOKEN",
}
WEAK_MARKERS = ("change-me", "local-only", "replace-with", "generate_", "your_", "<", ">")

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default=".env", help="Environment file to audit (default: .env)")
    args = parser.parse_args()
    env_path = Path(args.file)
    if not env_path.is_absolute():
        env_path = ROOT / env_path
    if not env_path.exists():
        print(f"ERROR: environment file was not found: {env_path}")
        return 2
    duplicates: dict[str, list[int]] = defaultdict(list)
    issues: list[str] = []
    values: dict[str, str] = {}
    for number, raw in enumerate(env_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith(r"\\#") or line.startswith(r"\#"):
            issues.append(f"Line {number}: comment begins with escaped backslash; use a normal # comment.")
            continue
        if line.startswith("#"):
            continue
        if "=" not in line:
            issues.append(f"Line {number}: non-comment line has no '=' sign.")
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            issues.append(f"Line {number}: invalid environment key syntax.")
            continue
        duplicates[key].append(number)
        values[key] = value
        if key in URL_KEYS and ("[" in value or "](" in value or "\\http" in value or "\\:" in value):
            issues.append(f"Line {number}: {key} appears to contain Markdown link markup or escaped URL characters; use a plain URL.")
        if key in SECRET_KEYS and value and (len(value) < 32 or any(marker in value.lower() for marker in WEAK_MARKERS)):
            issues.append(f"Line {number}: {key} is a placeholder, default or too-short secret; generate a unique value without printing it into logs.")
    duplicate_keys = {key: lines for key, lines in duplicates.items() if len(lines) > 1}
    if duplicate_keys:
        issues.append("Duplicate keys detected (Compose uses the last value):")
        for key, lines in sorted(duplicate_keys.items()):
            if key in REQUIRED_UNIQUE or key.startswith("PROVISIONING_"):
                issues.append(f"  {key}: lines {', '.join(map(str, lines))}")
            else:
                issues.append(f"  {key}: lines {', '.join(map(str, lines))}")
    missing = [key for key in ("PROVISIONING_AZURE_ENABLED", "AZURE_AUTH_MODE", "AZURE_STATE_FEDERATED_TOKEN_FILE") if key not in values]
    if missing:
        issues.append("v0.15 Azure settings missing: " + ", ".join(missing))
    if values.get("PROVISIONING_AZURE_ENABLED", "false").lower() in {"1", "true", "yes", "on"}:
        if not values.get("AZURE_TENANT_ID"):
            issues.append("Azure is enabled but AZURE_TENANT_ID is empty.")
        mode = values.get("AZURE_AUTH_MODE", "workload_identity").lower()
        if mode == "workload_identity":
            for key in ("AZURE_CLIENT_ID", "AZURE_FEDERATED_TOKEN_FILE", "AZURE_STATE_FEDERATED_TOKEN_FILE"):
                if not values.get(key):
                    issues.append(f"Azure workload identity is enabled but {key} is empty.")
        elif mode == "azure_cli":
            if values.get("APP_ENV", "development").lower() == "production":
                issues.append("AZURE_AUTH_MODE=azure_cli is development-only; production requires workload_identity.")
        else:
            issues.append("AZURE_AUTH_MODE must be workload_identity or azure_cli.")
    if values.get("APP_ENV", "development").lower() == "production":
        if values.get("PROVISIONING_AUTO_CREATE_SCHEMA", "false").lower() in {"1", "true", "yes", "on"}:
            issues.append("Production must set PROVISIONING_AUTO_CREATE_SCHEMA=false and run versioned migrations.")
        if not values.get("PROVISIONING_KMS_KEY_ID"):
            issues.append("Production requires PROVISIONING_KMS_KEY_ID; do not use local Fernet artifact encryption.")
    if issues:
        print(".env audit: issues found")
        print("\n".join(issues))
        print("No secret values were read out or printed.")
        return 1
    print(".env audit: no duplicate keys, malformed comments, Markdown URLs or missing v0.15 Azure keys detected.")
    print("Secret contents were not printed or validated for correctness.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
