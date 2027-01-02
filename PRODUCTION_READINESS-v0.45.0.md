# Production readiness — v0.45.0

## Scope

Read-only customer launch checklist in the dashboard, derived from authenticated service API results.

## Safeguards

- Uses the active workspace ID and signed-in user's bearer token for each API call.
- Retries an expired-token 401 once after forced token refresh; otherwise reports a blocked/unknown state.
- Uses `cache: no-store` and ignores responses from superseded/unmounted workspace requests.
- Uses only GET requests and does not start provisioning, discovery, billing, compliance scans or pipelines.
- Reports API denial, service unavailability, missing configuration and empty result sets as non-ready states.
- Exports a point-in-time JSON summary without access tokens or secrets.
- Explicitly states that a successful checklist is not a compliance certification or guarantee of production safety.

## Required production acceptance

1. Run complete `make test-release-v045`, including the inherited v0.43 disposable PostgreSQL gate and migration 0010 gate.
2. Run dashboard TypeScript lint and production build; exercise the page in a browser with owner, admin, developer and viewer roles.
3. Switch rapidly between two organisations during refresh and verify no old organisation data appears in the active workspace report.
4. Test each API independently unavailable, expired tokens, plan-gated 402/403, no-data states, large audit history and partial service coverage.
5. Verify downloaded report contents and customer data retention controls; obtain customer consent before sharing it outside the workspace.
6. Use the report as an operational checklist only. Complete manual security review, backup/restore drill, support runbook, incident process, customer acceptance and legal agreements separately.
