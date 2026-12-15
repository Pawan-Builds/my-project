#!/usr/bin/env python3
"""Validate a GCP ADC/WIF config file without printing credential contents."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default=os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "/run/gcp/application_default_credentials.json"))
    parser.add_argument("--mode", choices=("adc", "workload_identity"), default=os.getenv("GCP_AUTH_MODE", "workload_identity"))
    args = parser.parse_args()
    path = Path(args.file)
    if not path.is_file() or not os.access(path, os.R_OK):
        print("ERROR: credential configuration is missing or unreadable", file=sys.stderr)
        return 2
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        print("ERROR: credential configuration is not valid JSON", file=sys.stderr)
        return 2
    kind = info.get("type")
    if kind == "service_account":
        print("ERROR: service-account private-key JSON is rejected", file=sys.stderr)
        return 2
    if args.mode == "workload_identity" and kind != "external_account":
        print("ERROR: workload_identity mode requires type=external_account", file=sys.stderr)
        return 2
    if args.mode == "adc" and kind not in {"authorized_user", "external_account"}:
        print("ERROR: adc mode requires authorized_user or external_account credentials", file=sys.stderr)
        return 2
    if info.get("service_account_impersonation_url"):
        print("ERROR: remove service_account_impersonation_url; BYOC impersonates target and state accounts separately", file=sys.stderr)
        return 2
    if kind == "external_account":
        required = ("audience", "subject_token_type", "token_url", "credential_source")
        missing = [name for name in required if not info.get(name)]
        if missing:
            print("ERROR: external_account config is missing required fields: " + ", ".join(missing), file=sys.stderr)
            return 2
    print(f"OK: credential configuration is structurally valid (type={kind}, mode={args.mode}); secret values were not displayed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
