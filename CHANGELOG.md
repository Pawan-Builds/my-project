# Changelog

## v0.24.0 — Full-platform CI and release validation

- Added a full-platform workflow for every push to `main`, every PR targeting `main`, and manual dispatch, independent of per-service path filters.
- Added release targets covering all backend services, shared package, script tests, Ruff, Python compilation, dashboard lint/build, Terraform templates, Compose validation, and all application image builds.
- Added Compose stack startup and read-only readiness probes for all nine APIs, Keycloak and the dashboard. Added a final aggregate release gate; the workflow builds images but does not publish them. Existing focused service workflows retain their publishing behavior.
- No application runtime behavior, database schema, payment behavior, or customer infrastructure behavior is changed.

## v0.23.3 — Consolidated CI/CD reliability hotfix

- Corrected Python import paths for architecture-advisor, catalog, entitlements, GitHub integration and pipeline CI tests.
- Added the shared platform package to entitlements CI dependencies and workflow path filters; removed the reported unused local.
- Formatted the two Azure Terraform templates reported by `terraform fmt -check` and made the security-default test whitespace-independent.
- Added `/console/build` and fixed `.gitignore` so Git tracks the route page instead of silently excluding it.
- Preserved lint, Terraform, dashboard and container/publish gates. See `BUILD_STATUS-v0.23.3.md` for the validation boundary.

## v0.15.0 — Azure Provisioning & Deployment

- Added Azure as a managed provisioning target while preserving AWS behavior.
- Added Azure Lighthouse delegated resource-group onboarding and separate state-identity support.
- Added Azure Blob Terraform state backend with Entra ID authentication and state lock support.
- Added secure StorageV2 and Premium Azure Container Registry templates.
- Added exact-plan approval and create-only Azure apply/verification.
- Added Azure target configuration to the Provisioning console.
- Added customer-side Lighthouse Bicep templates, Azure setup guide and environment validation.
- Added local Fernet key rotation helpers and Azure CLI WSL worker helper.
- Azure source export/GitHub PR, arbitrary HCL, resource updates/deletes, private endpoint provisioning and GCP managed provisioning remain out of scope.

## v0.14.0 and earlier

See the previous release notes and per-version installation instructions in the repository.

## v0.16.0 — GCP provisioning foundation (14 Dec 2026)

- Added GCP provisioning targets to the existing managed provisioning service.
- Added ADC (development only) and external-account Workload Identity Federation credential modes.
- Added separate target and GCS state service-account impersonation, state project/bucket ownership verification, and GCS state security preflight.
- Added two fixed create-only Terraform templates: secured GCS bucket and IAM-restricted Artifact Registry with immutable tags.
- Added post-apply verification, tenant-scoped GCS backend prefix, native GCS locking and correct `default.tfstate` metadata.
- Added migration 0005, GCP Console target fields, IAM custom-role definitions, local ADC helper, WIF validation helper and onboarding documentation.
- Preserved AWS/Azure templates, targets and existing plan/approval flows.

## v0.17.0 — Multi-cloud Governance & Drift Detection

- Added workspace-scoped versioned governance policies and owner/admin policy controls.
- Added read-only AWS/Azure/GCP Terraform refresh-only drift assessment jobs.
- Added metadata-only drift records and policy findings; Terraform before/after attribute values are not persisted.
- Added severity classification for external deletion, replacement, sensitive-resource and ordinary configuration drift.
- Added finding acknowledgement, later clean-scan resolution and auditable manual remediation proposals.
- Added an acknowledgement gate before owners/admins can accept a remediation proposal.
- Added Governance & drift dashboard and navigation entry.
- Added additive migration `0006_governance_drift.sql` and `make migrate-provisioning-v017`.
- No automated remediation, Terraform apply, resource update, replacement or deletion is performed by governance scans or proposals.

## v0.18.0 — Continuous Compliance Monitoring & Security Posture

- Added one continuous-compliance monitor per organization-managed stack, configurable from 15 minutes to 7 days.
- Added durable worker scheduling of compliance jobs with deterministic per-interval idempotency keys and bounded catch-up behavior.
- Added metadata and Terraform refresh-only controls for target verification, provider/template allowlisting, deployment lifecycle, secret-shaped input keys, and drift posture.
- Added posture score, risk summary, assessment history, rule catalogue, finding acknowledgement, and resolution after a later clean assessment.
- Added tenant-scoped compliance API routes and a Compliance Posture dashboard.
- Added additive PostgreSQL migration `0007_compliance_monitoring.sql`.
- Compliance assessments never run Terraform apply or perform cloud-resource mutations. This is a BYOC managed-stack control set, not a full CSPM product or regulatory certification.

## v0.23.1 — CI/CD reliability hotfix

- Corrected 80 Ruff findings reported across architecture-advisor, catalog, deployment, entitlements, GitHub integration, infrastructure, pipeline and provisioning services without disabling lint rules.
- Fixed organization-service test collection by setting the service and shared-package import paths in its GitHub Actions test step.
- Added the missing `/console/build` App Router landing page using the existing `ConsoleSectionPage` component.
- Preserved downstream container/publish job dependencies; skipped jobs are expected to run only after their test jobs pass.
- No database migration, billing behavior change, customer-data change or cloud-resource mutation is introduced.
- Validation evidence and remaining CI gates are recorded in `BUILD_STATUS-v0.23.1.md`. Ruff itself and full dashboard lint/build still require a network-enabled CI/WSL rerun.

## v0.25.0 — Customer acceptance and runtime integration gate

- Extended the existing read-only customer acceptance runner with exact-origin CORS preflight checks for all nine browser-facing APIs.
- Added validation of allowed GET methods and Authorization headers used by authenticated dashboard requests.
- Changed local acceptance defaults to the canonical `http://localhost:3000` origin, matching `.env.example` and the local OIDC/browser configuration.
- Added an authenticated workspace restoration contract: OIDC subject, organization membership, preferred workspace, membership subject/role and project response must agree.
- Extended the Compose runtime smoke script so a healthy HTTP server is not enough: CORS, route contracts, catalogue maturity, four-plan pricing and public dashboard checks must also pass.
- Added regressions for origin mismatch, preflight failures, workspace preference/membership mismatch, token redaction and functional smoke-gate failure propagation.
- No database migration, customer data mutation, cloud provisioning or payment behavior change.

## v0.26.0 — Background worker sandbox hardening

- Hardened the infrastructure, pipeline, provisioning and preview-sweeper workers with an explicit non-root identity, read-only root filesystem, dropped Linux capabilities and `no-new-privileges`.
- Added finite PID, memory and CPU limits plus bounded ephemeral `/tmp` tmpfs scratch space.
- Kept provider identity, customer credential and BuildKit certificate mounts read-only; added a validator that rejects Docker socket and host-network access.
- Added Compose configuration and live Docker-inspect checks to the full-stack smoke, with regression tests and local tuning variables.
- No database migration, customer-data change, payment change, cloud IAM change or customer-resource mutation.
- This is defense-in-depth; per-job VM/microVM or equivalent isolation and production egress controls remain required.
