# BYOC v0.24.0 build status

## Scope

This release adds a repository-wide validation gate. It is deliberately independent of the focused service workflows' path filters and runs on every push to `main`, every pull request targeting `main`, and manual dispatch.

## Implemented changes

- `Makefile`: reusable backend quality/test targets, Terraform template validation, Compose validation/build targets, and a complete `test-release-v024` target.
- `.github/workflows/full-platform-release-validation.yml`: parallel backend, dashboard, Terraform, and all-Compose-image validation jobs; the Compose job also starts the isolated stack and probes every API, Keycloak realm discovery, and the dashboard before teardown; a final aggregate release gate combines all results.
- `scripts/ci/smoke-compose-stack.sh`: read-only HTTP readiness probes for all nine backend APIs, Keycloak, and the dashboard.
- `scripts/tests/test_compose_stack_smoke.py`: verifies full probe coverage and failure behavior.
- Existing path-filtered service workflows and GHCR publishing jobs are unchanged.

## Validation boundary in this delivery

The patch was checked for:

- Makefile target dependency and command structure (`make -n`).
- Git patch formatting and applicability to the reconstructed v0.23.4 source baseline.
- Workflow YAML parsing and expected trigger/job structure.
- The presence of all nine backend services, shared-package tests, scripts tests, dashboard checks, Terraform templates, and Compose build definitions in the new release gate.

Targeted validation in the patch-authoring environment:

| Suite | Passed |
|---|---:|
| Shared platform package | 6 |
| Catalog | 7 |
| Entitlements | 44 |
| Organization | 12 |
| Architecture Advisor | 32 |
| GitHub Integration | 43 |
| Pipeline | 24 |
| Deployment | 23 |
| Infrastructure | 43 |
| Provisioning | 80 |
| Scripts (including the new smoke-script tests) | 27 |
| **Total individual tests passed** | **341** |

The suites were run as separate invocations. A combined `make test` invocation timed out in this authoring environment after reaching the Infrastructure suite, but the Infrastructure suite then passed independently (43/43), and the remaining Provisioning and scripts suites passed independently. The workflow therefore uses a matrix of isolated service test jobs rather than one long sequential pytest process.

Also passed: Python `compileall`, Make dry-run, workflow YAML parse and structural assertions, shell syntax, the two new Compose smoke-script tests (2/2), and the GitHub Actions pytest-summary parser sample. Ruff itself, npm production build, Terraform CLI validation, Docker Compose image builds, full stack startup and endpoint probes were not executable in the patch-authoring environment. The new GitHub Actions workflow must execute those checks on your repository. A green result from that workflow is the required next acceptance criterion.

## Known exclusions

This CI gate does not perform live AWS/Azure/GCP apply operations, Razorpay charges, real bank-transfer reconciliation, customer production onboarding, disaster-recovery drills, or penetration testing. Those remain separate staging/production acceptance gates.
