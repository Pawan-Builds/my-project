# BYOC v0.10.0 — provisioning reliability and AWS sandbox patch

This is an **incremental overlay** for the existing `Startup.v2/startupV2` repository after v0.9.0. Do not create a replacement project and do not remove `.env`, `.git`, `.venv`, `node_modules`, PostgreSQL volumes, Keycloak volumes, Terraform state or customer data.

## 1. Back up

From the repository root:

```bash
git status --short
# Commit or make a full backup before extracting the patch.
```

Back up the `provisioning` PostgreSQL database and confirm the backup is readable before applying the SQL migration.

## 2. Overlay the ZIP

Extract `byoc-provisioning-reliability-patch-v0.10.0.zip` into your existing repository root and preserve the folder paths. Allow only the listed project files to be updated. The patch does not contain `.env`.

## 3. Configure the existing `.env`

Keep your v0.8 and v0.9 variables and secrets. Add/verify:

```dotenv
APP_ENV=development
AWS_DEFAULT_REGION=ap-south-1
BYOC_PROVISIONING_NETWORK=byoc-platform-local_provisioning
PROVISIONING_DB_CONNECT_ATTEMPTS=20
PROVISIONING_DB_CONNECT_INITIAL_DELAY_SECONDS=1
PROVISIONING_DB_CONNECT_MAX_DELAY_SECONDS=15
PROVISIONING_PLATFORM_PRINCIPAL_ARN=arn:aws:iam::<ACCOUNT_ID>:role/ByocProvisioningWorker
```

Keep the existing stable `PROVISIONING_EXTERNAL_ID_SECRET` and `PROVISIONING_PLAN_ENCRYPTION_KEY`. Do not add permanent AWS access keys. Follow `docs/provisioning/aws-account-bootstrap-v0.10.md` to deploy the restricted IAM roles and state bucket in your dedicated AWS sandbox account.

## 4. Apply the schema migration

The patch is additive. The target ensures the `provisioning` database exists, re-runs the idempotent v0.9 base migration, and applies v0.10 migration 0002 (`outputs_json` and `verified_at`). It does not drop/recreate tables or volumes.

```bash
docker compose up -d postgres
make migrate-provisioning-v010
```

For local development `PROVISIONING_AUTO_CREATE_SCHEMA=true` also handles the two new columns at startup. Production must use `PROVISIONING_AUTO_CREATE_SCHEMA=false` and apply the explicit migration before deploying.

## 5. Validate and rebuild

```bash
docker compose config --quiet
make test-provisioning
make test
python -m compileall -q services/provisioning-service/app
./scripts/diagnose-provisioning-runtime.sh

docker compose up --build -d provisioning-service provisioning-worker entitlements-service dashboard
docker compose ps -a
curl --fail http://localhost:8009/health
curl --fail http://localhost:8009/ready
curl --fail http://localhost:8009/v1/templates
```

The provisioning API and worker now use the `provisioning-postgres` alias on an explicit shared Docker network. The API `/ready` check depends on PostgreSQL. The worker retries transient DB DNS/connection startup races.

## 6. Authenticate the worker to the AWS sandbox

Use an AWS IAM Identity Center SSO profile on the WSL host. After completing the AWS setup guide, run:

```bash
aws sso login --profile byoc-admin
./scripts/run-provisioning-with-sso.sh byoc-admin arn:aws:iam::<ACCOUNT_ID>:role/ByocProvisioningWorker
```

This starts/recreates only the worker with a one-hour temporary STS session. Re-run only after the session expires and when no apply is in progress. A hosted deployment must use a workload/task role, not this local SSO helper.

## 7. Run a first safe AWS test

Register the `ByocProvisioningSandbox` role ARN and retained state-bucket name in the Provisioning console. Copy the returned target-specific ExternalId into the CloudFormation stack parameter `ExternalId`, update the stack, and then verify the target. Create only a `byoc-` S3 bucket or ECR repository, review the exact plan, approve as owner/admin, and apply. Confirm the resulting resource and saved non-sensitive output.

Do not apply a plan that contains anything other than the expected create action. These two templates do not support update or destroy.

## 8. Important status

This patch improves startup/reliability and supplies a dedicated AWS sandbox integration path. It is not production-certified. Live AWS testing, IAM policy review, Terraform state restore, KMS validation, per-job external isolation, failure injection, observability, billing-backed entitlements and independent security review remain required. See `services/provisioning-service/PRODUCTION_READINESS.md`.
