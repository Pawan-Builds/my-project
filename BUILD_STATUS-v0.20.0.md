# Build status — v0.20.0

## Included
- Usage/metering implementation in `services/entitlements-service`.
- Additive PostgreSQL schema and migration script for the dedicated `entitlements` database.
- OIDC and organization membership protected workspace usage endpoint.
- Dashboard usage page and navigation.
- Compose, Dockerfile, Makefile and `.env.example` integration.

## Validation performed in the reconstructed v0.19.0 source tree
- Entitlements tests: 22 passed (including the original entitlement tests and v0.20 usage-metering tests).
- Platform-common: 6 passed.
- Catalog: 3 passed.
- Organization: 5 passed.
- Architecture advisor: 32 passed.
- GitHub integration: 23 passed.
- Pipeline: 22 passed.
- Deployment: 22 passed.
- Infrastructure: 42 passed.
- Focused provisioning/audit/governance regression selection: 34 passed.
- Total successful test cases across the listed suites/selections: 211 (including the focused provisioning selection).
- Python compilation: passed.
- Docker Compose YAML parsing: passed; Docker CLI was unavailable, so Compose interpolation/build validation was not run.
- Migration shell syntax: passed; the migration was not executed against PostgreSQL in this environment.
- Changed TSX syntax transpilation: passed. Full Next.js lint/typecheck/build was not run because npm dependency installation timed out and `node_modules` was unavailable.

The root `make test` command started and all suites listed above before the provisioning target passed, but the command exceeded the 120-second execution limit during the full provisioning suite. It is not reported as a full-suite pass. The focused 34-test provisioning/audit/governance selection passed.

## Production status

This is an implementation milestone, not production certification. Before paid usage or customer-facing quotas are enabled, run the full repository test suite in CI, execute the migration against a PostgreSQL staging database, complete the dashboard production build, instrument durable usage producers in each chargeable service, and review tenant isolation, concurrency, backup/restore and retention controls.
