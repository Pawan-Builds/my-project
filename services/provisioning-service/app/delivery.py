from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import CloudTarget, ProvisioningStack
from app.executor import TEMPLATES


TERRAFORM_VERSION = "1.10.5"
AWS_PROVIDER_VERSION = "5.80.0"


def _slug(stack: ProvisioningStack) -> str:
    # Stack IDs are platform-generated and path-safe; do not derive paths from user labels.
    if not re.fullmatch(r"pstk_[0-9a-f]{32}", stack.id):
        raise ValueError("Invalid provisioning stack identifier")
    return stack.id


def _yaml_quote(value: str) -> str:
    return json.dumps(value)


def _created_at_utc(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _callback_secret_name(delivery_id: str) -> str:
    # GitHub repository secret names are case-insensitive; this per-delivery
    # name prevents one delivery from overwriting another delivery's callback token.
    if not re.fullmatch(r"pdlv_[0-9a-f]{32}", delivery_id):
        raise ValueError("Invalid delivery identifier")
    return f"BYOC_STATUS_TOKEN_{delivery_id.upper()}"


def _callback_script() -> str:
    return r'''#!/usr/bin/env bash
set -euo pipefail

# Optional callback. The customer owns and configures these repository variables/secrets.
if [[ -z "${BYOC_STATUS_URL:-}" || -z "${BYOC_DELIVERY_ID:-}" || -z "${BYOC_STATUS_TOKEN:-}" ]]; then
  echo "BYOC status callback is not configured; customer CI execution remains unaffected."
  exit 0
fi

case "${BYOC_RUN_STATUS:-}" in
  success) BYOC_RUN_STATUS="succeeded" ;;
  failure) BYOC_RUN_STATUS="failed" ;;
  cancelled) BYOC_RUN_STATUS="cancelled" ;;
  succeeded|failed|cancelled) ;;
  *) echo "Invalid BYOC_RUN_STATUS" >&2; exit 2 ;;
esac

payload=$(jq -n \
  --arg status "$BYOC_RUN_STATUS" \
  --arg run_id "$BYOC_RUN_ID" \
  --arg run_attempt "${BYOC_RUN_ATTEMPT:-1}" \
  --arg run_url "${BYOC_RUN_URL:-}" \
  --arg commit_sha "${BYOC_COMMIT_SHA:-}" \
  --arg summary "${BYOC_RUN_SUMMARY:-}" \
  '{status:$status,run_id:$run_id,run_attempt:($run_attempt|tonumber),run_url:(if $run_url=="" then null else $run_url end),commit_sha:(if $commit_sha=="" then null else $commit_sha end),summary:(if $summary=="" then null else $summary end)}')

curl --fail --silent --show-error \
  --max-time 10 --retry 2 --retry-all-errors \
  -X POST "${BYOC_STATUS_URL%/}/v1/customer-deliveries/${BYOC_DELIVERY_ID}/status" \
  -H "Authorization: Bearer ${BYOC_STATUS_TOKEN}" \
  -H "Content-Type: application/json" \
  --data "$payload" >/dev/null
'''


def _readme(stack: ProvisioningStack, target: CloudTarget, delivery_id: str, plan_workflow: str, apply_workflow: str, created_at: datetime) -> str:
    callback_secret = _callback_secret_name(delivery_id)
    return f'''# BYOC customer execution package

This package was generated from BYOC template `{stack.template_key}` version `{stack.template_version}`.

## Execution ownership

This is **customer-controlled source export**. BYOC does not execute Terraform in this mode. You own the Git repository, GitHub Actions runners, AWS OIDC roles, Terraform state permissions and approval rules. The existing BYOC managed-execution workflow remains separate.

## Contents

- `main.tf`: fixed, versioned BYOC template. Arbitrary HCL is not accepted by the platform API.
- `backend.hcl.example`: customer-owned S3 backend coordinates; it contains no credentials.
- `terraform.tfvars.example.json`: non-secret inputs and platform tags.
- `manifest.json`: template/version/provenance and per-file SHA-256 digests.
- `.github/workflows/{plan_workflow}`: PR plan workflow; no apply.
- `.github/workflows/{apply_workflow}`: manually dispatched apply workflow that downloads the plan artifact from a successful PR plan run and applies that exact saved plan after the `production` GitHub Environment gate.

## Local customer-run execution

Use a customer AWS identity with permission to access the state bucket and the required resource scope.

```bash
cp backend.hcl.example backend.hcl
terraform init -backend-config=backend.hcl
terraform fmt -check
terraform validate
terraform plan -var-file=terraform.tfvars.example.json
```

Do not commit `.terraform/`, local state, plan files, credentials or secret variable values. Do not run `terraform apply` until you have reviewed the plan and your organization has authorized the change.

## GitHub Actions setup

1. Keep the repository private unless you have intentionally reviewed the information in this package for public release.
2. Add repository variable `BYOC_PLAN_ROLE_ARN` for a customer-created read/plan-only AWS role.
3. Add repository variable `BYOC_APPLY_ROLE_ARN` for a customer-created, resource-scoped apply role.
4. Add repository variable `BYOC_AWS_REGION` with `{target.region}`.
5. Create GitHub Environment `production` and configure required reviewers, prevent self-review where available, and restrict deployment branches.
6. Configure AWS IAM OIDC trust separately for the plan and apply roles. See `CUSTOMER-OIDC.md`; never store AWS access keys in GitHub secrets.
7. Optional delivery status callbacks: create GitHub Actions secret `{callback_secret}` using the one-time token shown by BYOC, and repository variable `BYOC_STATUS_URL` using your publicly reachable HTTPS provisioning API base URL. Each delivery has a distinct secret name and its delivery ID is embedded in the generated workflow, so another stack cannot overwrite this callback credential.
8. Enable Actions artifact access restrictions and use short retention. The PR plan workflow uploads the binary Terraform plan for one day. Terraform plan files can contain sensitive values; users with artifact read access may be able to download them.
9. Enable branch protection and require review before merging infrastructure changes.

## Exact-plan apply sequence

1. Open a pull request containing the exported source.
2. Inspect the `BYOC plan` workflow summary and all proposed resource actions.
3. Record the successful plan workflow run ID and the exact PR head commit SHA.
4. After the PR is approved/merged according to your repository policy, open the `BYOC apply` workflow on the same commit and supply those two values.
5. The workflow checks that the selected plan run is a successful same-repository `pull_request` run for that commit, downloads its one-day artifact, checks SHA-256, waits for the protected `production` Environment, and applies that exact saved plan. Terraform rejects a plan if the underlying state has changed.

The customer is responsible for validating that the reviewed branch and target environment are correct. The apply workflow does not use the BYOC platform worker role.

## State and security notes

- The backend bucket is `{target.state_bucket}` and state key is `{stack.state_key}` in `{target.region}`.
- State bucket versioning, encryption, public access block and lock-file permissions must be verified before use.
- Saved Terraform plan artifacts are sensitive. Keep the repository private, restrict artifact and Actions access, and use the one-day retention configured in the workflow.
- The package never includes AWS credentials, GitHub tokens, the BYOC ExternalId, Terraform state or a managed-execution saved plan.
- No resource is created merely by exporting this package or opening a pull request.
- The workflow applies only the fixed resources represented by this package; changes to the package require normal code review and a new plan.

## BYOC delivery reference

Delivery ID: `{delivery_id}`

Generated: `{created_at.astimezone(timezone.utc).isoformat()}`

This package does not grant access to your cloud account. AWS permissions are supplied by your own OIDC trust policies or local customer identity.
'''


def _oidc_guide(target: CloudTarget, stack: ProvisioningStack) -> str:
    return f'''# Customer AWS OIDC role setup

Create two customer-owned IAM roles for GitHub Actions. Do not reuse the BYOC platform worker role and do not create long-lived access keys.

## GitHub OIDC provider

Confirm the AWS account has the GitHub OIDC provider `token.actions.githubusercontent.com` with audience `sts.amazonaws.com`. If the provider already exists, do not create a duplicate.

## Plan-role trust policy

Replace `OWNER` and `REPOSITORY` with the exact GitHub owner/repository. This subject only permits pull-request workflow tokens from that repository:

```json
{{
  "Version": "2012-10-17",
  "Statement": [{{
    "Effect": "Allow",
    "Principal": {{"Federated": "arn:aws:iam::{target.account_id}:oidc-provider/token.actions.githubusercontent.com"}},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {{
      "StringEquals": {{
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:OWNER/REPOSITORY:pull_request"
      }}
    }}
  }}]
}}
```

The plan role should have only the read permissions needed by the selected Terraform resource and the narrowly scoped S3 backend lock/state access. It must not be able to create, update or delete application resources.

## Apply-role trust policy

Create GitHub Environment `production` first. Replace `OWNER` and `REPOSITORY`:

```json
{{
  "Version": "2012-10-17",
  "Statement": [{{
    "Effect": "Allow",
    "Principal": {{"Federated": "arn:aws:iam::{target.account_id}:oidc-provider/token.actions.githubusercontent.com"}},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {{
      "StringEquals": {{
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:OWNER/REPOSITORY:environment:production"
      }}
    }}
  }}]
}}
```

Apply-role permissions must be limited to the exact resource type/name, the customer-owned state bucket/key and required read/verification APIs. For the `private_s3_bucket` template, scope S3 resource writes to the selected bucket ARN and its policy/versioning/encryption/public-access/ownership configuration APIs. For `private_ecr_repository`, scope ECR repository creation/configuration to the selected repository and ARN. Review IAM actions against the exact Terraform provider version and test them in a disposable account before production.

## GitHub settings

Set repository variables:

- `BYOC_PLAN_ROLE_ARN`
- `BYOC_APPLY_ROLE_ARN`
- `BYOC_AWS_REGION` = `{target.region}`

Protect the `production` Environment with required reviewers and branch restrictions. Artifact access is sensitive because a Terraform plan may contain secret values.
'''


def render_source_files(stack: ProvisioningStack, target: CloudTarget, delivery_id: str, created_at: datetime | None = None) -> dict[str, str]:
    if stack.template_key not in TEMPLATES:
        raise ValueError("Unsupported template")
    slug = _slug(stack)
    created_at = _created_at_utc(created_at)
    template_path = Path(__file__).parent / "templates" / TEMPLATES[stack.template_key]["file"]
    main_tf = template_path.read_text(encoding="utf-8")
    input_key = "bucket_name" if stack.template_key == "private_s3_bucket" else "repository_name"
    tfvars = {
        "aws_region": target.region,
        input_key: stack.inputs_json[input_key],
        "platform_tags": {
            "managed-by": "byoc-platform",
            "byoc-stack-id": stack.id,
            "byoc-template-version": stack.template_version,
        },
    }
    backend = {
        "bucket": target.state_bucket,
        "key": stack.state_key,
        "region": target.region,
        "encrypt": True,
        "use_lockfile": True,
    }
    root = f"infra/byoc/{slug}"
    plan_workflow = f"byoc-plan-{slug}.yml"
    apply_workflow = f"byoc-apply-{slug}.yml"
    plan_name = f"BYOC plan - {slug}"
    apply_name = f"BYOC apply - {slug}"
    files: dict[str, str] = {
        f"{root}/main.tf": main_tf,
        f"{root}/backend.hcl.example": "\n".join(
            f"{key} = {json.dumps(value)}" if isinstance(value, str) else f"{key} = {str(value).lower()}"
            for key, value in backend.items()
        ) + "\n",
        f"{root}/terraform.tfvars.example.json": json.dumps(tfvars, indent=2, sort_keys=True) + "\n",
        f"{root}/.gitignore": ".terraform/\n*.tfstate\n*.tfstate.*\n*.tfplan\ntfplan\nbackend.hcl\ncrash.log\n*.auto.tfvars\n*.auto.tfvars.json\n",
        f"{root}/README.md": _readme(stack, target, delivery_id, plan_workflow, apply_workflow, created_at),
        f"{root}/CUSTOMER-OIDC.md": _oidc_guide(target, stack),
        f"{root}/scripts/byoc-report-status.sh": _callback_script(),
    }
    plan_workflow_content = f'''name: {plan_name}
on:
  pull_request:
    paths:
      - '{root}/**'
      - '.github/workflows/{plan_workflow}'
permissions:
  contents: read
jobs:
  plan:
    if: github.event.pull_request.head.repo.full_name == github.repository
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write
    defaults:
      run:
        working-directory: {root}
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
      - uses: hashicorp/setup-terraform@b9cd54a3c349d3f38e8881555d616ced269862dd
        with:
          terraform_version: "{TERRAFORM_VERSION}"
          terraform_wrapper: false
      - name: Configure AWS plan role with GitHub OIDC
        uses: aws-actions/configure-aws-credentials@b47578312673ae6fa5b5096b330d9fbac3d116df
        with:
          role-to-assume: ${{{{ vars.BYOC_PLAN_ROLE_ARN }}}}
          aws-region: ${{{{ vars.BYOC_AWS_REGION }}}}
          role-session-name: byoc-plan-${{{{ github.run_id }}}}
      - name: Initialize remote state
        run: terraform init -input=false -no-color -backend-config=backend.hcl.example
      - name: Format and validate
        run: |
          terraform fmt -check -recursive
          terraform validate -no-color
      - name: Create reviewed plan
        run: |
          terraform plan -input=false -no-color -var-file=terraform.tfvars.example.json -out=tfplan
          terraform show -no-color tfplan >> "$GITHUB_STEP_SUMMARY"
          sha256sum tfplan > tfplan.sha256
          echo "Plan artifact: byoc-plan-${{{{ github.event.pull_request.head.sha }}}}" >> "$GITHUB_STEP_SUMMARY"
          echo "Plan head commit: ${{{{ github.event.pull_request.head.sha }}}}" >> "$GITHUB_STEP_SUMMARY"
          echo "Plan SHA-256: $(cut -d' ' -f1 tfplan.sha256)" >> "$GITHUB_STEP_SUMMARY"
      - name: Upload short-lived saved plan
        uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02
        with:
          name: byoc-plan-${{{{ github.event.pull_request.head.sha }}}}
          path: |
            {root}/tfplan
            {root}/tfplan.sha256
          if-no-files-found: error
          retention-days: 1
      - name: Report customer CI status to BYOC
        if: always()
        working-directory: {root}
        env:
          BYOC_STATUS_URL: ${{{{ vars.BYOC_STATUS_URL }}}}
          BYOC_DELIVERY_ID: "{delivery_id}"
          BYOC_STATUS_TOKEN: ${{{{ secrets.{_callback_secret_name(delivery_id)} }}}}
          BYOC_RUN_STATUS: ${{{{ job.status }}}}
          BYOC_RUN_ID: ${{{{ github.run_id }}}}
          BYOC_RUN_ATTEMPT: ${{{{ github.run_attempt }}}}
          BYOC_RUN_URL: ${{{{ github.server_url }}}}/${{{{ github.repository }}}}/actions/runs/${{{{ github.run_id }}}}
          BYOC_COMMIT_SHA: ${{{{ github.event.pull_request.head.sha }}}}
          BYOC_RUN_SUMMARY: "PR plan workflow"
        run: bash scripts/byoc-report-status.sh
'''
    apply_workflow_content = f'''name: {apply_name}
on:
  workflow_dispatch:
    inputs:
      plan_run_id:
        description: "Successful PR plan workflow run ID"
        required: true
        type: string
      plan_commit_sha:
        description: "Exact 40-character PR head commit SHA used for that plan"
        required: true
        type: string
permissions:
  contents: read
jobs:
  apply:
    runs-on: ubuntu-latest
    environment: production
    permissions:
      contents: read
      actions: read
      pull-requests: read
      id-token: write
    defaults:
      run:
        working-directory: {root}
    env:
      PLAN_RUN_ID: ${{{{ inputs.plan_run_id }}}}
      PLAN_COMMIT_SHA: ${{{{ inputs.plan_commit_sha }}}}
    steps:
      - name: Validate plan run input
        shell: bash
        run: |
          [[ "$PLAN_RUN_ID" =~ ^[0-9]+$ ]]
          [[ "$PLAN_COMMIT_SHA" =~ ^[0-9a-f]{{40}}$ ]]
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683
        with:
          ref: ${{{{ inputs.plan_commit_sha }}}}
      - name: Validate originating plan run
        env:
          GH_TOKEN: ${{{{ github.token }}}}
        run: |
          gh api "repos/$GITHUB_REPOSITORY/actions/runs/$PLAN_RUN_ID" > "$RUNNER_TEMP/byoc-plan-run.json"
          python - "$RUNNER_TEMP/byoc-plan-run.json" "$PLAN_COMMIT_SHA" "$GITHUB_REPOSITORY" <<'PYCODE'
          import json, sys
          from pathlib import Path
          run = json.loads(Path(sys.argv[1]).read_text())
          expected_sha, expected_repo = sys.argv[2], sys.argv[3]
          if run.get("event") != "pull_request" or run.get("conclusion") != "success":
              raise SystemExit("Selected run is not a successful pull_request workflow run")
          if run.get("head_sha") != expected_sha:
              raise SystemExit("Selected plan run does not match the requested PR head commit SHA")
          head_repo = (run.get("head_repository") or {{}}).get("full_name")
          if head_repo != expected_repo:
              raise SystemExit("Fork-originated plan artifacts cannot be applied")
          expected_path = ".github/workflows/{plan_workflow}"
          if not str(run.get("path", "")).startswith(expected_path):
              raise SystemExit("Selected run did not originate from the BYOC plan workflow")
          pull_requests = run.get("pull_requests") or []
          if not pull_requests or not isinstance(pull_requests[0].get("number"), int):
              raise SystemExit("Selected plan run is not associated with a pull request")
          Path(sys.argv[1] + ".pr-number").write_text(str(pull_requests[0]["number"]))
          PYCODE
          PR_NUMBER=$(cat "$RUNNER_TEMP/byoc-plan-run.json.pr-number")
          gh api "repos/$GITHUB_REPOSITORY/pulls/$PR_NUMBER" > "$RUNNER_TEMP/byoc-pr.json"
          python - "$RUNNER_TEMP/byoc-pr.json" "$PLAN_COMMIT_SHA" <<'PYCODE'
          import json, sys
          from pathlib import Path
          pr = json.loads(Path(sys.argv[1]).read_text())
          expected_sha = sys.argv[2]
          if pr.get("merged") is not True:
              raise SystemExit("The infrastructure pull request must be merged before apply")
          if (pr.get("head") or {{}}).get("sha") != expected_sha:
              raise SystemExit("Merged pull request head does not match the approved plan commit")
          PYCODE
      - name: Download saved plan artifact from the exact run
        env:
          GH_TOKEN: ${{{{ github.token }}}}
        run: gh run download "$PLAN_RUN_ID" --repo "$GITHUB_REPOSITORY" --name "byoc-plan-$PLAN_COMMIT_SHA" --dir .byoc-plan
      - name: Verify saved plan digest
        run: |
          test -s .byoc-plan/tfplan
          test -s .byoc-plan/tfplan.sha256
          (cd .byoc-plan && sha256sum -c tfplan.sha256)
      - uses: hashicorp/setup-terraform@b9cd54a3c349d3f38e8881555d616ced269862dd
        with:
          terraform_version: "{TERRAFORM_VERSION}"
          terraform_wrapper: false
      - name: Configure AWS apply role with GitHub OIDC
        uses: aws-actions/configure-aws-credentials@b47578312673ae6fa5b5096b330d9fbac3d116df
        with:
          role-to-assume: ${{{{ vars.BYOC_APPLY_ROLE_ARN }}}}
          aws-region: ${{{{ vars.BYOC_AWS_REGION }}}}
          role-session-name: byoc-apply-${{{{ github.run_id }}}}
      - name: Initialize remote state and apply the exact reviewed plan
        run: |
          terraform init -input=false -no-color -backend-config=backend.hcl.example
          terraform apply -input=false -no-color -auto-approve .byoc-plan/tfplan
      - name: Report customer CI status to BYOC
        if: always()
        env:
          BYOC_STATUS_URL: ${{{{ vars.BYOC_STATUS_URL }}}}
          BYOC_DELIVERY_ID: "{delivery_id}"
          BYOC_STATUS_TOKEN: ${{{{ secrets.{_callback_secret_name(delivery_id)} }}}}
          BYOC_RUN_STATUS: ${{{{ job.status }}}}
          BYOC_RUN_ID: ${{{{ github.run_id }}}}
          BYOC_RUN_ATTEMPT: ${{{{ github.run_attempt }}}}
          BYOC_RUN_URL: ${{{{ github.server_url }}}}/${{{{ github.repository }}}}/actions/runs/${{{{ github.run_id }}}}
          BYOC_COMMIT_SHA: ${{{{ inputs.plan_commit_sha }}}}
          BYOC_RUN_SUMMARY: "Customer-controlled apply workflow"
        run: bash scripts/byoc-report-status.sh
'''
    files[f".github/workflows/{plan_workflow}"] = plan_workflow_content
    files[f".github/workflows/{apply_workflow}"] = apply_workflow_content
    manifest = {
        "schema_version": 1,
        "platform_release": "0.11.0",
        "delivery_id": delivery_id,
        "stack_id": stack.id,
        "template_key": stack.template_key,
        "template_version": stack.template_version,
        "provider": "aws",
        "account_id": target.account_id,
        "region": target.region,
        "state_bucket": target.state_bucket,
        "state_key": stack.state_key,
        "execution_mode": "customer_controlled_git_or_local",
        "files": {name: hashlib.sha256(content.encode("utf-8")).hexdigest() for name, content in sorted(files.items())},
        "created_at": created_at.isoformat(),
        "exclusions": ["cloud credentials", "GitHub tokens", "ExternalId", "Terraform state", "managed saved plans", "secret values"],
    }
    files["manifest.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    return files


def build_source_export(stack: ProvisioningStack, target: CloudTarget, delivery_id: str, created_at: datetime | None = None) -> tuple[bytes, str, dict[str, str]]:
    files = render_source_files(stack, target, delivery_id, created_at)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.date_time = (2024, 1, 1, 0, 0, 0)  # deterministic ZIP timestamps
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content.encode("utf-8"))
    payload = output.getvalue()
    return payload, hashlib.sha256(payload).hexdigest(), files
