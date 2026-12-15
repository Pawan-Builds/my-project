# Production readiness — v0.20.0

## Release intent

Usage metering and quota visibility foundations. No money movement, customer invoice, tax calculation, subscription checkout or paid plan activation is implemented.

## Required configuration

- `APP_ENV=production`.
- `INTERNAL_SERVICE_KEY`: unique random secret, at least 32 characters, no placeholder text.
- `DATABASE_URL`: PostgreSQL URL for the entitlements database.
- `OIDC_ISSUER` and `OIDC_JWKS_URL`: trusted HTTPS values.
- `OIDC_CLIENT_ID`: exact dashboard client identifier.
- `ORGANIZATION_SERVICE_URL`: internal organization-service URL.
- `CORS_ORIGINS`: exact trusted dashboard origin(s), never `*`.
- `ENTITLEMENTS_PLAN_QUOTAS_JSON`: product-approved quota policy; `null` means unlimited for that meter.
- `ENTITLEMENTS_METERING_ALLOWED_SOURCES`: only trusted workload service identifiers.
- `USAGE_MAX_BACKFILL_DAYS`: bounded ingestion backfill window, default 31.
- `NEXT_PUBLIC_ENTITLEMENTS_API`: browser-reachable public API origin; never put service secrets into this variable.

## Required staging verification

1. Back up and restore the dedicated `entitlements` database.
2. Apply the additive migration to PostgreSQL; confirm both indexes, unique constraint and immutable trigger.
3. Build the entitlements service from the repository root; verify the `platform_common` package is installed in the image.
4. Verify OIDC membership success, wrong-subject denial, cross-organization denial and organization-service outage fail-closed behavior.
5. Exercise duplicate and conflicting idempotency keys under concurrent requests.
6. Verify monthly aggregation around UTC month boundaries and quota policy override behavior.
7. Instrument each chargeable workload with durable event production before relying on totals.
8. Run full monorepo tests, dashboard `npm ci`, lint, typecheck and production build.
9. Test observability, rate limits, backups, restore, retention, incident response and a rollback rehearsal.

## Known limitations

- Meter events are append-only, but the service currently accepts events only from the explicit source allowlist using the shared internal key. Per-service credentials and signed service identity are future hardening work.
- Usage ingestion is not wired into every producer. A blank or incomplete usage ledger is possible until producers are instrumented.
- Quota checks are advisory and have a time-of-check/time-of-use race. They do not reserve usage or block operations.
- Plan quotas are starter defaults, not approved commercial packaging. Production requires explicit policy configuration.
- No payment provider, checkout, invoice, tax, refunds, proration, dunning, subscription lifecycle or reconciliation is included.
- PostgreSQL migration, container build, full frontend build and full monorepo test suite were not completed in this authoring environment.

Do not advertise usage as billable or quotas as hard limits until the above controls and integration work are complete.
