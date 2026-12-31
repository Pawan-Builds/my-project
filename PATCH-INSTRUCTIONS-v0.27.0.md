# Apply BYOC v0.27.0 — AWS target and state-backend assurance

**Baseline:** v0.26.0 (`byoc-v0.26.0-worker-sandbox-hardening.zip`). This is an additive overlay. It does not replace `.env`, database volumes, Keycloak data, Redis data, customer records or Terraform state.

## 1. Backup and check the working tree

```bash
cd /mnt/d/Startup.v2/startupV2
git status --short
```

Commit/checkpoint any unrelated work before applying the patch. Do not use `docker compose down -v`, `docker volume prune`, database resets or Terraform state deletion.

## 2. Apply the ZIP

```bash
unzip -o ~/Downloads/byoc-v0.27.0-aws-staging-assurance.zip -d .
git diff --check
```

No new Python dependency, environment variable or database migration is required. Keep your existing `.env` and existing provisioning encryption/KMS configuration.

## 3. Run focused regression checks

```bash
source .venv/bin/activate

python -m compileall -q services packages scripts
ruff check services packages scripts

cd services/provisioning-service
PYTHONPATH=$PWD:../../packages/platform-common python -m pytest -q
cd ../..

python -m pytest -q scripts/tests
python -m json.tool infra/aws/byoc-provisioning-sandbox-v0.10.json >/dev/null
make validate-aws-bootstrap-v027
```

The patch-authoring run passed 83 provisioning tests and 70 script tests. Your local run is the release record for the actual v0.26.0 checkout.

## 4. Rebuild only the provisioning API and worker

```bash
docker compose build provisioning-service provisioning-worker
docker compose up -d --force-recreate provisioning-service provisioning-worker
docker compose ps provisioning-service provisioning-worker
bash scripts/ci/smoke-compose-stack.sh
```

Do not rebuild or reset PostgreSQL/Keycloak volumes. There is no database migration.

## 5. Update the disposable AWS staging role policy

The new worker verification calls require three additional read-only actions on the dedicated state bucket:

- `s3:GetBucketOwnershipControls`
- `s3:GetBucketPolicy`
- `s3:GetBucketPolicyStatus`

Update the existing `byoc-provisioning-sandbox` CloudFormation stack using the patched `infra/aws/byoc-provisioning-sandbox-v0.10.json`. Create and review a CloudFormation change set first. Preserve the existing worker role ARN, target role ARN, bucket, prefix and exact ExternalId. Do not create a new target or rotate the ExternalId just for this policy update. The IAM policy additions are scoped to the configured state bucket; do not grant broad S3 or administrator permissions.

Perform this only in a dedicated disposable staging account. Have an AWS administrator review the change set and permissions before execution.

## 6. Run the read-only local AWS preflight

Authenticate using AWS IAM Identity Center/SSO. Do not paste keys or session tokens into BYOC or source files.

```bash
aws sso login --profile byoc-admin
aws sts get-caller-identity --profile byoc-admin

python scripts/aws_staging_preflight_v027.py \
  --profile byoc-admin \
  --account-id 123456789012 \
  --region ap-south-1 \
  --state-bucket byoc-platform-state-123456789012-test \
  --json-report artifacts/aws-staging-preflight-v027.json
```

Use your actual staging account ID and existing state bucket. For GovCloud or China use the appropriate `--partition` value. The script is read-only and produces a sanitized report; it does not verify BYOC cross-account trust.

## 7. Verify the cross-account target through BYOC

Register the AWS target with the same dedicated staging account, region, target role and pre-created state bucket. Configure the exact target-specific ExternalId in the customer role trust. Trigger **Verify role** from the Provisioning console.

The target must remain unverified until the configured customer role is assumed and all state-bucket checks pass. Do not bypass a failed control or change the validator to accept a weaker state bucket.

## 8. Run the first AWS create-only acceptance

Use the existing fixed `private_s3_bucket` and `private_ecr_repository` templates only. Use unique `byoc-` resource names. Review the actual plan and exact plan SHA-256, obtain owner/admin approval and only then apply. Confirm the resource and audit output in AWS/BYOC. Test state locking and revocation in the disposable account. Do not use production customer infrastructure for this first exercise.

The templates do not support arbitrary updates or destroy. Preserve the state bucket. Review and manually clean up disposable test resources under the staging-account runbook after retaining the state/evidence.

## 9. Full release gate

```bash
make test-release-v027
```

This includes the v0.26 full release gate, worker runtime config validation, AWS target assurance tests and state-policy checks. In addition, the full-platform GitHub Actions workflow must pass on `main`.

Live AWS staging checks are separate; unit tests do not perform live AssumeRole, CloudFormation, Terraform apply or resource cleanup. Follow `docs/provisioning/aws-staging-acceptance-v0.27.0.md` and complete its evidence matrix before enabling a pilot.

## 10. Commit the patch

Stage only the patch files listed in `PATCH-FILES-v0.27.0.txt`; do not stage `.env`, local AWS profiles, credentials, generated Terraform state/plans, or customer evidence by default.
