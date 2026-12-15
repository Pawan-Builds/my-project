# v0.16.0 — GCP provisioning readiness and release gates

## Implemented in this patch

- GCP project-scoped target registration with strict project ID and service-account email validation.
- Local ADC and hosted `external_account` Workload Identity Federation credential modes.
- Rejection of service-account private-key JSON and external-account configs that embed a single service-account impersonation URL.
- Separate target and state service-account impersonation.
- State project identity check and state bucket project-number ownership check.
- GCS bucket preflight for object versioning, uniform bucket-level access, public access prevention and list permission.
- GCS Terraform backend using a customer-owned pre-created bucket, tenant-scoped prefix, separate state service-account impersonation and native Terraform state locking.
- Create-only GCS Storage and Artifact Registry templates with exact Google provider pin `8.12.0`.
- Plan policy rejects updates, replacements and deletes; apply uses the exact encrypted saved plan and approved SHA-256.
- Post-apply verification of GCS public-access controls/versioning/UBLA and Artifact Registry Docker format/immutable tags.
- Additive GCP migration, Console fields, and ADC/WIF helper tooling.

## Not yet live-verified in this build environment

- Actual GCP Workload Identity Federation exchange from the platform's production hosting runtime.
- Target and state service-account impersonation against customer projects.
- Real `terraform init`, `validate`, plan and apply using Google provider `8.12.0`.
- GCS state locking under simultaneous plans and crash/lease expiry.
- Live creation and API verification of GCS bucket and Artifact Registry resources.
- Full Docker image build, Compose startup and full Next.js production build.
- Independent security review, penetration tests and resource quota/failure-injection tests.

The reconstruction environment did not have Docker or Terraform installed, and it could not install Google SDK packages from the public package index. Unit tests exercise schema, configuration, identity-boundary, backend-generation and policy behavior without contacting GCP. Do not treat the test suite as live provider certification.

## Mandatory production gates

1. Decide and document the platform hosting identity and WIF trust configuration. The current host/runtime choice is an architectural decision; do not deploy a wildcard WIF principal.
2. Review the external-account credential file and WIF attribute mappings/conditions. Ensure it does not contain a credential-source executable or URL outside the controlled platform deployment config; reject service-account key JSON.
3. Use separate target and state service accounts per customer target. The target SA gets only the target project custom role. The state SA receives project metadata read on the state project and the GCS object/bucket role on the dedicated bucket only.
4. Confirm state bucket ownership, versioning, uniform bucket-level access, Public Access Prevention, IAM, retention, backups and restore. Test GCS lock contention and state recovery.
5. Test the pinned Terraform CLI `1.10.5` and Google provider `8.12.0` in a disposable GCP project. Reconcile provider checksums and lock files and inspect the actual plan before approval.
6. Test enabled/disabled APIs, missing billing, quota exhaustion, IAM revocation, token expiry, network partition, worker death during apply, partial create and reconciliation-required workflow.
7. Confirm that the target role cannot delete resources or mutate resources outside the shipped `byoc-` template boundary. Confirm Artifact Registry access is IAM restricted. Network-private access needs a separate Private Service Connect/VPC design and is not provided here.
8. Apply and rehearse migration `0005_gcp_targets.sql` against a restored v0.15 PostgreSQL backup. Verify restore, schema verification and tenant-isolation tests.
9. Run independent security review and penetration testing; verify worker isolation, egress restrictions, secrets/KMS management, audit events, alert routing, SLOs, on-call, retention and incident runbooks.
10. Do not advertise GCP Cloud Run/GKE application deployment, import/adoption, drift management, update/destroy or arbitrary Terraform. Those are not v0.16 features.

## Release status

This patch is an implementation milestone with backend regression coverage. It is **not production-certified** until the mandatory live cloud and security gates above are complete.
