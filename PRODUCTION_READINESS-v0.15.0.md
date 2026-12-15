# v0.15.0 production-readiness status — Azure provisioning

## Implemented in this increment

- AWS provisioning remains supported; Azure is an additional provider, disabled by default.
- Azure target metadata and additive PostgreSQL migration `0004_azure_targets.sql`.
- Azure Lighthouse managing-tenant identity and separately authorized customer Blob state identity.
- Local Azure CLI mode for WSL development; hosted workload-identity mode for shared/production workers.
- Customer-owned Azure Blob backend with Entra authentication, state locking, and direct state-container RBAC.
- Two pinned AzureRM templates: secure StorageV2 account and Premium ACR.
- Create/no-op-only Terraform plan policy, exact saved-plan hash check, explicit approval, and post-apply ARM property verification.
- Tenant-scoped target and job controls, no client secrets/Storage keys/SAS values stored by BYOC.
- Provisioning page provider selection and Azure-specific fields.
- Bicep templates for Lighthouse subscription registration definition and resource-group assignment.
- `.env` format audit, local Fernet re-encryption helpers, and local Azure CLI worker helper.

## Validation performed in this build environment

- Provisioning service test suite: 31 passed, including Azure-specific tests.
- Python compilation for provisioning application and maintenance scripts: passed.
- `.env.v0.15.template` / environment validator: formatting and duplicate-key inspection performed. Placeholder secrets intentionally fail the validator until generated.
- Bash syntax checks for migration and AWS SSO helper: passed.

## Not verified here

- Docker Compose build/start and actual container health; Docker is not installed in the patch-authoring environment.
- Full Next.js lint/production build; dashboard dependencies are not installed here.
- Terraform CLI `fmt`, `init`, `validate`, plan/apply with AzureRM 5.16.0; Terraform is not installed here.
- Bicep build and deployment; Azure CLI/Bicep are not installed here.
- Live Azure Lighthouse cross-tenant role assumption, state-container authorization, state-lock contention, resource creation, and ARM post-apply verification.
- Azure private networking for state Blob and ACR endpoints in the user's worker hosting network.
- Independent penetration test, workload isolation review, incident/restore exercise, or production SLO evidence.

## Required gates before production customers

1. Use workload identity only; disable Azure CLI mode outside local development/test.
2. Run customer-side Lighthouse registration and assignment only at the designated resource-group scope. Review the delegated role and ensure a customer-controlled revocation path.
3. Ensure the state identity has `Storage Blob Data Contributor` on the specific state container; Lighthouse does not grant Blob data-plane access.
4. Ensure Blob state endpoint routing/DNS works from the real worker network; private endpoints require private DNS/routing. Verify state encryption, versioning, soft delete, locking and restore.
5. Run Terraform format/init/validate and real sandbox create/no-op/revocation/partial-failure/lock-contention tests for both templates.
6. Verify Storage and ACR security properties from ARM after apply. Confirm customers understand ACR has no private endpoint/DNS/VNet setup in v0.15 and must provide its private network path.
7. Set `PROVISIONING_AUTO_CREATE_SCHEMA=false`; rehearse migration and database restore; use KMS-backed plan/state artifact encryption and managed secrets.
8. Use per-job isolated Terraform workers, restricted egress, short-lived OIDC assertions, image pinning/scanning, audit logging and tested credential revocation.
9. Complete independent security assessment and incident, backup, restore and customer communication runbooks.

Automated unit tests are necessary but do not establish production certification. v0.15.0 is a production-oriented implementation increment with explicit live-Azure validation still required.
