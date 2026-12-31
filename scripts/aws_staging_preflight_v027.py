#!/usr/bin/env python3
"""Read-only AWS account and Terraform state-backend preflight for BYOC v0.27.0.

Use an AWS IAM Identity Center/SSO profile or the hosting environment's short-lived
workload identity. This script never accepts access keys or ExternalIds as command
line arguments and never creates, updates, deletes, or locks AWS resources.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import boto3

REPO_ROOT = Path(__file__).resolve().parents[1]
PROVISIONING_ROOT = REPO_ROOT / "services" / "provisioning-service"
if str(PROVISIONING_ROOT) not in sys.path:
    sys.path.insert(0, str(PROVISIONING_ROOT))

from app.executor import AwsRoleProvider, TerraformError  # noqa: E402


class PreflightError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def run_preflight(
    session: Any,
    *,
    account_id: str,
    region: str,
    state_bucket: str,
    partition: str = "aws",
) -> dict[str, Any]:
    """Verify the SSO/workload identity and read-only state-bucket safety contract."""
    if not re.fullmatch(r"\d{12}", account_id):
        raise PreflightError("INVALID_ACCOUNT_ID", "--account-id must contain exactly 12 digits")
    if not region or not re.fullmatch(r"[a-z0-9-]{3,32}", region):
        raise PreflightError("INVALID_REGION", "--region is not a valid AWS region identifier")
    if partition not in {"aws", "aws-us-gov", "aws-cn"}:
        raise PreflightError("INVALID_PARTITION", "--partition must be aws, aws-us-gov or aws-cn")
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", state_bucket)
        or ".." in state_bucket
        or ".-" in state_bucket
        or "-." in state_bucket
        or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", state_bucket)
    ):
        raise PreflightError("INVALID_STATE_BUCKET", "--state-bucket is not a valid S3 bucket name")

    try:
        identity = session.client("sts", region_name=region).get_caller_identity()
    except Exception as exc:
        raise PreflightError(
            "AWS_IDENTITY_UNAVAILABLE",
            "AWS caller identity could not be read; authenticate with AWS SSO or a short-lived workload identity",
        ) from exc

    actual_account = str(identity.get("Account", ""))
    if actual_account != account_id:
        raise PreflightError(
            "AWS_ACCOUNT_MISMATCH",
            "The active AWS identity belongs to a different account than --account-id",
        )

    # The worker's implementation is reused so the local read-only preflight and
    # the actual target-verification job enforce exactly the same S3 controls.
    target = SimpleNamespace(
        account_id=account_id,
        region=region,
        state_bucket=state_bucket,
        role_arn=f"arn:{partition}:iam::{account_id}:role/byoc-preflight-placeholder",
    )
    try:
        checks = AwsRoleProvider._verify_state_backend(session, target)
    except TerraformError as exc:
        raise PreflightError(exc.code, str(exc)) from exc

    return {
        "schema_version": 1,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "status": "PASS",
        "aws_account_suffix": account_id[-4:],
        "region": region,
        "state_backend_checks": [{"check": name, "status": "PASS"} for name in checks],
        "read_only": True,
        "mutations_performed": False,
        "note": "This local preflight does not verify the BYOC platform's cross-account trust. Register the target and run Verify role in BYOC to test its exact ExternalId and platform principal.",
    }


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", required=True, help="Expected 12-digit AWS account ID")
    parser.add_argument("--region", required=True, help="AWS target region, e.g. ap-south-1")
    parser.add_argument("--state-bucket", required=True, help="Existing customer-owned S3 Terraform state bucket")
    parser.add_argument("--partition", choices=("aws", "aws-us-gov", "aws-cn"), default="aws")
    parser.add_argument("--profile", help="Optional named AWS CLI/SSO profile; otherwise use the default credential chain")
    parser.add_argument("--json-report", type=Path, help="Optional path for a sanitized JSON evidence report")
    args = parser.parse_args(argv)

    try:
        session = boto3.Session(profile_name=args.profile) if args.profile else boto3.Session()
        report = run_preflight(
            session,
            account_id=args.account_id,
            region=args.region,
            state_bucket=args.state_bucket,
            partition=args.partition,
        )
        print(f"PASS AWS account identity (account suffix ****{report['aws_account_suffix']})")
        for item in report["state_backend_checks"]:
            print(f"PASS AWS state backend: {item['check']}")
        print("PASS Read-only preflight; no AWS resources changed")
        if args.json_report:
            _write_report(args.json_report, report)
            print(f"Sanitized report written to {args.json_report}")
        return 0
    except PreflightError as exc:
        print(f"FAIL {exc.code}: {exc}", file=sys.stderr)
        return 2
    except Exception:
        # Never print botocore exception payloads: they may contain request,
        # endpoint or identity metadata that should stay in the operator console.
        print("FAIL AWS_PREFLIGHT_UNEXPECTED: inspect local AWS SSO/session and network configuration", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
