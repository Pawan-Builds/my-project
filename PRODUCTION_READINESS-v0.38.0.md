# v0.38.0 production readiness and release gate

v0.38.0 adds provider-authenticated FinOps exports and an authenticated import utility. It is a code-complete connector milestone only after the automated release tests and static checks pass in the user's v0.37 checkout. It is not a production certification.

## Automated checks

- `make test-release-v038`
- `ruff check services packages scripts`
- `git diff --check`
- `python -m compileall -q services packages scripts`
- `cd web/dashboard && npm run lint && npm run build`

## Required staging acceptance

1. Use a dedicated AWS SSO role with only `ce:GetCostAndUsage`; export a completed date range and reconcile the selected `UnblendedCost` values against Cost Explorer.
2. Use an Azure identity with Cost Management Reader; query the correct subscription and reconcile `PreTaxCost`, region, currency and date coverage against Cost Analysis.
3. Enable Google Cloud Billing Standard or Detailed export; use BigQuery Job User and dataset Data Viewer; verify the table, billing account, project allocation, credit treatment, query bytes billed and currency against Billing reports.
4. Use a staging BYOC workspace with an active FinOps entitlement and permitted role. Test valid import, replay (unchanged), corrected day (replace), expired token, no membership, no entitlement, viewer role, HTTPS rejection and malformed/mixed-currency source data.
5. Confirm budgets, forecasts, signals and audit rows reflect imported data; remember forecasts require the configured minimum number of observed days.
6. Verify provider exports and local JSON are treated as confidential financial data; ensure TLS, request body limits, token expiry, reverse-proxy logs and backup/retention policies are correct.

## Release policy

Do not enable a provider connector for a customer until that customer's account scope, data permissions and cost metric are checked in staging. Do not describe imported spend as an invoice-final total. Do not claim savings based only on a forecast or recommendation. Infrastructure changes continue to require the existing customer-reviewed, hash-bound approval and execution path.
