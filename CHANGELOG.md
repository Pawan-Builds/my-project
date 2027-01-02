# Changelog

## v0.41.0 — Audited FinOps CSV exports

- Added tenant-scoped `GET /v1/finops/spend/export.csv` with a bounded date range and optional AWS/Azure/GCP provider filter.
- CSV exports include reconciled daily totals and their service line items, are UTF-8 with BOM for common spreadsheet compatibility, and use safe CSV quoting.
- User-controlled textual cells are neutralized against spreadsheet formula injection without changing signed numeric spend values.
- Exports are not cached and are recorded as `spend.exported` FinOps audit events.
- Export size is explicitly bounded by observation and line-item limits; oversized requests return HTTP 413 rather than silently truncating finance data.
- Added a workspace-authenticated dashboard action to download the current reporting period. No new database migration or cloud credential is required.


## v0.40.0 — FinOps budget signal lifecycle

- Corrected calendar-boundary test assumptions while preserving month-to-date production calculations.
- Budget threshold/forecast evidence now refreshes after imports and corrections; alerts resolve when their conditions clear, reopen on retrigger, and preserve acknowledgement while still active.
- Paused budgets and removed thresholds resolve obsolete budget signals. Resolved alerts are filterable and cannot be acknowledged.
- Concurrent duplicate signal insertion is isolated with a savepoint so it does not roll back the surrounding spend import.
- No schema migration is required. See `BUILD_STATUS-v0.40.0.md` and `docs/operations/finops-signal-lifecycle-v040.md`.

## v0.35.0 — Offsite database backup and restore assurance

- Added encrypted, versioned backup sets for all eight platform PostgreSQL databases.
- Added age payload encryption, customer-managed KMS verification/rotation checks, S3 versioning, public-access blocking, SSE-KMS and Object Lock COMPLIANCE retention.
- Added a pinned aggregate backup index published last, with exact S3 version IDs, sizes and SHA-256 checksums.
- Added a restore drill for all eight databases into distinct empty restore-test databases, with one-transaction `pg_restore`, table-count checks and evidence.
- Added a dedicated AWS backup-bucket Terraform module with KMS rotation, retention, TLS/KMS bucket policy and scoped backup-role permissions.
- Backup publication now requires operator attestation that writes are quiesced. The code does not toggle maintenance mode or drain workers automatically.
- Live backup/restore drills and Terraform CLI validation are operator acceptance steps, not results inferred from unit tests.

## v0.34.0 — Critical live acceptance gates

- Added read-only production PostgreSQL schema/TLS checks for the eight persistent services using each service's actual SQLAlchemy metadata.
- Added a disposable PostgreSQL 14+ integration gate that creates eight temporary databases, applies every ordered service SQL migration, checks the final model contract and drops only the databases created by the gate; added it to full-platform CI.
- Added cluster-specific Kubernetes execution checks for Cilium CRD/API, Cilium L7 readiness, policy overlap, RuntimeClass, Pod Security, PVC and tokenless service account.
- Added an opt-in Cilium allow/deny FQDN probe using an immutable digest-pinned image.
- Added exact-account identity checks and explicit create/destroy canaries for AWS, Azure and GCP Terraform providers.
- Added digest-pinned Docker Compose and Kubernetes partial-failure/recovery canaries with exact target confirmation and cleanup.
- Added Make targets and CI Terraform validation for all new acceptance modules.
- Live cluster, provider and production database checks require operator credentials and were not run in the authoring environment.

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

## v0.27.0 — AWS staging account and Terraform state-backend assurance

- Bind STS assumed-role verification to the configured AWS target account and role name.
- Verify S3 state bucket ownership with `ExpectedBucketOwner`; require same-region bucket, versioning, all Block Public Access settings, BucketOwnerEnforced, default encryption, non-public policy and explicit TLS-only deny.
- Extend the dedicated AWS bootstrap role with narrowly scoped state-bucket metadata read permissions.
- Add a read-only AWS SSO/default-credential preflight and sanitized evidence report.
- Add regression coverage for account/role mismatch and unsafe S3 state-bucket controls.
- No database migration, new runtime environment variable or AWS resource mutation is introduced by the preflight/verification code.
- AWS remains limited to the existing fixed create-only S3/ECR templates; see `PRODUCTION_READINESS-v0.27.0.md` for the uncompleted live AWS and production gates.

## v0.28.0 — Durable provisioning execution

- Added PostgreSQL-backed per-stack active-operation serialization with a partial unique index.
- Added monotonically increasing worker lease generations, heartbeat timestamps and token/generation-fenced lease renewal and terminal writes.
- Preserve reconciliation-required handling for jobs whose Terraform apply may have started; do not automatically requeue an uncertain apply.
- Serialize on-demand drift and scheduled compliance jobs with other stack work; return HTTP 409 for competing active operations.
- Added fail-closed migration 0009 and a PostgreSQL 16 CI integration job for the real database constraint and lease renewal.
- Does not change Terraform plan/apply approval semantics, billing, pricing or customer cloud templates.

## v0.29.0 — Terraform child-process containment

- Added a Linux pre-exec wrapper for Terraform/provider descendants with `no_new_privs`, CPU-time, file-size, open-file, process-count and core-dump limits.
- Bound command output capture and terminate the process group on timeout or output overflow; use the same runner for refresh-only drift scans.
- Added worker-owned, symlink-free, owner-only workspaces and visible cleanup failures.
- Removed inherited host PATH from Terraform child environments and made process limits configurable with bounded values.
- No migration or customer cloud-resource change. Dedicated per-job VM/microVM isolation and restricted egress are still required before executing arbitrary tenant code.

## v0.30.0 — Per-command isolated Terraform execution

- Added a disposable Kubernetes Job per Terraform command with a required non-default gVisor/Kata RuntimeClass, tokenless execution ServiceAccount, private PVC subPath mount, bounded resources/output/time and read-only credentials.
- Added strict one-shot credential handoff for temporary AWS STS, Azure OIDC and Google external-account WIF credentials; worker RBAC can create/delete but not read/list/watch Secrets.
- Reloaded projected worker Kubernetes tokens on each API request to support kubelet token rotation.
- Added staging namespace, RBAC, quota, RuntimeClass and PVC operator examples. No database migration.
- Production worker startup remains fail-closed until v0.31 reviewed egress controls are installed.

## v0.31.0 — Controlled execution egress and workspace hygiene

- Added reviewed Cilium DNS/FQDN egress validation and rejects unsupported/additive namespace or cluster-wide Cilium policies.
- Added a tokenless, network-denied workspace janitor with cross-pod lock awareness and no Kubernetes Secret permissions.
- Added manifest validation and production configuration gates for Kubernetes execution, egress allow-list, KMS-backed Secret encryption, workspace encryption and Secret audit redaction.
- No database migration. Production still requires real cluster and customer-cloud acceptance evidence.

## v0.32.0 — Durable application deployment reconciliation

- Added an explicit, read-only reconciliation phase for deployments whose apply lease expires or whose agent reports an apply failure; an uncertain apply is never automatically replayed.
- Added tenant-scoped reconciliation evidence with immutable attempt records, observed/desired image digests, summary data and a SHA-256 report hash.
- Added Docker Compose, Kubernetes and Helm runtime inspection. Helm reconciliation validates the rendered chart workloads and live release-labelled application pods; Compose repeats a configured HTTP health check.
- Only an independently observed absence permits retry planning or cancellation. Unknown, degraded and image-mismatched observations stay blocked; owner/admin reinspection is audited and evidence records the reporting agent ID/version.
- Added stale-lease recovery sweeping, internal deployment/agent metrics and an additive reconciliation evidence migration.

## v0.33.0 — Operational evidence and Cilium egress preflight

- Added PostgreSQL custom-format backup tooling with `pg_restore --list` validation, SHA-256 manifest, restrictive file permissions and optional fail-closed `age` encryption.
- Added restore-test tooling that validates the manifest and checksum, refuses populated targets, restores in one transaction without `--clean`, checks restored table count and writes restore evidence.
- Added an internal-key-protected Prometheus metrics endpoint without tenant/user labels.
- Added a cluster-context-bound Cilium policy preflight/apply helper. It fails closed when the Cilium CRD/API, ready Cilium DaemonSet or L7 proxy is not confirmed; it never installs Cilium into an arbitrary existing cluster.
- Added release and rollout documentation. Offsite replication, retention/object lock, secret-managed age identities and provider network allow/deny acceptance remain operator requirements.

## v0.34.0 + v0.35.0

- Added fail-closed production acceptance gates for live service databases, Kubernetes/Cilium execution isolation, provider identity/resource CRUD, and runtime failure/recovery.
- Added disposable PostgreSQL migration integration to release CI.
- Added encrypted/versioned/offsite PostgreSQL backup sets with KMS, Object Lock COMPLIANCE, exact-version index and restore drills.
- Added AWS backup bucket/KMS Terraform module; updated deprecated AzureRM storage setting.

## v0.36.0 — Production operations and observability

- Added shared HTTP metrics and JSON request logs across all nine API services, using bounded route-template labels and request correlation IDs without tenant IDs or raw request paths.
- Added an authenticated `/internal/prometheus-metrics` endpoint using a dedicated `BYOC_METRICS_TOKEN`; preserved the deployment service's existing `/internal/metrics` endpoint.
- Added readiness checks, Prometheus and Blackbox scraping, five availability/SLO alert rules, HTTPS Alertmanager webhook configuration, Grafana provisioning/dashboard, and an opt-in localhost-bound Compose monitoring profile.
- Added a secret generator that validates inputs and rendered YAML and writes owner-only secret files.
- Added severity definitions, incident roles, alert runbooks and operational response procedures.

## v0.37.0 — Supply-chain security and production security gate

- Added full-history Gitleaks scanning, Trivy filesystem vulnerability/misconfiguration/secret scanning, Python `pip-audit`, dashboard `npm audit`, and Compose image vulnerability scans.
- Added CycloneDX SBOM generation for the immutable local image IDs that were scanned; High/Critical findings are not silently suppressed as unfixed.
- Pinned every external GitHub Action in all 12 workflow files to full commit SHAs and expanded Dependabot coverage to all service Dockerfiles, Python dependencies, dashboard npm dependencies and Terraform roots.
- Added a strict Ed25519 signed-evidence verifier for an independent penetration test, original report PDF digest, complete security scope, freshness/expiry, retest attestation and zero open Critical/High findings.
- Added explicit documentation for required GitHub rulesets, private vulnerability reporting, security review and the production promotion gate.

## v0.39.0 — Interactive console and diagnostics

- Removed the whole-page inert preview lock that prevented console inputs, dropdowns and buttons from working on unpaid workspaces.
- Kept API-side entitlement and role checks in force.
- Added a dashboard control self-test and real readiness checks for all nine API services at `/console/diagnostics`.
- Added automated source-contract checks for interactivity and improved missing-workspace feedback.

## v0.42.0 — FinOps cost allocation and showback

Added read-only service/account/region/resource-tag showback from imported daily line items, with provider/currency separation, credit preservation, explicit untagged groups and per-currency reconciliation. Added bounded query execution, membership/entitlement enforcement, tag validation, no-store headers, audit evidence and dashboard controls. No database migration is required; see `BUILD_STATUS-v0.42.0.md` and `PRODUCTION_READINESS-v0.42.0.md`.

## v0.43.0 — 2027-01-01

- Updated INR commercial pricing: Base ₹35,000, Professional ₹95,000, Enterprise ₹1,75,000; Free remains ₹0.
- Preserved 30% monthly uplift, 18% GST and yearly default; versioned the catalogue and persisted checkout quote audit evidence.
- Kept old orders/invoices immutable and made checkout idempotency replay return its original locked amount.
- Added the mandatory safe PostgreSQL release runner with isolated local Compose database provisioning.

## v0.44.0 — FinOps-aware infrastructure change approval

Added immutable, owner/admin-approved cost-impact reviews bound to a saved Terraform plan and target configuration. The FinOps service compares customer-declared monthly deltas with matching active budgets, and the API plus worker recheck before approval/apply. Added additive migration 0010. Estimates are not provider quotes.

## v0.45.0 — Customer launch readiness

Added a live, read-only workspace launch checklist driven by authenticated billing, cloud target, provisioning, GitHub, pipeline, infrastructure, FinOps, compliance and audit API responses. Added a timestamped JSON report, tenant-switch race protection, API-contract validation and a 2027 product/customer/revenue plan.
