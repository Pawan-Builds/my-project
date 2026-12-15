# AWS provisioning target setup — BYOC v0.9.0

This guide is for a **disposable AWS sandbox account**. Do not start with a production account. v0.9.0 supports two create-only templates: a private S3 bucket and a private ECR repository. Azure/GCP, arbitrary Terraform, update, destroy and drift remediation are not enabled.

## 1. Separate platform and customer identities

Create a dedicated IAM role for the BYOC `provisioning-worker` in the platform account. Configure its ARN as `PROVISIONING_PLATFORM_PRINCIPAL_ARN`. Do not reuse the read-only discovery role. The worker needs narrowly scoped `sts:AssumeRole` permission for the customer provisioning roles that your onboarding process allows.

In the customer sandbox account, create a dedicated role such as `ByocProvisioningSandbox`. Its trust policy must name the exact platform provisioning role and the one-time ExternalId returned when the target is registered. The account ID in the role ARN must equal the account ID entered in BYOC.

Example trust policy shape (replace both ARNs and the ExternalId with actual values; never paste a placeholder as a live policy):

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "AWS": "arn:aws:iam::111122223333:role/ByocProvisioningWorker" },
    "Action": "sts:AssumeRole",
    "Condition": {
      "StringEquals": { "sts:ExternalId": "EXACT_EXTERNAL_ID_SHOWN_BY_BYOC" }
    }
  }]
}
```

Do not use `Principal: "*"`, a broad account principal without additional restrictions, `AdministratorAccess`, or a shared role used by unrelated automation. The customer role must have the minimum permissions required by the selected template and by the customer-owned Terraform state backend. Have a cloud security reviewer validate the final identity and resource policies against the AWS Service Authorization Reference before connecting a non-disposable account.

## 2. Prepare the customer-owned Terraform state bucket

Create the state bucket **before** registering the target. The state bucket is not created by BYOC and must be in the AWS region entered for the target in v0.9.0.

Recommended settings:

- S3 Block Public Access enabled at account and bucket levels.
- Bucket versioning enabled.
- Default server-side encryption enabled (SSE-S3 or a customer-managed KMS key).
- Bucket policy limited to the BYOC customer role and the exact state key prefix.
- CloudTrail data events / access logging according to the customer's policy.
- Lifecycle and retention policy approved by the customer; do not expire current state objects.

The Terraform S3 backend uses native lock files (`use_lockfile = true`). The role requires `s3:ListBucket` for the relevant prefix and object read/write/delete access to its state and `.tflock` object paths. It also needs only the resource API permissions for the chosen S3 or ECR template. S3 backend access and managed-resource permissions are distinct permission scopes; do not confuse the state bucket with the resource bucket that the S3 template creates.

## 3. Register and verify the target

1. Configure platform worker credentials using a dedicated, revocable platform IAM role. Production should use workload identity / instance or task roles, never a long-lived access key in `.env`.
2. Set `PROVISIONING_PLATFORM_PRINCIPAL_ARN` to that dedicated platform role ARN.
3. In the BYOC console, open **Provisioning** and register the customer role ARN, 12-digit account ID, region and state bucket.
4. Copy the ExternalId immediately. The API does not include it in later target-list responses. A retry using the same `Idempotency-Key` returns the same value; a new target request does not.
5. Add the exact ExternalId to the customer role trust policy.
6. Select **Verify role**. The worker assumes the role and calls STS `GetCallerIdentity`; the target becomes `verified` only when the returned AWS account matches the registered account.

The platform never receives a customer access key or secret key. The worker gets a short-lived STS session for a specific target and uses it only for the queued job.

## 4. Create and apply a template stack

1. Create a stack using `private_s3_bucket` or `private_ecr_repository`. Inputs are typed and allowlisted; arbitrary HCL is not accepted.
2. Request a Terraform plan. The worker creates an isolated temporary directory, initializes the pinned Terraform/AWS provider versions, uses the customer's remote state backend, validates the template and produces a saved binary plan.
3. The binary plan is encrypted before it is stored in the BYOC provisioning database. The customer console shows the resource addresses, actions, SHA-256 digest and expiry.
4. An organization owner/admin reviews the plan and explicitly approves that exact digest. Any changed target, template/configuration binding, or expired plan is rejected.
5. Apply is a separate action. The worker re-assumes the customer role and applies the exact saved plan file. It does not silently re-plan after approval.
6. If apply ends with an uncertain result or the worker lease is lost after apply begins, the stack moves to `reconciliation_required`. Inspect the AWS account and the customer's Terraform state before any further action. v0.9.0 intentionally does not auto-retry a possibly partial apply.

AWS resource charges go directly to the customer's AWS account. The BYOC subscription is separate.

## 5. What v0.9.0 does not do

- It does not assume or manage arbitrary customer Terraform roots.
- It does not store customer Terraform state. The state remains in the customer's S3 backend.
- It does not accept arbitrary Terraform source or module URLs.
- It does not implement destroy, stack update, replacement, drift repair or unattended remediation.
- It does not provision Azure or GCP resources.
- It does not deploy customer applications or runtimes.
- It does not certify an AWS account's policies or the security of customer Terraform state on the customer's behalf.
