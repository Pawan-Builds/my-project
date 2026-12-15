# BYOC Platform build status — v0.18.0

## Release

v0.15.0 adds an Azure managed-provisioning path to the existing `Startup.v2/startupV2` platform. AWS remains enabled as before. Azure is disabled by default and must be explicitly enabled after customer-side identity and state setup.

## Implemented

- Azure target schema, registration validation and additive migration `0004_azure_targets.sql`.
- Azure Lighthouse managing identity with delegated resource-group scope.
- Separate customer-owned Azure Blob state identity, direct container RBAC validation, Entra/OIDC backend auth and Azure Blob locking.
- Local WSL Azure CLI mode and hosted workload identity mode.
- Pinned AzureRM 5.16.0 templates for private StorageV2 and private Premium ACR create-only resources.
- Exact saved-plan SHA-256 verification, owner/admin approval, create/no-op-only plan policy and ARM post-apply security verification.
- Provisioning API/UI Azure target fields and provider-filtered template list.
- Customer-side Lighthouse Bicep templates and operator documentation.
- Environment audit script and local Fernet key rotation helpers.

## Automated validation performed

- Provisioning service tests: 31 passed.
- Azure-specific tests: included in the 31-test provisioning suite.
- Python syntax compilation: passed.
- Bash syntax checks: passed.
- Environment template formatting/duplicate checks: passed after replacing the intentional secret placeholders with locally generated values; the supplied template still intentionally contains placeholders and is expected to fail secret-strength checks until populated.

## Not validated in this environment

- Docker Compose build or service startup (Docker CLI is unavailable here).
- Full Next.js lint/build (dashboard node dependencies are not installed here).
- Terraform format/init/validate/apply (Terraform CLI is unavailable here).
- Bicep compilation/deployment and live Azure operations (Azure CLI/Bicep and an Azure test tenant are unavailable here).
- Whole-project test suite in one command: the combined runner timed out in the organization-service sequence; that service passed when run separately, and the modified provisioning suite passed independently.

This is an integrated implementation milestone with a tested provisioning unit suite. It is not a production certification or a claim of successful live Azure provisioning.

## v0.16.0 — GCP provisioning foundation

- GCP is now an optional third provider in the governed provisioning service; it remains disabled by default.
- Added WIF/ADC source credentials, separate target/state service-account impersonation, GCS backend project/bucket checks and two GCP create-only templates.
- Provisioning service suite: 56 passed, including 25 GCP-specific tests.
- Other backend suites passed individually: shared auth 6, catalog 3, entitlements 3, organizations 5, architecture advisor/FinOps 32, GitHub 23, pipeline 22, deployment 22, infrastructure 42. Combined individual suite total: 214 passed.
- Python compilation, GCP IAM YAML parsing, Docker Compose YAML parsing, migration shell syntax and changed dashboard TSX transpilation passed.
- Docker and Terraform binaries were unavailable in the reconstruction environment; no live GCP WIF, provider init/plan/apply or actual cloud-resource tests were performed here. The all-in-one `make test` invocation hit the command time limit at the deployment suite; that deployment suite was then run separately and passed.
- This is an implementation milestone, not production certification. See `PRODUCTION_READINESS-v0.16.0.md` and `docs/provisioning/gcp-target-setup-v0.16.md`.

## v0.17.0 — Multi-cloud Governance & Drift Detection

- Added workspace-scoped versioned policy, Terraform refresh-only scans, metadata-only findings, acknowledgements, clean-scan resolution and manual remediation proposals across the existing AWS/Azure/GCP provisioning targets.
- No automatic resource mutation is performed. A remediation proposal is an audit/workflow record only; the current create-only apply policy remains unchanged.
- Provisioning service suite: 62 passed, including 6 governance tests and all existing AWS/Azure/GCP regression tests.
- Backend service suites run individually: 220 passed in total.
- Python compilation, TSX syntax transpilation, Compose/workflow YAML parsing, migration structure and migration shell syntax checks passed.
- Docker build/startup, full Next.js lint/build, Terraform CLI scans and live provider/state backend tests were not run in the authoring environment. See `PRODUCTION_READINESS-v0.17.0.md`.

## v0.18.0 — Continuous Compliance Monitoring & Security Posture

- Added organization/stack-scoped compliance monitors with intervals from 15 minutes to 7 days and owner/admin controls.
- Added durable, idempotent worker scheduling with a 20-monitor per-tick bound and no catch-up burst after downtime.
- Added on-demand and scheduled compliance assessments using the existing read-only Terraform refresh-only drift executor for eligible verified/deployed stacks.
- Added six deterministic BYOC control-plane rules, score/risk aggregation, assessment history, findings, acknowledgement and subsequent-pass resolution.
- Added tenant-scoped compliance APIs and `/console/compliance` dashboard; additive migration `0007_compliance_monitoring.sql`.
- Provisioning service suite: 70 passed, including 5 pure compliance tests and 3 monitor/scheduler/API integration tests.
- Python compilation, SQLite ORM table creation and migration shell syntax passed; dashboard TSX syntax transpilation passed.
- PostgreSQL migration execution, Docker build/startup, full Next.js lint/build, multi-worker locking, live AWS/Azure/GCP scans, cloud permissions, load/security/recovery testing were not run here. This is an implementation milestone, not production certification.
