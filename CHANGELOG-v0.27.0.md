# BYOC v0.27.0 — AWS staging account and Terraform state-backend assurance

- Bind successful STS verification to the configured target role name and target account, in addition to using the target-specific ExternalId.
- Verify S3 state-bucket ownership with `ExpectedBucketOwner` on every metadata/policy read.
- Require same-region state bucket, enabled versioning, all S3 Block Public Access settings, `BucketOwnerEnforced`, default SSE-S3/SSE-KMS, non-public bucket policy status and an explicit TLS-only bucket-policy deny.
- Extend the dedicated AWS bootstrap role policy with only the three state-bucket metadata-read actions needed for ownership, policy and policy-status verification.
- Add a read-only AWS SSO/profile preflight and sanitized JSON evidence report.
- Add regression tests for wrong account/role, wrong state-bucket region, ownership, encryption, public policy and missing TLS enforcement.
- No database migration, new environment variable, customer-data rewrite, AWS resource mutation or new cloud template is introduced.

**Scope remains limited:** the existing AWS create-only S3 and ECR templates only. This is an AWS staging-assurance milestone, not production certification or general-purpose AWS provisioning.
