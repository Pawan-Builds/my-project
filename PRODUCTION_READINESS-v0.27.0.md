# BYOC v0.27.0 — AWS staging assurance and production-readiness boundary

## Delivered

- Exact registered AWS target account and configured assumed-role name are checked after STS `AssumeRole`.
- ExternalId remains per-target and encrypted at rest by the existing provisioning artifact cipher.
- Every S3 backend metadata/policy call specifies the registered account as `ExpectedBucketOwner`.
- State bucket verification covers region, versioning, all four bucket-level Block Public Access controls, BucketOwnerEnforced, SSE-S3/SSE-KMS, policy non-public status and a bucket/object-scoped explicit TLS deny.
- The dedicated-account CloudFormation bootstrap policy grants the corresponding new metadata-read actions only on the configured state bucket.
- A read-only operator preflight can validate the SSO/default AWS identity and state bucket before registering a target. It does not create, write, lock, update or delete AWS resources.

## Exact supported AWS scope

The existing fixed templates are:

- `private_s3_bucket`
- `private_ecr_repository`

Provisioning is create-only and plan-hash-bound. This release does not add arbitrary HCL, EC2/EKS general lifecycle, resource updates/replacements, destroy, or automatic adoption of arbitrary existing resources. Keep customer state in the pre-created customer-owned state bucket; do not use a managed-resource template to create the backend bucket that the same stack needs during initialization.

## Required staging acceptance before a pilot

1. Update the existing customer staging CloudFormation stack using the v0.27 bootstrap template and a reviewed change set. Preserve the existing ExternalId and resource names; apply only the additional state-bucket read permissions.
2. Run the local `aws_staging_preflight_v027.py` with a named AWS SSO profile and compare its account suffix/region to the intended disposable account.
3. Register a target in BYOC, configure the exact per-target ExternalId in its trust policy and trigger the worker's Verify role operation.
4. Verify that the target stays unverified if the role, account, state bucket owner, region, versioning, public access, ownership controls, encryption, public policy or TLS deny is incorrect.
5. Run both shipped templates in the disposable account; inspect actual plans and exact hashes before owner/admin approval and apply.
6. Verify S3 backend lock contention with concurrent plan attempts, state-version recovery, prefix isolation and that role permissions do not authorize actions outside the `byoc-*` resource boundary.
7. Revoke target-role trust and confirm new jobs cannot start; test interrupted apply reconciliation without blind retries.
8. Verify audit events, resource outputs, cloud cost, alerting, cleanup and restoration of the state bucket.
9. Independently review IAM trust/permission policies, secrets/KMS, worker isolation/egress, tenant isolation and penetration-test findings.

Record evidence using masked account/organization identifiers. Never record access keys, session tokens, ExternalIds, raw Terraform state or saved plan artifacts.

## Still blocks production launch

- Live AWS disposable-account acceptance is an operator task; mocked tests do not substitute for it.
- Dedicated per-job VM/microVM or reviewed isolation equivalent and strict egress controls are still required before processing hostile customer build workloads.
- AWS role revocation, state lock contention, account/tenant isolation, worker crash and partial apply/reconciliation need live fault-injection evidence.
- Azure and GCP need separate live-account acceptance; this patch does not qualify them.
- Real BuildKit/mTLS builds, registry publication, customer-agent deployment and rollback remain separate live acceptance gates.
- Razorpay live merchant/payment/webhook and NEFT reconciliation, GST/legal review, customer support/on-call, production HTTPS ingress, managed database, observability, backup/restore and independent security review remain required.

**Release decision:** v0.27.0 materially strengthens AWS target verification and provides reproducible staging evidence tooling. A green local release suite is necessary but not sufficient to call the platform production-ready. Do not enable unrestricted production provisioning until the live staging and remaining platform gates above are passed.
