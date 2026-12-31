# BYOC v0.25.0 — Customer acceptance and runtime integration gate

- Extended the existing read-only customer acceptance runner with explicit CORS preflight checks for all nine browser-facing APIs.
- Added exact dashboard-origin validation, allowed-method validation and required Authorization-header validation.
- Changed the default local dashboard URL/browser origin to the canonical `http://localhost:3000`.
- Added an authenticated workspace restoration contract that ties the OIDC subject to the requested organization membership and preferred workspace without creating or modifying customer data.
- Extended the Compose runtime smoke script so API health alone is insufficient: browser CORS, OpenAPI route contracts, catalogue maturity, four-plan pricing and public dashboard routes must also pass.
- Added regression tests for origin mismatch, missing CORS methods/headers, workspace membership/preference mismatch, acceptance token redaction and smoke-gate failure propagation.
- Added current feature-scope and production launch-gate documentation.
- No database migration, customer data mutation, cloud provisioning or billing behavior change.
