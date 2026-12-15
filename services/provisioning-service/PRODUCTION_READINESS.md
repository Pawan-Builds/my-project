# v0.10.0 AWS provisioning reliability — readiness status

v0.10.0 is an incremental reliability and AWS sandbox integration release on top of v0.9.0. It fixes the reported Docker DNS/worker-startup failure path and adds stricter state-backend and post-apply verification. It is **not production-certified**.

## Added in v0.10.0

- An explicit shared Docker `provisioning_runtime` network with stable `provisioning-postgres` DNS alias for PostgreSQL, plus the provisioning API and worker.
- Provisioning database URL changed to the explicit network alias; worker startup performs bounded exponential retry for transient DB/DNS unavailability.
- API liveness and database readiness are separated (`/health` and `/ready`); worker health check verifies a DB query.
- Additive migration `0002_provisioning_verification.sql` adds safe resource outputs and `verified_at` metadata to stacks. Development schema bootstrap handles existing v0.9 tables; production fails closed until migration 0002 is applied.
- Preflight verification of customer-owned Terraform state bucket region, versioning, Block Public Access and default encryption.
- Post-apply S3/ECR resource verification before a stack can be marked deployed; non-sensitive outputs only are saved.
- A dedicated-account CloudFormation bootstrap template for `ByocProvisioningWorker`, `ByocProvisioningSandbox` and a retained versioned/private/encrypted S3 state bucket.
- Local SSO helper that passes a short-lived STS worker-role session to the provisioning worker without storing long-lived AWS credentials in `.env`.
- Runtime diagnostic script and regression tests for transient DNS retry, state bucket controls and resource verification metadata.

## Explicit scope limits

- Only AWS is enabled, with two fixed create-only templates: `private_s3_bucket` and `private_ecr_repository`.
- Names must start with `byoc-` to fit the sandbox IAM permission boundary.
- No Azure/GCP provisioning, arbitrary user Terraform/HCL, updates, deletes, drift remediation, Kubernetes provisioning, customer app deployments, or public/private beta feature completeness.
- The local SSO helper's one-hour credentials are for disposable-account testing only. Hosted workers must use their runtime workload identity/task role, not static keys.

## Mandatory gates before production customers

1. Exercise the CloudFormation stack and IAM permissions in a disposable AWS account. Verify S3 state lock contention (`.tflock`), S3 bucket create, ECR repository create, permission denial outside `byoc-*`, and cross-account account-ID mismatch.
2. Verify role revocation while jobs are queued and running. Do not auto-retry an uncertain apply; reconcile AWS resources and state first.
3. Independently review the platform and target role trust, ExternalId, S3 state-bucket policy, KMS grants and all resource permissions. The supplied role is a narrow starter policy for the two shipped templates, not a general customer IAM policy.
4. Run Terraform fmt/init/validate/plan/apply against the pinned provider version, confirm lock-file/provider checksums, and review an actual AWS plan before approval.
5. Rehearse migration 0002 on a production-like v0.9 PostgreSQL backup. Test backup restore, encrypted DB/backup storage, KMS key rotation and KMS data-key recovery.
6. Implement externally isolated per-job execution (disposable VM/microVM or reviewed equivalent), resource quotas, restricted egress, worker fencing, and provider/plugin supply-chain controls.
7. Complete end-to-end tenant isolation, API abuse, concurrency, fault-injection, load and independent penetration tests.
8. Integrate billing-backed entitlements; the development entitlement flag is not production billing evidence.
9. Add secrets management, service identity/mTLS, TLS/WAF/rate limits, durable workflow/orchestration, logs/metrics/traces, alerts, SLOs, incident/on-call runbooks, retention and deletion controls.
10. Review terms, privacy/DPA, customer authorization language, cost assumptions, cloud-bill separation, support boundaries and customer communication plans.

Passing unit tests and a working local sandbox do not satisfy these gates. The release is a controlled engineering milestone, not permission to provision critical customer infrastructure.

## v0.11.0 customer deployment mode readiness

The v0.11.0 code adds customer-controlled source export and GitHub PR execution modes. This does not by itself make customer-owned deployment production-certified.

Before enabling this workflow for production repositories:

1. Run the generated source package against the pinned Terraform/provider versions and inspect the Terraform plan/apply for each supported template.
2. Test the GitHub App after granting only Metadata read, Contents read/write and Pull requests read/write. Confirm PR creation is limited to the selected, connected repository and that installation tokens expire/revoke correctly.
3. Create separate customer AWS OIDC plan and apply roles. Validate `aud` and exact `sub` trust conditions, customer state-bucket/key access and `.tflock` access. Prove plan role cannot mutate resources and apply role cannot affect anything outside the intended resource/state prefix.
4. Test GitHub Environment required reviewers, branch restrictions, same-repository PR-only plan job, merged-PR exact-commit check, plan artifact retention/access, digest verification and exact saved-plan apply.
5. Confirm callback credentials are unique per delivery, encrypted at rest with production KMS, never emitted in delivery history/logs, and cannot update another tenant's delivery. Test replay and out-of-order callback rejection.
6. Ensure local/dev callback URLs are not published to GitHub-hosted runners. A callback endpoint must be public HTTPS behind production ingress, WAF/rate limiting and appropriate network controls.
7. Validate repository-private access, Action pinning/update policy, branch protection, workflow ownership, audit trail and emergency revocation.
8. Complete the existing v0.10 managed worker isolation, KMS/key recovery, database restore, observability, billing entitlement and independent security/penetration-test gates.

A GitHub PR or source export never changes cloud resources. Customer-controlled apply is a distinct customer action and is governed by the customer's GitHub Environment and AWS IAM policies. The platform still supports only the two fixed AWS templates; Azure/GCP, arbitrary HCL, update/destroy and general-purpose customer application deployments remain out of scope.


## v0.16.0 GCP provisioning readiness

The v0.16 GCP provider is a fixed-template provisioning foundation, not a production certification. Before any production customer rollout:

1. Run a disposable GCP project integration test for both shipped templates with the exact pinned Terraform and Google provider versions. Verify provider plugin checksums and lock-file review.
2. Validate production Workload Identity Federation from the actual platform hosting identity. Credential config must be `external_account`, must not embed one service-account impersonation URL, and must not use service-account private-key JSON. Restrict pool/provider attribute conditions to the exact platform worker identity.
3. Test separate target and state service-account impersonation. The target service account receives only the included custom create-only role; the state account receives only the state bucket custom role and project metadata read. Do not grant project Owner, Editor or broad Storage Admin to the worker.
4. Verify the state bucket's project-number ownership, Object Versioning, uniform bucket-level access, Public Access Prevention, prefix list, state locking under concurrent plans, and recovery from an older object generation.
5. Test project API enablement, billing-disabled projects, quota failures, IAM revocation while jobs are queued/running, token expiry, provider throttling, partial apply and reconciliation-required transitions.
6. Exercise both GCS and Artifact Registry template creates in a disposable project. Prove that names outside the `byoc-` sandbox policy and every update/replace/delete plan are rejected. Confirm Artifact Registry access is IAM-restricted; network-private access requires separately designed VPC Service Controls or private connectivity.
7. Rehearse migration `0005_gcp_targets.sql` on a restored v0.15 database. Validate the production schema verifier, backup restore, KMS-backed encryption, credential revocation and tenant isolation.
8. Run independent security testing, worker isolation/egress review, abuse/rate tests, observability/alerting and on-call/recovery exercises.

Local ADC is development-only. It must not be used in production. The v0.16 release does not implement Cloud Run/GKE application deployment, private endpoint/DNS management, GCP existing-resource import, drift remediation, update/destroy or arbitrary HCL.
