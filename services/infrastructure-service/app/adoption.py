from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, NoReturn


@dataclass(frozen=True)
class ImportMapping:
    provider: str
    terraform_type: str
    label: str
    import_id: str
    region: str
    account_id: str


class AdoptionValidationError(ValueError):
    pass


_AWS_REGION = re.compile(r"^[a-z]{2}(?:-gov)?-[a-z]+-\d$", re.I)
_AWS_ACCOUNT = re.compile(r"^\d{12}$")


def _stable_label(resource_id: str) -> str:
    digest = hashlib.sha256(resource_id.encode("utf-8")).hexdigest()[:12]
    return f"byoc_{digest}"


def _arn_parts(value: str) -> tuple[str, str, str, str, str, str] | None:
    parts = value.split(":", 5)
    if len(parts) != 6 or parts[0] != "arn":
        return None
    return tuple(parts)  # type: ignore[return-value]


def map_aws_import(item: dict[str, Any], account_id: str) -> ImportMapping:
    """Map only resource types with explicitly validated AWS import IDs."""
    if not _AWS_ACCOUNT.fullmatch(account_id):
        raise AdoptionValidationError("The AWS account ID on the discovery connection is invalid")
    if item.get("provider") != "aws":
        raise AdoptionValidationError("v0.8 import bundles currently support AWS resources only")

    resource_type = str(item.get("resource_type") or "")
    resource_id = str(item.get("resource_id") or "")
    region = str(item.get("region") or "")
    if not _AWS_REGION.fullmatch(region):
        raise AdoptionValidationError("The resource has no valid AWS region; refresh discovery before adoption")

    mapping: tuple[str, str] | None = None
    import_id = resource_id
    if resource_type == "ec2.instance":
        mapping = ("aws_instance", r"i-[0-9a-fA-F]{8,17}")
    elif resource_type == "ec2.vpc":
        mapping = ("aws_vpc", r"vpc-[0-9a-fA-F]+")
    elif resource_type == "ec2.subnet":
        mapping = ("aws_subnet", r"subnet-[0-9a-fA-F]+")
    elif resource_type == "ec2.security_group":
        mapping = ("aws_security_group", r"sg-[0-9a-fA-F]+")
    elif resource_type == "s3.bucket":
        mapping = ("aws_s3_bucket", r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
        if resource_id.startswith("arn:"):
            prefix = "arn:aws:s3:::"
            if not resource_id.startswith(prefix):
                raise AdoptionValidationError("The S3 bucket ARN is not a standard AWS S3 bucket ARN")
            import_id = resource_id[len(prefix):]
    elif resource_type == "rds.db_instance":
        mapping = ("aws_db_instance", r"[A-Za-z][A-Za-z0-9-]{0,62}")
        arn = _arn_parts(resource_id)
        if arn:
            _partition, service, arn_region, arn_account, resource = arn[1], arn[2], arn[3], arn[4], arn[5]
            if service != "rds" or arn_region != region or arn_account != account_id or not resource.startswith("db:"):
                raise AdoptionValidationError("RDS ARN does not match the discovered AWS account and region")
            import_id = resource.split(":", 1)[1]
    elif resource_type == "eks.cluster":
        mapping = ("aws_eks_cluster", r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
        arn = _arn_parts(resource_id)
        if arn:
            if arn[2] != "eks" or arn[3] != region or arn[4] != account_id or not arn[5].startswith("cluster/"):
                raise AdoptionValidationError("EKS cluster ARN does not match the discovered AWS account and region")
            import_id = arn[5].split("/", 1)[1]
        else:
            import_id = str(item.get("name") or resource_id)
    elif resource_type == "ecs.cluster":
        mapping = ("aws_ecs_cluster", r"[A-Za-z0-9][A-Za-z0-9/_-]{0,254}")
        arn = _arn_parts(resource_id)
        if arn:
            if arn[2] != "ecs" or arn[3] != region or arn[4] != account_id or not arn[5].startswith("cluster/"):
                raise AdoptionValidationError("ECS cluster ARN does not match the discovered AWS account and region")
            import_id = arn[5].split("/", 1)[1]
        else:
            import_id = str(item.get("name") or resource_id)
    else:
        raise AdoptionValidationError(f"Resource type '{resource_type}' is not yet supported for import")

    assert mapping is not None
    terraform_type, pattern = mapping
    if not re.fullmatch(pattern, import_id):
        raise AdoptionValidationError(f"The discovered identifier for {resource_type} is not a valid Terraform import ID")
    return ImportMapping(
        provider="aws", terraform_type=terraform_type, label=_stable_label(resource_id),
        import_id=import_id, region=region, account_id=account_id,
    )


def resource_fingerprint(item: dict[str, Any]) -> str:
    stable = {
        "provider": item.get("provider"), "resource_type": item.get("resource_type"),
        "resource_id": item.get("resource_id"), "region": item.get("region"),
        "location": item.get("location"), "lifecycle_state": item.get("lifecycle_state"),
        "tags": item.get("tags") or {}, "metadata": item.get("metadata") or {},
    }
    payload = json.dumps(stable, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _hcl_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def _region_alias(region: str) -> str:
    return "region_" + re.sub(r"[^A-Za-z0-9_]", "_", region)


def build_adoption_files(
    items: list[dict[str, Any]], mappings: list[ImportMapping], *,
    bundle_id: str, account_id: str, state_backend: dict[str, Any],
) -> dict[str, str]:
    if not items or len(items) != len(mappings):
        raise AdoptionValidationError("The adoption bundle is empty or inconsistent")
    identity_keys = [(mapping.terraform_type, mapping.import_id, mapping.region) for mapping in mappings]
    if len(set(identity_keys)) != len(identity_keys):
        raise AdoptionValidationError("The selection contains the same remote resource more than once")
    addresses = [f"{mapping.terraform_type}.{mapping.label}" for mapping in mappings]
    if len(set(addresses)) != len(addresses):
        raise AdoptionValidationError("The selection produced duplicate Terraform resource addresses")

    aliases = sorted({mapping.region for mapping in mappings})
    files: dict[str, str] = {}
    files["versions.tf"] = '''terraform {
  required_version = ">= 1.10.0, < 2.0.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}
'''

    provider_lines = ["# Generated BYOC provider aliases. Authentication is supplied by the customer's AWS environment."]
    for region in aliases:
        provider_lines.extend([
            "provider \"aws\" {",
            f"  alias  = {_hcl_string(_region_alias(region))}",
            f"  region = {_hcl_string(region)}",
            "}", "",
        ])
    files["providers.tf"] = "\n".join(provider_lines).rstrip() + "\n"

    import_lines = [
        "# Import blocks generated by BYOC. They do not create or modify cloud resources.",
        "# Inspect generated configuration and the saved plan before applying.", "",
    ]
    manifest_items: list[dict[str, Any]] = []
    for item, mapping in zip(items, mappings, strict=True):
        address = f"{mapping.terraform_type}.{mapping.label}"
        alias_ref = f"aws.{_region_alias(mapping.region)}"
        # Deliberately omit a resource block. Terraform's -generate-config-out
        # creates it from the import block; an empty stub would suppress config generation.
        import_lines.extend([
            "import {", f"  to       = {address}",
            f"  id       = {_hcl_string(mapping.import_id)}",
            f"  provider = {alias_ref}", "}", "",
        ])
        manifest_items.append({
            "inventory_resource_id": item["inventory_resource_id"],
            "provider": "aws", "resource_type": item["resource_type"],
            "resource_id": item["resource_id"], "terraform_type": mapping.terraform_type,
            "terraform_address": address, "import_id": mapping.import_id,
            "region": mapping.region, "name": item["name"],
            "baseline_fingerprint": resource_fingerprint(item),
        })
    files["import.tf"] = "\n".join(import_lines).rstrip() + "\n"

    if state_backend.get("mode") == "s3":
        files["backend.tf"] = '''terraform {
  backend "s3" {}
}
'''
        backend_lines = [
            f"bucket         = {_hcl_string(str(state_backend['bucket']))}",
            f"key            = {_hcl_string(str(state_backend['key']))}",
            f"region         = {_hcl_string(str(state_backend['region']))}",
            "encrypt        = true", "use_lockfile   = true",
        ]
        if state_backend.get("kms_key_id"):
            backend_lines.append(f"kms_key_id     = {_hcl_string(str(state_backend['kms_key_id']))}")
        files["backend.hcl.example"] = "\n".join(backend_lines) + "\n"
        state_instructions = '''### Remote state (S3)

This bundle expects a customer-owned S3 bucket that already exists, has versioning enabled, blocks public access, and enforces encryption. Scope the customer's Terraform identity to this state key and lock file. S3 native lockfiles are enabled (`use_lockfile = true`); DynamoDB locking is not configured.

Copy `backend.hcl.example` to `backend.hcl`, review the values and provide no credentials in the file. Authenticate through the customer's approved AWS identity mechanism. Run `terraform init -backend-config=backend.hcl`.
'''
    else:
        state_instructions = '''### Remote state

No backend configuration is generated. Extract or copy these files into the customer's existing Terraform root that already declares its remote backend. Do not initialize a new standalone folder in `existing` mode unless you first add a customer-owned remote backend; otherwise Terraform defaults to local state. Do not use local state for shared or production workspaces. Confirm locking, access isolation, encryption and versioned recovery before importing.
'''

    manifest = {
        "schema_version": "1.0", "bundle_id": bundle_id, "provider": "aws",
        "account_id": account_id, "resource_count": len(manifest_items),
        "state_backend_mode": state_backend.get("mode"), "resources": manifest_items,
        "execution_model": "customer_controlled_terraform_import",
        "important": "BYOC does not receive or store Terraform state, provider credentials, or binary plan files in v0.8.",
    }
    files["adoption-manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    files[".gitignore"] = '''# Terraform/OpenTofu local data and sensitive execution artifacts
.terraform/
*.tfstate
*.tfstate.*
*.tfplan
*.plan
backend.hcl
generated_resources.tf
import-report.json
crash.log
crash.*.log
*.pem
*.key
.env
'''
    readme = [
        "# BYOC infrastructure adoption bundle", "",
        f"Bundle: `{bundle_id}`  ", f"AWS account: `{account_id}`  ",
        f"Resources: `{len(manifest_items)}`  ", "",
        "This bundle creates Terraform configuration to import existing AWS resources into a customer-owned state backend. It does not create cloud infrastructure.", "",
        "## Prerequisites", "",
        "- Terraform 1.10+ (required for the S3 backend native lockfile setting); configuration-driven import support is available from Terraform 1.5.",
        "- AWS provider 6.x; review and commit `.terraform.lock.hcl` after initialization.",
        "- Customer identity with read access to the resources and access to the chosen state backend.",
        "- State backend with encryption, locking, isolation and recoverable versions.", "",
        state_instructions, "## Safe import procedure", "",
        "1. Review `adoption-manifest.json` and `import.tf`; confirm account, region, IDs and addresses.",
        "2. Authenticate using the customer's approved identity. Never put access keys in the bundle.",
        "3. Run `bash preflight-account.sh` and confirm the active AWS identity belongs to the account shown above.",
        "4. Initialize the working directory. For S3 mode run `terraform init -backend-config=backend.hcl`. For existing-backend mode, use the customer's existing Terraform root with its remote backend configuration; do not run a fresh standalone directory with no backend, because Terraform would default to local state.",
        "5. Generate starter resource configuration: `terraform plan -generate-config-out=generated_resources.tf`.",
        "6. Review generated configuration; it is git-ignored by default because providers may emit sensitive attributes. Remove/redact sensitive values, normalize it to team standards, then deliberately add reviewed configuration files to source control.",
        "7. Run `terraform fmt -recursive` and `terraform validate`.",
        "8. Create a fresh saved plan: `terraform plan -out=adoption.tfplan`.",
        "9. Inspect with `terraform show adoption.tfplan`. Proceed only if the plan imports the intended objects and contains zero creates, updates, replacements or deletions. If anything else appears, stop.",
        "10. Have a second authorized reviewer approve the exact saved plan and state backend.",
        "11. Apply the exact reviewed plan: `terraform apply adoption.tfplan`.",
        "12. Verify with `terraform state list`. Never upload raw state or raw `terraform show -json` output to BYOC; state can contain secrets.",
        "13. Create a minimal local report using `bash report-import.sh > import-report.json`. The helper streams Terraform state JSON through memory and outputs only the expected resource addresses, types, IDs and state serial; it never writes raw state JSON to disk.",
        "14. Submit the contents of `import-report.json` to the authenticated BYOC report endpoint. BYOC records the result as customer-reported, not independently verified.", "",
        "## Safety rules", "",
        "- Do not use `-target` to hide unexpected changes.",
        "- Do not apply a plan that changes or destroys existing resources.",
        "- Do not commit `backend.hcl`, `.terraform/`, state files or saved plan files.",
        "- Back up/version state before import. Never import one remote object into two state addresses.",
        "- BYOC v0.8 does not store or operate customer Terraform state and does not automatically apply imports.", "",
        "## Included resources", "",
        *[f"- `{x['terraform_address']}` ← `{x['import_id']}` ({x['region']})" for x in manifest_items], "",
    ]
    files["README.md"] = "\n".join(readme)
    files["preflight-account.sh"] = r'''#!/usr/bin/env bash
set -euo pipefail
command -v aws >/dev/null || { echo "AWS CLI v2 is required" >&2; exit 2; }
command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 2; }
test -f adoption-manifest.json || { echo "Run from the extracted bundle directory" >&2; exit 2; }
expected="$(python3 -c 'import json; print(json.load(open("adoption-manifest.json", encoding="utf-8"))["account_id"])')"
actual="$(aws sts get-caller-identity --query Account --output text)"
if [[ "$actual" != "$expected" ]]; then
  echo "AWS account mismatch: bundle expects $expected but current credentials resolve to $actual" >&2
  exit 3
fi
echo "AWS identity account verified: $actual"
'''

    files["report-import.sh"] = r'''#!/usr/bin/env bash
set -euo pipefail

command -v terraform >/dev/null || { echo "terraform is required" >&2; exit 2; }
command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 2; }
test -f adoption-manifest.json || { echo "Run from the extracted bundle directory" >&2; exit 2; }
test -f report-import.py || { echo "report-import.py is missing from this bundle" >&2; exit 2; }

# State JSON is streamed through a pipe and only held in process memory.
# The helper emits a deliberately minimal report; it never prints resource values.
terraform show -json | python3 report-import.py
'''

    files["report-import.py"] = r'''#!/usr/bin/env python3
"""Emit a minimal adoption report without writing Terraform state to disk."""
from __future__ import annotations

import json
import os
import sys


def fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    raise SystemExit(2)


try:
    with open("adoption-manifest.json", "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    state = json.load(sys.stdin)
except (OSError, json.JSONDecodeError) as exc:
    fail(f"Could not read the adoption manifest or Terraform state JSON: {type(exc).__name__}")

expected_items = manifest.get("resources")
if not isinstance(expected_items, list) or not expected_items:
    fail("The adoption manifest has no resources")
expected = {}
for item in expected_items:
    address = item.get("terraform_address")
    if not isinstance(address, str) or address in expected:
        fail("The adoption manifest contains invalid or duplicate resource addresses")
    expected[address] = item

found = {}

def walk(module: dict) -> None:
    for item in module.get("resources", []):
        address = item.get("address")
        target = expected.get(address)
        if target is None:
            continue
        if item.get("mode") != "managed" or item.get("type") != target.get("terraform_type"):
            fail("A Terraform state entry does not match the adoption manifest")
        values = item.get("values") or {}
        remote_id = values.get("id")
        if not isinstance(remote_id, str) or remote_id != target.get("import_id"):
            fail("A Terraform state entry does not match the expected remote resource ID")
        if address in found:
            fail("The Terraform state contains a duplicate resource address")
        found[address] = {
            "address": address,
            "terraform_type": item.get("type"),
            "remote_id": remote_id,
        }
    for child in module.get("child_modules", []):
        walk(child)

root = state.get("values", {}).get("root_module") or {}
if not isinstance(root, dict):
    fail("Terraform state has no root module")
walk(root)
if set(found) != set(expected):
    fail("Not all resources in the adoption bundle were found in the current Terraform state")

backend_mode = os.environ.get("BYOC_REPORT_BACKEND_MODE") or manifest.get("state_backend_mode") or "existing"
if backend_mode not in {"existing", "s3"}:
    fail("Invalid backend mode")
serial = state.get("serial")
if not isinstance(serial, int) or serial < 0:
    fail("Terraform state serial is invalid")

report = {
    "state_serial": serial,
    "backend_mode": backend_mode,
    "source_commit": os.environ.get("BYOC_REPORT_SOURCE_COMMIT") or None,
    "resources": [found[key] for key in sorted(found)],
}
json.dump(report, sys.stdout, indent=2)
sys.stdout.write("\n")
'''


    return files


def deterministic_zip(files: dict[str, str]) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, files[name].encode("utf-8"))
    return output.getvalue()


def sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
