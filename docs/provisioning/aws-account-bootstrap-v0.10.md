# BYOC v0.10.0 — dedicated AWS sandbox bootstrap

This guide configures a **disposable development/test AWS account** for the v0.9/v0.10 AWS provisioning slice. It is not a production account onboarding runbook. v0.10 supports only the `private_s3_bucket` and `private_ecr_repository` create-only templates in AWS.

## Security rules

- Do not create access keys for the AWS root user. Enable MFA on root and keep it for account/billing recovery only.
- Use AWS IAM Identity Center (AWS SSO) for your human CLI login.
- The local worker receives a one-hour temporary STS session for the dedicated `ByocProvisioningWorker` role. The worker then assumes `ByocProvisioningSandbox` with the per-target ExternalId.
- Never paste an AWS root password, root access key, IAM user access key, or permanent access secret into BYOC, `.env`, source code, tickets, or chat.
- The `ByocProvisioningSandbox` role is limited to the state bucket plus `byoc-*` S3 buckets and ECR repositories. Keep the `byoc-` resource prefix.
- Use a small AWS Budget with actual and forecast alerts (for example 50%, 80% and 100%). Budgets are alerts, not a hard spend cap and can lag actual usage.

References: [AWS root-user best practices](https://docs.aws.amazon.com/IAM/latest/UserGuide/root-user-best-practices.html), [AWS IAM Identity Center CLI configuration](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html), [AWS third-party role access and ExternalId](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_common-scenarios_third-party.html).

## 1. Prepare the dedicated AWS account

1. Sign in to the AWS console with the new account's root identity once, enable MFA, verify billing contacts, and do not create root access keys.
2. Enable IAM Identity Center in the region where your organization will manage Identity Center. Create a named human user and assign that user to this sandbox account.
3. For the initial CloudFormation bootstrap, use a temporary administrative Identity Center permission set on this **dedicated sandbox account**. Do not use that human identity as the provisioning worker identity. The CloudFormation template creates the separate, limited runtime roles.
4. Create an AWS Budget with notifications. A $10–$25 monthly test budget is a sensible starting alert threshold, not a guarantee that spend cannot exceed it.
5. Pick one workload region, for example `ap-south-1`. The S3 state bucket and the provisioning target must use the same region.

## 2. Configure an AWS SSO profile on Ubuntu/WSL

Install AWS CLI v2 on the WSL/Ubuntu host if it is not already installed. Then run:

```bash
aws --version
aws configure sso --profile byoc-admin
```

The wizard asks for the IAM Identity Center start URL, the **Identity Center region** (not necessarily your workload region), the account, and the permission set. Then authenticate:

```bash
aws sso login --profile byoc-admin
aws sts get-caller-identity --profile byoc-admin
```

Confirm the returned `Account` is your dedicated sandbox account. The ARN will be an STS `assumed-role` ARN. In the IAM console, open **IAM → Roles**, find the `AWSReservedSSO_<permission-set>_<suffix>` role corresponding to the permission set you selected, and copy its **IAM role ARN** (not the STS session ARN). This is the `BootstrapPrincipalArn` parameter below.

## 3. Deploy the sandbox roles and Terraform state bucket

Choose a globally unique lower-case S3 name, for example `byoc-platform-state-<12-digit-account-id>-<random-suffix>`. S3 bucket names are globally unique, so change the suffix if AWS reports that it is already taken.

From the repository root:

```bash
export AWS_DEFAULT_REGION=ap-south-1
export BOOTSTRAP_PRINCIPAL_ARN='arn:aws:iam::<ACCOUNT_ID>:role/aws-reserved/sso.amazonaws.com/<AWSReservedSSO_ROLE_NAME>'
export STATE_BUCKET_NAME='byoc-platform-state-<ACCOUNT_ID>-<unique-suffix>'

aws cloudformation deploy \
  --profile byoc-admin \
  --region "$AWS_DEFAULT_REGION" \
  --stack-name byoc-provisioning-sandbox \
  --template-file infra/aws/byoc-provisioning-sandbox-v0.10.json \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
    BootstrapPrincipalArn="$BOOTSTRAP_PRINCIPAL_ARN" \
    StateBucketName="$STATE_BUCKET_NAME" \
    StateKeyPrefix=byoc-state \
    ExternalId=REPLACE-AFTER-TARGET-REGISTRATION
```

The stack creates:

- `ByocProvisioningWorker`: trust is limited to the specified Identity Center permission-set role; its only AWS permission is to assume the target role.
- `ByocProvisioningSandbox`: trusts the worker role only when the configured `sts:ExternalId` matches; it can manage only the v0.9 template resources with the `byoc-` prefix and the dedicated state bucket path.
- A customer-owned S3 state bucket with versioning, SSE-S3 default encryption, BucketOwnerEnforced ownership, all four S3 Block Public Access switches, and a deny-insecure-transport bucket policy. Retention is set so stack deletion does not delete Terraform state.

Display the stack outputs:

```bash
aws cloudformation describe-stacks \
  --profile byoc-admin \
  --region "$AWS_DEFAULT_REGION" \
  --stack-name byoc-provisioning-sandbox \
  --query 'Stacks[0].Outputs' \
  --output table
```

Record these outputs:

- `ProvisioningWorkerRoleArn`
- `ProvisioningSandboxRoleArn`
- `TerraformStateBucketName`
- `TerraformStateKeyPrefix`

The first ARN becomes `PROVISIONING_PLATFORM_PRINCIPAL_ARN`; the second is the target role ARN entered in the BYOC console.

## 4. Configure the existing BYOC `.env`

Do not replace `.env`. Keep the existing v0.8/v0.9 secrets and service settings. Add/update the following values from your actual AWS stack outputs:

```dotenv
AWS_DEFAULT_REGION=ap-south-1
PROVISIONING_PLATFORM_PRINCIPAL_ARN=arn:aws:iam::<ACCOUNT_ID>:role/ByocProvisioningWorker
BYOC_PROVISIONING_NETWORK=byoc-platform-local_provisioning
PROVISIONING_DB_CONNECT_ATTEMPTS=20
PROVISIONING_DB_CONNECT_INITIAL_DELAY_SECONDS=1
PROVISIONING_DB_CONNECT_MAX_DELAY_SECONDS=15
```

Also ensure these already-existing v0.9 settings are present and unique for your local environment:

```dotenv
PROVISIONING_EXTERNAL_ID_SECRET=<random-long-local-secret>
PROVISIONING_PLAN_ENCRYPTION_KEY=<Fernet-key>
PROVISIONING_KMS_KEY_ID=
PROVISIONING_AUTO_CREATE_SCHEMA=true
```

Generate the two development values in the WSL project virtual environment:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep both stable. The Fernet key is local development encryption only. Do not use `APP_ENV=production` with Fernet; production must use the KMS envelope-encryption path and a reviewed KMS policy. Do not add `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` to `.env`.

## 5. Apply the v0.10 runtime and schema fix

Back up the repository and current database first. Then extract the v0.10 ZIP at the existing repository root. Preserve `.env` and all Compose volumes.

```bash
docker compose config --quiet
docker compose up -d postgres
make migrate-provisioning-v010
./scripts/diagnose-provisioning-runtime.sh
```

The migration target ensures the database exists, safely re-runs the idempotent v0.9 base migration, and then applies migration 0002. It does not recreate any database or volume.

The patch places Postgres, the provisioning API and the worker on an explicit shared `provisioning_runtime` Docker network. Provisioning connects to the stable DNS alias `provisioning-postgres`; the worker retries transient database startup failures before exiting. The `/ready` API endpoint checks PostgreSQL rather than only reporting process liveness.

Rebuild affected services:

```bash
docker compose up --build -d provisioning-service provisioning-worker entitlements-service dashboard
```

## 6. Pass only temporary platform-role credentials to the local worker

The human SSO profile is the source identity. The script signs in through SSO, assumes the `ByocProvisioningWorker` role for one hour, injects only those temporary STS values into the worker container, and recreates only that worker:

```bash
./scripts/run-provisioning-with-sso.sh byoc-admin "$WORKER_ROLE_ARN"
```

Define `WORKER_ROLE_ARN` from the `ProvisioningWorkerRoleArn` output first, or pass the full ARN directly. The script verifies the worker's STS caller identity but does not print secret values. Re-run it after the one-hour session expires, only when no provisioning apply is in progress. Do not manually store the temporary session values.

For a hosted deployment, do not use this local SSO script: attach `ByocProvisioningWorker` (or its equivalent scoped role) to the worker task/instance using the hosting platform's workload identity. Do not bake keys into an image.

## 7. Register the customer AWS target in BYOC

1. Open `http://localhost:3000/console/provisioning` and sign in.
2. Create an AWS target using the account ID, workload region, `ProvisioningSandboxRoleArn`, `TerraformStateBucketName`, and state prefix `byoc-state`.
3. The target-creation response displays a unique per-target `external_id`. Copy it from the trusted console/API response. AWS ExternalIds are identifiers used to mitigate the confused-deputy problem; they are not AWS access keys.
4. Update the CloudFormation stack with that ExternalId. Reuse the same template/parameters from step 3, replacing only `ExternalId` with the exact value. `aws cloudformation deploy` updates the stack's target-role trust condition.
5. After the stack update completes, click **Verify role** in the console. The worker assumes the target role, verifies the 12-digit account, and checks that the state bucket is in-region, versioned, private and encrypted.
6. Create only test names beginning `byoc-`, such as `byoc-demo-assets-<unique-suffix>` and `byoc-api`. Generate a plan, inspect it, approve it with an owner/admin, then explicitly apply. Verify the result in S3/ECR and in the stack output display.

Never click Apply if the reviewed plan contains anything other than the intended create actions. Do not try updates/deletes; the v0.10 templates remain create-only.

## 8. Health checks and diagnostics

```bash
make test-provisioning
make test
./scripts/diagnose-provisioning-runtime.sh
curl --fail http://localhost:8009/health
curl --fail http://localhost:8009/ready
curl --fail http://localhost:8009/v1/templates

docker compose ps -a
docker compose logs --tail=120 provisioning-service provisioning-worker
```

A working `/health` does not by itself prove the worker works. The diagnostic script must show DNS resolution for `provisioning-postgres`, `SELECT 1` from the worker container, API readiness, and no repeating worker crash trace.

## Scope and launch warning

The single-account bootstrap is deliberately for a dedicated disposable test account. v0.10 still does not provide multi-tenant production sandboxing, external per-job VM/microVM isolation, Azure/GCP provisioning, arbitrary Terraform, update/destroy, full drift repair, or billing-enforced entitlements. It is an AWS sandbox integration milestone, not production certification. Complete the service `PRODUCTION_READINESS.md` gates and independently review the IAM/CloudFormation policy before any production customer account is connected.
