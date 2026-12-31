# BYOC v0.27.0 build status

## Changes

- Provisioning worker now checks that STS returns the exact configured target role name and account for the target-specific role session.
- S3 state-backend verification is account-bound using `ExpectedBucketOwner` for all bucket metadata and policy reads.
- Verification now requires the same-region bucket, enabled versioning, all four Block Public Access settings, BucketOwnerEnforced ownership, default SSE-S3/SSE-KMS, non-public policy status and explicit deny-insecure-transport policy coverage for the bucket and objects.
- Dedicated AWS bootstrap role policy grants only `GetBucketOwnershipControls`, `GetBucketPolicy` and `GetBucketPolicyStatus` on the configured state bucket in addition to the existing state metadata reads.
- Added a no-mutation AWS SSO/default-credential preflight and sanitized report.
- Added v0.27.0 target-assurance and local-preflight regression tests; no database migration or new environment variables.

## Validation run in the patch-authoring environment

| Check | Result |
|---|---:|
| AWS assurance + affected provisioning-service regression tests | 15 passed, 22 SQLAlchemy/Python sqlite datetime warnings |
| Complete `scripts/tests` suite | 70 passed |
| Python compileall | Passed |
| CloudFormation JSON parse | Passed |
| `make -n test-release-v027` | Passed |
| Git patch apply check and application against reconstructed v0.26.0 baseline | Passed |
| ZIP integrity and 18-file manifest | Passed |

The complete provisioning-service suite must still be run in the user's WSL checkout as part of `make test-release-v027`; it did not complete within the authoring-environment execution window on the final rerun. The focused AWS assurance and affected provisioning tests above did complete.

The unit tests use mocked AWS clients. No live AWS account, STS assume-role call, CloudFormation update, S3 state bucket, Terraform plan/apply, Docker daemon or customer resources were available in the patch-authoring environment. No claim of real AWS integration success is made.

Ruff, Terraform CLI, Docker image/runtime build and the dashboard build were not run in this patch-authoring environment. The existing v0.26.0 local full-platform results remain the baseline; run `make test-release-v027` and the AWS staging acceptance procedure in your WSL project before merging.

## Release limitations

- The live target role must be updated with the three new read-only S3 metadata permissions before target verification will pass.
- The customer-provided state bucket must meet all controls; the patch deliberately fails closed if it does not.
- AWS provisioning remains limited to the existing fixed create-only S3 bucket and ECR repository templates.
- This patch is not production certification; see `PRODUCTION_READINESS-v0.27.0.md`.
