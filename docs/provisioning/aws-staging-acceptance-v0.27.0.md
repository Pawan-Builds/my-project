# BYOC v0.27.0 — AWS staging account and Terraform state-backend acceptance

## Purpose and scope

v0.27.0 hardens the AWS customer-target verification performed before a provisioning target can be marked `verified`. It also supplies a read-only operator preflight to validate the dedicated AWS staging account and its existing Terraform state bucket before registering the target in BYOC.

The managed AWS provisioning scope remains deliberately limited to the two fixed, create-only templates already shipped: `private_s3_bucket` and `private_ecr_repository`. This release does not add arbitrary Terraform, general EC2/EKS provisioning, updates, replacement or destroy operations. An AWS acceptance pass is not a certification of every AWS service or workload.

## What v0.27.0 enforces

When the provisioning worker assumes the registered customer role, it now verifies:

1. The AWS account ID is exactly the registered 12-digit account.
2. The returned STS assumed-role ARN corresponds to the registered role name and the session created for that target.
3. Every S3 state-bucket read includes `ExpectedBucketOwner` set to the registered account ID.
4. The state bucket is in the configured region.
5. S3 versioning is `Enabled`.
6. All four S3 Block Public Access controls are enabled.
7. S3 Object Ownership is `BucketOwnerEnforced`.
8. Default server-side encryption is SSE-S3 or SSE-KMS.
9. S3 policy status does not classify the bucket policy as public.
10. The bucket policy explicitly denies all S3 actions over both the bucket and its objects when `aws:SecureTransport` is false.

The CloudFormation bootstrap policy has only the additional read permissions needed for the new checks. They are scoped to the single configured state bucket. It does not grant `s3:*` on the state bucket.

## 1. Prepare a dedicated staging AWS account

Use a disposable, non-production AWS account owned by the operator/customer. Enable MFA, use AWS IAM Identity Center (SSO) for human access, and create an AWS Budget with alerts. Never create or use root access keys. Do not run the first acceptance exercise against a paying customer's production account.

Choose one workload region. The target role and state bucket must belong to the expected account, and the state bucket must be in the same region as the target.

## 2. Check the local AWS identity and state bucket (read-only)

Authenticate using an AWS SSO profile:

```bash
aws sso login --profile byoc-admin
aws sts get-caller-identity --profile byoc-admin
```

The displayed account must match the dedicated staging account. The preflight uses the normal AWS SDK credential chain (or the named profile); it does not accept keys or ExternalIds as CLI arguments.

```bash
python scripts/aws_staging_preflight_v027.py \
  --profile byoc-admin \
  --account-id 123456789012 \
  --region ap-south-1 \
  --state-bucket byoc-platform-state-123456789012-test \
  --json-report artifacts/aws-staging-preflight-v027.json
```

For GovCloud or China partitions, add `--partition aws-us-gov` or `--partition aws-cn` respectively.

The script is read-only. It checks the current AWS identity and the existing state bucket with the same validation helper used by the provisioning worker. The JSON report masks the account ID to its last four digits and does not contain credentials, role ExternalIds or bucket names. Do not attach raw terminal credential diagnostics to tickets.

A local preflight pass does **not** prove that the BYOC platform can assume the customer role. The next step exercises the exact platform principal and per-target ExternalId.

## 3. Bootstrap the platform worker role, customer role and state bucket

Use the existing dedicated-account bootstrap and policy, not an administrator role in the runtime worker:

- `docs/provisioning/aws-account-bootstrap-v0.10.md`
- `infra/aws/byoc-provisioning-sandbox-v0.10.json`

The bootstrap template creates a dedicated platform worker role, a customer-side provisioning role, and a retained customer-owned S3 state bucket. The target role trust must identify the exact `PROVISIONING_PLATFORM_PRINCIPAL_ARN` and the per-target `sts:ExternalId` returned by BYOC. Keep the account and region consistent with the target.

The customer state bucket must retain its versioning, encryption, ownership controls, public-access block and TLS-only bucket policy. Do not delete the state bucket or its object versions when cleaning up a test stack.

The policy supplied by the bootstrap is a narrow starter policy for the two shipped templates. Independently review it against the exact provider/API operations, the state prefix and the S3 lock-file operations before use. Do not replace it with broad `AdministratorAccess`, `PowerUserAccess` or an unrestricted `s3:*` policy.

## 4. Register and verify the target in BYOC

1. Open the Provisioning page while signed in to the intended staging organization.
2. Register the AWS account ID, region, customer role ARN and the pre-created state bucket/key prefix.
3. Copy the per-target ExternalId from the target-creation response and update the customer role trust through the approved bootstrap process. The ExternalId is not an AWS password, but it is confidential configuration: do not put it in source control, chat, reports or command-line history.
4. Trigger **Verify role**. The provisioning worker calls STS `AssumeRole`, validates the account and role identity, then checks the state bucket controls described above.
5. Confirm the target reaches `verified`. Any failed preflight leaves the target unverified; do not bypass it.

The ExternalId is encrypted at rest by the existing provisioning artifact-encryption mechanism and is not included in ordinary target-list responses. Do not expose it in logs or evidence.

## 5. Run the first managed provisioning test

Use only a globally unique resource name beginning with `byoc-`. The current AWS templates are `private_s3_bucket` and `private_ecr_repository` and are create-only.

1. Create a stack using one of those fixed templates.
2. Request a Terraform plan and wait for the job to complete.
3. Inspect the resource actions and exact plan SHA-256.
4. Have an organization owner/admin approve that exact SHA-256 after reviewing the plan.
5. Apply only the approved plan.
6. Verify the resource in the AWS console and in the BYOC stack outputs/audit history.

Terraform uses the customer-owned, versioned S3 backend and S3 lock file. The plan/apply path refuses non-create actions; do not change that guard to make a test pass.

## 6. Failure and revocation acceptance

In the disposable staging account, record separate outcomes for:

- wrong account ID;
- wrong target role or trust principal;
- incorrect ExternalId;
- absent state-bucket permission;
- wrong bucket owner or region;
- suspended versioning;
- any missing Block Public Access flag;
- missing `BucketOwnerEnforced` ownership controls;
- missing default encryption;
- a public bucket policy;
- a bucket policy that does not explicitly deny insecure transport;
- revoked role trust before a queued job starts;
- provider/network failure during a plan.

For a worker loss or uncertain failure after apply starts, do not blindly retry. The existing recovery state is `reconciliation_required`; inspect AWS resources and Terraform state, then reconcile under the operator runbook.

## 7. Cleanup and evidence

The current fixed templates intentionally do not support general update/destroy. Preserve the Terraform state bucket. For disposable resources created by this test, export the stack and audit evidence, then have an AWS operator review the exact resources and perform documented manual cleanup in the staging account. Never delete state objects before confirming the resources are no longer managed and the evidence has been retained.

Record the release commit, AWS account suffix, region, target ID, template/version, plan SHA-256, job IDs, resource IDs, approval actor, audit evidence and cleanup result. Mask account and organization identifiers in shared evidence. Never record access keys, session tokens, ExternalIds, raw Terraform plans/state or unredacted customer information.

## Go/no-go boundary

A successful local unit test, S3 preflight, role verification or single AWS staging apply is evidence for that exact tested path only. Before a real customer pilot, also complete independent least-privilege IAM review, KMS/key recovery, state-lock contention tests, worker/job isolation and egress review, role revocation/reconciliation drills, tenant isolation tests, backup/restore, monitoring/alerting and security review. Do not claim arbitrary AWS provisioning, EC2/EKS lifecycle management or general production readiness from this release.
