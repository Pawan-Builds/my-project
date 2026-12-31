#!/usr/bin/env python3
"""Create and destroy a tagged, isolated cloud canary in an explicitly selected account.

Default operation is identity-only and read-only. Actual provisioning requires both
--execute and --confirm-target with an exact account/subscription/project ID. The
canary uses the same provider versions as the platform templates, contains no user
data, and is destroyed in a finally block. If cleanup fails, Terraform state is
retained under artifacts/cloud-acceptance for manual cleanup.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MODULES = {p: ROOT / "infra" / "acceptance" / p for p in ("aws", "azure", "gcp")}


class AcceptanceError(RuntimeError):
    pass


def _command(args: list[str], *, timeout: int = 60, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, text=True, capture_output=True, check=False,
                                timeout=timeout, shell=False, env=env)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise AcceptanceError(f"Required command unavailable or timed out: {args[0]}") from exc
    if result.returncode != 0:
        # Do not include raw CLI/Terraform diagnostics; provider CLIs can expose account metadata.
        raise AcceptanceError(f"{args[0]} returned exit code {result.returncode}")
    return result


def verify_identity(provider: str, target_id: str, region: str, profile: str | None = None) -> dict[str, str]:
    if provider == "aws":
        try:
            import boto3
            session = boto3.Session(profile_name=profile) if profile else boto3.Session()
            identity = session.client("sts", region_name=region).get_caller_identity()
        except Exception as exc:
            raise AcceptanceError("AWS identity unavailable; authenticate using SSO or short-lived workload identity") from exc
        actual = str(identity.get("Account", ""))
        if not re.fullmatch(r"\d{12}", target_id) or actual != target_id:
            raise AcceptanceError("Active AWS identity does not match the exact expected 12-digit account ID")
        return {"provider": provider, "target_id": target_id, "principal_suffix": str(identity.get("Arn", ""))[-24:]}
    if provider == "azure":
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", target_id):
            raise AcceptanceError("Azure target must be a subscription GUID")
        result = _command(["az", "account", "show", "--subscription", target_id, "--output", "json"])
        try:
            account = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise AcceptanceError("Azure CLI returned invalid account metadata") from exc
        if str(account.get("id", "")).lower() != target_id.lower() or str(account.get("state", "Enabled")) != "Enabled":
            raise AcceptanceError("Active Azure subscription does not match the expected enabled subscription")
        return {"provider": provider, "target_id": target_id.lower(), "tenant_id": str(account.get("tenantId", ""))}
    if provider == "gcp":
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", target_id):
            raise AcceptanceError("GCP target must be a valid project ID")
        # Terraform and this gate must use the same ADC credential source. Reject
        # Terraform-only credential overrides instead of verifying one principal
        # and allowing Terraform to mutate with another.
        conflicting = [key for key in ("GOOGLE_CREDENTIALS", "GOOGLE_OAUTH_ACCESS_TOKEN",
                                       "GOOGLE_CLOUD_KEYFILE_JSON", "GOOGLE_IMPERSONATE_SERVICE_ACCOUNT")
                       if os.environ.get(key)]
        if conflicting:
            raise AcceptanceError(
                "Remove Terraform-only GCP credential overrides and use the shared ADC chain; "
                "GOOGLE_APPLICATION_CREDENTIALS is supported"
            )
        try:
            import google.auth
            from google.auth.transport.requests import Request
            credentials, _project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            credentials.refresh(Request())
            token = getattr(credentials, "token", None)
            if not token:
                raise AcceptanceError("GCP ADC did not produce an access token")
            endpoint = "https://cloudresourcemanager.googleapis.com/v3/projects/" + urllib.parse.quote(target_id, safe="")
            request = urllib.request.Request(endpoint, headers={"Authorization": f"Bearer {token}"})
            with urllib.request.urlopen(request, timeout=20) as response:
                project = json.loads(response.read())
        except AcceptanceError:
            raise
        except Exception as exc:
            raise AcceptanceError(
                "Could not verify the active Terraform-compatible GCP Application Default Credentials "
                "against the requested project"
            ) from exc
        if project.get("projectId") != target_id or project.get("state") != "ACTIVE":
            raise AcceptanceError("Active GCP ADC principal cannot verify the expected ACTIVE project")
        return {"provider": provider, "target_id": target_id, "project_number": str(project.get("projectNumber", ""))}
    raise AcceptanceError("Unsupported cloud provider")


def _variables(provider: str, target_id: str, region: str, suffix: str) -> dict[str, Any]:
    tags = {"managed-by": "byoc-acceptance", "purpose": "temporary-provider-canary", "ttl": "24h"}
    if provider == "aws":
        return {"region": region, "bucket_name": f"byoc-accept-{target_id[-4:]}-{suffix}", "tags": tags}
    if provider == "azure":
        return {"subscription_id": target_id, "resource_group_name": f"rg-byoc-accept-{suffix}",
                "storage_account_name": f"byoc{suffix[:16]}", "location": region,
                "tags": tags}
    return {"project_id": target_id, "region": region, "bucket_name": f"byoc-accept-{suffix}",
            "labels": {"managed_by": "byoc-acceptance", "purpose": "temporary-canary", "ttl": "24h"}}


def run_canary(
    provider: str, target_id: str, region: str, *, execute: bool, confirm_target: str | None,
    profile: str | None = None, evidence_root: Path | None = None,
) -> dict[str, Any]:
    if profile and provider != "aws":
        raise AcceptanceError("--profile is supported only for AWS; Azure uses Azure CLI and GCP uses ADC")
    identity = verify_identity(provider, target_id, region, profile)
    report: dict[str, Any] = {
        "format": "byoc.live-cloud-acceptance.v1", "started_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider, "region": region, "identity": identity,
        "mutations_authorized": bool(execute), "status": "IDENTITY_ONLY" if not execute else "RUNNING",
    }
    if not execute:
        report["note"] = "Read-only identity check only; no provider resource was created."
        return report
    if confirm_target != target_id:
        raise AcceptanceError("For cloud mutations, --confirm-target must exactly equal --target-id")
    module = MODULES[provider]
    if not module.is_dir() or not (module / "main.tf").is_file():
        raise AcceptanceError("Terraform acceptance module is missing")
    root = evidence_root or ROOT / "artifacts" / "cloud-acceptance"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    suffix = uuid.uuid4().hex[:12]
    work = Path(tempfile.mkdtemp(prefix=f"{provider}-{suffix}-", dir=root))
    os.chmod(work, 0o700)
    shutil.copytree(module, work, dirs_exist_ok=True)
    variables = _variables(provider, target_id, region, suffix)
    (work / "acceptance.auto.tfvars.json").write_text(json.dumps(variables, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(work / "acceptance.auto.tfvars.json", 0o600)
    env = os.environ.copy()
    env.update({"TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1"})
    # Identity verification and Terraform must use the same explicit principal.
    # Otherwise a profile could verify one account while Terraform mutates another.
    if provider == "aws" and profile:
        # Do not let ambient short-lived keys override the explicitly verified profile.
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
                    "AWS_SECURITY_TOKEN", "AWS_WEB_IDENTITY_TOKEN_FILE", "AWS_ROLE_ARN"):
            env.pop(key, None)
        env["AWS_PROFILE"] = profile
    elif provider == "azure":
        # The identity check used the Azure CLI login. Force Terraform to use that same
        # CLI chain rather than accidentally preferring a different ARM_* service principal.
        for key in ("ARM_CLIENT_ID", "ARM_CLIENT_SECRET", "ARM_CLIENT_CERTIFICATE_PATH",
                    "ARM_CLIENT_CERTIFICATE_PASSWORD", "ARM_TENANT_ID", "ARM_OIDC_TOKEN",
                    "ARM_OIDC_TOKEN_FILE_PATH", "ARM_CLIENT_SECRET_FILE_PATH"):
            env.pop(key, None)
        env["ARM_USE_CLI"] = "true"
        env["ARM_SUBSCRIPTION_ID"] = target_id
    elif provider == "gcp":
        env["GOOGLE_PROJECT"] = target_id
    apply_started = False
    cleanup_ok = False
    operation_error: Exception | None = None
    resource_id = None
    def tf(*args: str, timeout: int = 900) -> subprocess.CompletedProcess[str]:
        return _command(["terraform", *args], timeout=timeout, env=env)
    try:
        tf("-chdir=" + str(work), "init", "-input=false", "-no-color", timeout=600)
        tf("-chdir=" + str(work), "validate", "-no-color")
        tf("-chdir=" + str(work), "plan", "-input=false", "-no-color", "-out=acceptance.tfplan", timeout=600)
        apply_started = True
        tf("-chdir=" + str(work), "apply", "-input=false", "-auto-approve", "-no-color", "acceptance.tfplan", timeout=900)
        out = tf("-chdir=" + str(work), "output", "-json")
        try:
            outputs = json.loads(out.stdout)
            resource_id = outputs.get("resource_id", {}).get("value")
        except (json.JSONDecodeError, AttributeError):
            raise AcceptanceError("Terraform did not produce the expected resource_id output")
        if not resource_id:
            raise AcceptanceError("Terraform acceptance resource ID is empty")
        report["canary_resource_id"] = str(resource_id)
        report["apply_status"] = "PASS"
    except Exception as exc:
        report["apply_status"] = "FAIL"
        report["failure_type"] = type(exc).__name__
        operation_error = exc
    finally:
        if apply_started:
            try:
                tf("-chdir=" + str(work), "destroy", "-input=false", "-auto-approve", "-no-color", timeout=900)
                cleanup_ok = True
                report["cleanup_status"] = "PASS"
            except Exception:
                report["cleanup_status"] = "FAILED"
                report["terraform_state_retained_at"] = str(work)
        else:
            cleanup_ok = True
            shutil.rmtree(work, ignore_errors=True)
    if not cleanup_ok:
        raise AcceptanceError(
            f"Canary cleanup failed; Terraform state and workspace retained at {work}; "
            "inspect resources and destroy manually before retrying"
        ) from operation_error
    shutil.rmtree(work, ignore_errors=True)
    if operation_error is not None:
        raise AcceptanceError(
            f"Cloud canary operation failed ({type(operation_error).__name__}); "
            "Terraform destroy completed successfully"
        ) from operation_error
    report["status"] = "PASS"
    report["cleanup_status"] = "PASS"
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=tuple(MODULES))
    parser.add_argument("--target-id", required=True, help="Exact AWS account, Azure subscription or GCP project ID")
    parser.add_argument("--region", required=True)
    parser.add_argument("--profile", help="Optional AWS profile; Azure/GCP use their native CLI/ADC chains")
    parser.add_argument("--execute", action="store_true", help="Create and destroy an isolated low-cost canary resource")
    parser.add_argument("--confirm-target", help="Must exactly equal --target-id to authorize cloud mutations")
    parser.add_argument("--json-report", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run_canary(args.provider, args.target_id, args.region, execute=args.execute,
                            confirm_target=args.confirm_target, profile=args.profile)
        if args.json_report:
            args.json_report.parent.mkdir(parents=True, exist_ok=True)
            temp = args.json_report.with_name(args.json_report.name + ".tmp")
            temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(temp, 0o600)
            temp.replace(args.json_report)
            os.chmod(args.json_report, 0o600)
        print(f"{report['status']} {args.provider} identity verified for target {args.target_id}")
        if args.execute:
            print(f"PASS temporary canary create/destroy; resource={report.get('canary_resource_id')}")
        else:
            print("IDENTITY ONLY: no cloud resources were created; pass --execute and exact --confirm-target for canary test")
        return 0
    except (AcceptanceError, OSError) as exc:
        print(f"FAIL CLOUD_ACCEPTANCE: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
