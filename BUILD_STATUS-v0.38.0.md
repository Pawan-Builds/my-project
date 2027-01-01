# BYOC v0.38.0 build status

## Scope delivered

- Azure Cost Management daily exporter using Azure CLI identity and the Cost Management Query API (`PreTaxCost`, daily by service and resource location).
- Google Cloud Billing BigQuery exporter using Google Cloud CLI Application Default Credentials and the BigQuery REST API (daily cost plus credits by billed project, region, service and cost type).
- Reuse and harden the AWS Cost Explorer exporter: completed date windows, mixed-currency validation and atomic private JSON output (POSIX mode `0600`; Windows uses the destination directory ACL).
- Shared private JSON output, bounded date ranges and provider-safe identifier helpers.
- Authenticated FinOps uploader for the existing tenant-scoped daily spend API. It validates the entire input before upload, injects the selected workspace ID, validates provider identifiers and currencies, rejects duplicate daily keys and reconciliation errors, enforces HTTPS outside localhost, disables redirects, bounds retries and never prints the bearer token.
- Exporters and importer enforce a maximum of 400 daily observations per file to match the import contract and keep API work bounded.
- FinOps console guidance identifies all three provider export paths and documents that cloud credentials remain customer-controlled.
- Provider setup, least-privilege access and acceptance instructions in `docs/operations/finops-provider-import-v038.md`.

## Validation performed in the authoring environment

| Check | Result |
|---|---|
| `make test-finops-connectors-v038` | Passed: 17 connector/importer tests and 15 FinOps/AWS service tests |
| `python -m pytest -q scripts/tests` | Passed: 163 tests |
| Architecture Advisor service suite | Passed: 33 tests |
| GitHub integration service suite | Passed: 43 tests |
| Pipeline service suite | Passed: 24 tests |
| Deployment service suite | Passed: 38 tests |
| `ruff check services packages scripts` | Passed |
| `python -m compileall -q services packages scripts` | Passed |
| Observability validator v0.36 | Passed: 9 metrics targets, 9 readiness targets, 5 alert rules and provisioning checks |
| Security workflow validator v0.37 | Passed: all external actions pinned and scan/dependency coverage validated |
| `git diff --check` | Passed |

The aggregate `make test` command did not complete before the authoring runner terminated it after the organization-service suite. The platform-common (16), catalog (7), entitlements (44) and organization (12) suites had passed before termination. The GitHub, pipeline and deployment suites passed in a separate run. Do not interpret this as a completed full-platform test run for v0.38.

## Checks not performed here

- Dashboard `npm run lint` / `npm run build` (dashboard `node_modules` was not installed in the authoring environment).
- Docker Compose validation, container builds or live Trivy image scans.
- Terraform CLI validation or live Kubernetes deployment.
- Calls against customer AWS, Azure or Google Cloud accounts; this environment has no customer cloud credentials.
- Reconciliation against a real provider statement/invoice, production Keycloak session, deployed FinOps API, or a live customer workspace.
- The complete `make test-release-v038` chain, which depends on the earlier full v0.37 release gates.

## Important operating boundaries

- Collection is operator-run/manual or externally scheduled; no background credential storage or continuous ingestion daemon is introduced.
- Provider metrics differ: AWS `UnblendedCost`, Azure `PreTaxCost`, and Google Cloud `cost + credits`. They are not represented as identical invoice amounts and are not converted between currencies.
- The current daily ledger accepts one currency per provider/account/region/date. Connectors fail closed when the source violates that constraint.
- Google Cloud rows with no billed project are associated with the export host project ID for API compatibility and tagged `allocation_status=unallocated`.
- The importer validates the complete file before starting, but sends observations individually. A mid-file API failure can leave earlier days committed; rerunning the same file is safe because the daily import API is checksum-idempotent.
- No live account acceptance, invoice reconciliation, FX, tax/accounting certification, autonomous optimization or automatic infrastructure changes are claimed.

This is a FinOps connector implementation milestone, not production certification. Enable it for a customer only after the provider identity, scope, cost metric, billing currency and imported totals have been checked in that customer's staging environment.
