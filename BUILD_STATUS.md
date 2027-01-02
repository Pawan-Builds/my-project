# BYOC Platform build status — v0.23.1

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


# BYOC v0.23.1 build status

## Source baseline

- Base release: v0.23.0.
- Source commit supplied for this hotfix: `d7a46937d02af994940201bc903231d334c5b6d3` on `main`.
- The patch is additive and does not contain `.env`, credentials, customer data, database files, Terraform state, Docker volumes or secrets.
- No database migration is required.

## CI failures addressed

The supplied GitHub Actions logs reported:
- 80 Ruff diagnostics across eight services.
- Organization-service test collection failed because `app` was not on `PYTHONPATH`.
- Dashboard route validation failed because `/console/build` had no App Router page.
- Nine downstream container/publish jobs were skipped because their prerequisite test jobs failed.

The source changes address the reported lint locations, add the organization-service import path, and add the missing dashboard route. The lint rules and downstream job dependencies were not weakened.

## Validation performed in this environment

| Suite | Passed |
|---|---:|
| Architecture advisor | 32 |
| Catalog | 7 |
| Deployment | 23 |
| Entitlements | 44 |
| GitHub integration | 20 |
| Infrastructure | 43 |
| Pipeline | 24 |
| Provisioning | 80 |
| Organization + platform-common | 18 |
| **Total** | **291** |

Additional checks:
- Python `compileall` over the repository: passed.
- Dashboard route validation: passed; 22 internal destinations checked and 42 source files scanned.
- The pipeline suite was rerun independently after correcting an intermediate edit and passed 24/24.
- Organization service and shared platform package tests passed 18/18 with the corrected `PYTHONPATH`.

## Checks not completed — required before merge/release

- Ruff was not installed in the authoring environment and package downloads were unavailable. Although the 80 reported diagnostics were addressed in source, a fresh `ruff check` against the complete CI scopes has not been run here. GitHub Actions must confirm this.
- Full dashboard `npm run lint` and `npm run build` were not run. Run them in the normal network-enabled environment.
- Docker Compose validation and all Docker image builds/pushes were not run here.
- Terraform formatting/initialization/validation in provisioning CI was not run here.
- GitHub Actions has not yet been rerun on the resulting patch. The nine downstream container/publish jobs will only run if their prerequisite jobs pass and the workflow event/conditions permit them.

These are source-level corrections with passing targeted Python and route checks, not a claim that the GitHub Actions run is green or that the release is production-certified.

# BYOC v0.23.3 build status

The v0.23.3 CI reliability patch is based on v0.23.2. It corrects the affected service test import paths, installs the entitlements service's shared platform dependency, removes the reported F841 variable, formats the two Azure Terraform templates, updates whitespace-sensitive security assertions, and ensures the `/console/build` page is not excluded by `.gitignore`.

Affected Python suites run individually: architecture advisor/platform-common 38 passed; catalog 7; entitlements 44; GitHub integration 20; pipeline 24; provisioning 80 (213 passed total). Dashboard route validation checked 22 internal destinations across 42 source files, and product-surface validation passed.

Ruff, Terraform 1.10.5 formatting, full dashboard TypeScript/Next.js build and hosted container publishing still require confirmation in the network-enabled GitHub Actions environment. This is not production certification. See `BUILD_STATUS-v0.23.3.md`.


# BYOC v0.24.0 build status

The v0.24.0 patch adds an unfiltered full-platform CI workflow and reusable Make targets for the complete backend/shared/scripts test suite, dashboard lint/build, Terraform validation, Compose validation and all Compose application image builds. The Compose job also starts the isolated stack and probes all nine APIs, Keycloak realm discovery and the dashboard. The aggregate release-gate job fails unless every validation job succeeds. Existing focused service workflows and publishing behavior are retained.

The workflow and Makefile changes were statically checked in the patch-authoring environment. Full pytest/Ruff execution, npm production build, Terraform validation and Docker Compose builds remain to be executed by local validation and the newly added hosted workflow. This is a CI coverage milestone, not production certification.


# BYOC v0.25.0 build status

v0.25.0 extends the existing read-only acceptance runner and the full Compose runtime smoke. It checks exact-origin CORS preflight for all nine browser-facing APIs, expected GET/Authorization allowance, existing route/catalogue/pricing contracts, and authenticated workspace restoration consistency (OIDC subject ↔ membership ↔ preferred workspace ↔ projects). The Compose smoke job now fails when the functional acceptance preflight fails, even if all containers are healthy.

Local patch-authoring validation: all `scripts/tests` passed (38/38); Python compilation and `bash -n scripts/ci/smoke-compose-stack.sh` passed. Ruff was not installed in this patch-authoring environment, so run the repository's normal `ruff check services packages scripts` and `make test-release-v024` after applying. The live browser/API preflight and authenticated customer checks must be run against the user's local/staging stack; they were not executed in this patch-authoring environment. This patch does not certify external cloud provisioning, real BuildKit execution, payment collection, security review or recovery.


# BYOC v0.26.0 build status

v0.26.0 hardens the four background workers and adds both resolved-Compose and live Docker-inspect policy validators. The runtime smoke now fails if a running worker is root, has a writable root filesystem, retains capabilities, lacks no-new-privileges or resource limits, exposes writable `/run` credential mounts, uses host networking or mounts the Docker socket. Full runtime Docker validation must be rerun on the release host and in hosted CI; the patch authoring environment does not provide a Docker daemon or Ruff installation.

# BYOC v0.27.0 build status

See `BUILD_STATUS-v0.27.0.md`. The patch authoring environment passed the full provisioning-service suite (83), the full scripts suite (70), Python compilation, CloudFormation JSON parsing and `make -n test-release-v027`. Live AWS STS/CloudFormation/S3/Terraform acceptance, Ruff, Terraform CLI, Docker build/runtime and dashboard build are not claimed as executed here.

# BYOC v0.28.0 build status

The durable execution milestone adds the migration 0009 active-stack partial unique index, worker lease heartbeat and fencing generation, on-demand/scheduled governance serialization, and PostgreSQL 16 CI integration. In the patch-authoring environment, the complete provisioning-service suite passed 91 tests and the complete scripts suite passed 73 tests; Python compilation and the static migration validator passed. Ruff and real PostgreSQL execution could not run in this authoring environment. The new hosted `provisioning-postgres-migration` job applies every migration to PostgreSQL 16 and runs the database integration test. See `BUILD_STATUS-v0.28.0.md`; require the hosted release workflow before promotion.

# BYOC v0.29.0 build status

v0.29.0 adds Linux Terraform child-process controls, bounded diagnostic output, process-group termination, private ephemeral workspaces and explicit cleanup errors. The full provisioning-service suite passed 99 tests with one existing PostgreSQL-only integration test skipped in this authoring environment; focused v0.29 sandbox/governance tests passed 13/13. Ruff, Docker runtime, PostgreSQL 16 and hosted CI were not run here. Per-job VM/microVM isolation and egress allowlisting remain launch blockers for untrusted/customer-supplied code. See `BUILD_STATUS-v0.29.0.md`.

## v0.30.0 — Isolated Terraform execution (staging-only)

- Added one Kubernetes Job per Terraform command, tokenless execution identity, gVisor/Kata RuntimeClass requirement, private workspace subPath, worker-side locking, bounded resources and diagnostic output.
- Added strict AWS STS/Azure OIDC/GCP WIF credential handoff and reduced Secret RBAC.
- Focused Kubernetes execution/credential tests: 19 passed; provisioning app/test compileall passed.
- Full provisioning suite did not return a final summary in the patch-authoring environment; Docker and Ruff were unavailable. No live Kubernetes, runtime, storage or cloud provisioning test was performed.
- Production startup deliberately rejects v0.30 until v0.31 reviewed egress is added. See `BUILD_STATUS-v0.30.0.md`.

## v0.31.0 — Controlled execution egress

- Added strict Cilium FQDN/DNS policy preflight, cluster-wide Cilium overlap rejection, tokenless workspace janitor and static manifest validator.
- Focused v0.30/v0.31 security tests: 32 passed; static Kubernetes manifest validation passed; YAML and Python syntax checks passed.
- Full provisioning suite did not finish in the authoring environment; Ruff and Docker CLI were unavailable. No live Cilium/gVisor/Kata, RWX locking, KMS/audit or cloud apply tests were possible.
- Production configuration now fail-closes unless Kubernetes isolation, reviewed Cilium egress and operator attestations are set. Actual cluster controls must still be independently verified. See `BUILD_STATUS-v0.31.0.md` and `PRODUCTION_READINESS-v0.31.0.md`.

## v0.32.0 + v0.33.0 — Durable recovery and operational evidence

The implementation adds read-only Docker Compose/Kubernetes/Helm reconciliation, immutable tenant-scoped evidence, an expiry recovery sweeper, gated retries, authenticated internal metrics, PostgreSQL backup/restore verification tooling and a context/CRD/Cilium readiness-gated egress helper.

Validation confirmed in this authoring environment: 8 runtime-adapter tests, 3 recovery-sweeper tests and 7 backup/restore tests passed in isolated runs; two deployment API recovery cases also returned 2 passed, but that pytest process did not terminate cleanly. Python compileall, shell syntax validation and the static v0.31 Kubernetes manifest validator passed. Ruff is unavailable here; the full deployment-service test suite, full scripts suite and aggregate release target are not claimed as passed.

Not run: live PostgreSQL backup/restore, Docker/Compose validation or image build, Terraform validation, dashboard build, live Kubernetes/Cilium apply or FQDN allow/deny acceptance, offsite backup replication, and the PostgreSQL-backed provisioning integration test. Configure a disposable database and require `make test-release-v033` in the release environment before promotion. This patch is not production certification.


# BYOC v0.34.0 + v0.35.0 build status

## Source baseline

- Based on the v0.33.0 source baseline. The user supplied a v0.33 `make test-release-v033` log with all listed suites complete and passing.
- The implementation ZIP contains changed/new project files at their repository-relative paths, plus the corresponding unified patch and runbook.
- No production credentials, `.env`, Terraform state, cloud resource IDs from live accounts, database dumps or private age identities are included.

## Implemented in code

- Eight-database PostgreSQL schema/TLS readiness gate using the real service SQLAlchemy models.
- Live Kubernetes execution-isolation and Cilium FQDN allow/deny acceptance script.
- Exact identity and opt-in create/destroy provider canaries for AWS, Azure and GCP.
- Opt-in Docker Compose/Kubernetes partial-failure recovery/rollback canaries with digest-pinned images.
- Eight-database age-encrypted offsite backup set, S3 SSE-KMS, key-rotation check, S3 versioning, Object Lock COMPLIANCE retention, pinned index and eight-database restore drill.
- Dedicated AWS backup bucket/KMS Terraform module; new Make targets; full-platform CI Terraform validation for the added Terraform modules.

## Validation performed in this authoring environment

- `python -m pytest -q scripts/tests`: **107 passed**.
- Focused v0.34/v0.35 and existing backup test group: **31 passed**.
- Python compilation for all new/changed acceptance and backup scripts: passed.
- `bash -n scripts/apply_execution_egress_v033.sh`: passed.
- `make -n test-release-v035`: Makefile parsed and expanded successfully.
- User-supplied `make test-release-v033` log: all backend suites, 83 script tests, dashboard lint/build, Terraform formatting/configuration, 14 Docker image builds, and v0.31-v0.33 focused checks passed.

## Not validated here — must pass before production promotion

- Ruff was not installed in this authoring container for the new files.
- Terraform CLI was not installed here, so `terraform fmt/init/validate` for new modules must run in CI or the user's environment.
- No live production PostgreSQL connections were supplied; run `make test-release-databases-v034` with all eight service database URLs.
- No Kubernetes context/Cilium installation was available; run static and allow/deny cluster probes on the actual staging cluster.
- No AWS/Azure/GCP account credentials were supplied; run provider canaries against approved disposable targets.
- No Docker target was supplied; run runtime partial-failure canaries on approved staging Docker/Kubernetes targets.
- No production DBs, S3 backup bucket, KMS key, age recipient/identity or isolated restore-test DBs were supplied; no real backup or restore drill was performed.
- Cloud storage canaries verify provider identity and basic resource CRUD. They do not replace end-to-end tests of every BYOC provisioning template through the provisioning service.
- Restore evidence verifies archive integrity, successful transactional restore, `SELECT 1` and user-table count. It does not yet compare every application's row-level/business invariants.

**Release status: implementation and local unit validation complete; production acceptance remains gated on the live checks above.** Do not describe the platform as production-certified until those records have been collected.

## BYOC v0.36.0 — Operations, telemetry and incident response

Implemented authenticated low-cardinality Prometheus metrics, structured request-ID logs, readiness checks for the API services, Prometheus/Blackbox/Alertmanager/Grafana configuration, SLO alert rules, an optional local/staging Compose monitoring profile, secret preparation, and incident runbooks. The new scrape endpoint is `/internal/prometheus-metrics`; the existing deployment-service `/internal/metrics` route remains unchanged. See `BUILD_STATUS-v0.36.0.md` and `docs/operations/production-observability-v036.md`.

## BYOC v0.37.0 — Supply-chain and production security controls

Implemented full-history secret scanning, Trivy filesystem and image scanning, Python and dashboard dependency audits, CycloneDX SBOM generation for immutable local image IDs, full commit-SHA pins across all 12 GitHub workflow files, complete Dependabot coverage for service dependencies and Terraform roots, and a signed independent penetration-test evidence verifier. See `BUILD_STATUS-v0.37.0.md` and `PRODUCTION_READINESS-v0.37.0.md`.

Authoring validation against the v0.35 baseline: 16 platform-common tests, 146 script tests, and 376 service tests passed; one PostgreSQL-only integration test was skipped because the dedicated test database was not configured. Ruff, Python compileall, observability configuration validation, security workflow validation, shell syntax, YAML parsing and `git diff --check` passed. Docker Compose CLI/image builds, Terraform CLI validation, hosted GitHub security scans, dashboard build, live Prometheus/Alertmanager delivery, production cluster scrapes and independent penetration testing were not run in this authoring environment. This is an implementation patch, not production certification.

## v0.39.0 — Interactive console and diagnostics

The console preview now leaves page content interactive and relies on existing server-side entitlement enforcement for paid operations. A new diagnostics page verifies local control behavior and checks all nine `/ready` service endpoints. Source-contract, route and product-surface checks passed. Full dashboard dependency installation/build and live-browser/service acceptance remain to be performed in the user's environment; see `BUILD_STATUS-v0.39.0.md`.

## v0.40.0 — FinOps budget signal lifecycle

Budget alerts now carry current spend evidence, resolve after a correction or policy change removes the triggering condition, and reopen with the same stable ID if triggered again. Acknowledgements remain intact while a condition remains active. The API exposes a `resolved` status and the console labels it explicitly. FinOps reporting dates are injectable for deterministic tests; month-to-date queries continue to exclude prior-month spend. Targeted FinOps regression tests pass. See `BUILD_STATUS-v0.40.0.md` and `PRODUCTION_READINESS-v0.40.0.md`.


## v0.41.0 — Audited FinOps CSV exports

Added an authenticated, tenant-scoped CSV export endpoint for daily cloud spend. Exports enforce the same 400-day query window as the JSON spend API, optionally filter by provider, and hard-fail with HTTP 413 when configured observation or line-item caps are exceeded. Textual cells are neutralized against spreadsheet formula injection while numeric negative credits remain numeric. Each completed export is recorded in the FinOps audit log. The dashboard now downloads the active reporting period through the authenticated API. See `BUILD_STATUS-v0.41.0.md` and `PRODUCTION_READINESS-v0.41.0.md`.

## v0.42.0 — FinOps cost allocation and showback

Implemented tenant-scoped, audited read-only showback reporting by service, account, region or exact provider tag. Full Architecture Advisor tests and dashboard source-contract checks passed in the build environment. Ruff, TypeScript production build, Terraform, Docker and live acceptance remain to be validated on the release workstation; see `BUILD_STATUS-v0.42.0.md`.

## v0.43.0 — 2027-01-01

- Implemented updated INR pricing, immutable checkout quote evidence and safe idempotent order replay.
- Added a mandatory local Compose disposable-PostgreSQL test runner for the existing provisioning integration gate.
- Entitlements: 45 passed; scripts: 168 passed; focused acceptance/PostgreSQL-runner tests: 25 passed; Python compileall and dashboard static validators passed in the isolated build environment.
- Full target-environment release certification is pending Ruff, dashboard `npm run lint && npm run build`, Docker/Compose and the actual PostgreSQL integration test. See `BUILD_STATUS-v0.43.0.md`.

## v0.44.0 + v0.45.0 — 2027 customer launch increment

- v0.44 full Architecture Advisor suite: 47 passed; full provisioning-service suite: 134 passed, 1 pre-existing skipped; migration validator and PostgreSQL runner regression tests passed.
- v0.45 route check: 24 internal destinations and 44 source files; product, interactivity and customer-onboarding validators passed.
- Additional v0.45 route/auth/read-only Python tests: 3 passed; migration and PostgreSQL runner test group: 10 passed.
- Python compileall passed.
- Full `make test-release-v045`, including the real PostgreSQL 16 migration-0010 gate, Ruff, dashboard TypeScript/build, Terraform and Docker image builds, must still be run in the user's WSL environment before promotion.
