# BYOC v0.20.0 — Usage Metering and Quota Foundations

## Scope

v0.20 adds a usage ledger and monthly advisory quota reporting to the existing entitlements service. It is deliberately a billing foundation, not a payment processor. It does not collect money, create invoices, calculate tax, create checkout sessions, or activate paid subscriptions.

## Usage meters

| Meter | Unit | Purpose |
|---|---|---|
| `api_requests` | request | Count API requests reported by approved services |
| `deployments` | deployment | Count completed deployment operations reported by approved services |
| `resource_scans` | resource | Count resources inspected by discovery/scan operations |
| `compute_minutes` | minute | Count billable compute duration if a product service reports it |
| `storage_gb_hours` | gb_hour | Count storage consumption over time if a product service reports it |

Events are positive quantities. An event is immutable through the application and the PostgreSQL migration adds a trigger rejecting updates/deletes. Corrections require a separately designed adjustment workflow; do not edit ledger rows manually.

## API contracts

All internal endpoints require `X-Internal-Service-Key`.

- `POST /v1/internal/usage`: ingest one event. `org_id`, `meter_name`, positive `quantity`, allowlisted `source`, and a per-source `idempotency_key` are required. `occurred_at` must include a timezone and fall within the configured backfill window. Only approved, non-secret metadata fields are retained.
- `GET /v1/internal/usage/{org_id}?period=YYYY-MM`: return monthly totals and quota state.
- `POST /v1/internal/usage/check`: advisory preflight for an additional quantity.
- `GET /v1/plans`: public list of configured quota policies; no prices are returned.

Customer endpoint:

- `GET /v1/organizations/{org_id}/usage?period=YYYY-MM`: validates the OIDC access token, then validates the same subject's membership with the organization service before returning workspace usage.

Idempotency is unique on `(org_id, source, idempotency_key)`. Repeating the same event returns `already_recorded`; reusing the key for a different payload returns HTTP 409. Failed uniqueness races are resolved by re-reading the existing row.

## Quota policy

Quota windows are calendar months in UTC. Default quotas are initial product defaults and are not a pricing commitment. Production must explicitly set `ENTITLEMENTS_PLAN_QUOTAS_JSON` after the product owner has approved plan packaging. The JSON can partially override the defaults; use `null` for an intentionally unlimited meter. Unknown plans/meters, negative values and malformed JSON fail startup.

`/usage/check` is advisory. It does not reserve capacity and is subject to a race between the check and the operation. No workload service is automatically blocked by this release. Before advertising hard quotas or overage billing, each metered service must produce durable usage events and enforce quota atomically at its own operation boundary (or through a reservation API).

## Deployment and migration

The new table is in the dedicated `entitlements` PostgreSQL database. Back up that database before applying `scripts/migrate-entitlements-v020.sh`. The SQL is additive and safe to re-run. The service ORM also creates the table for local SQLite tests/development.

The entitlements container now builds from the repository root to include `packages/platform-common` for OIDC validation. Dashboard builds receive `NEXT_PUBLIC_ENTITLEMENTS_API` and the console adds a Usage & billing page.

## Production safeguards

In `APP_ENV=production`, startup rejects weak/default internal service keys, SQLite, non-HTTPS OIDC issuer/JWKS URLs, and missing explicit plan quota configuration. Set exact trusted `CORS_ORIGINS` values. The organization membership endpoint is called with the caller's bearer token; service-to-service calls use short timeouts and fail closed when membership cannot be verified.

Use a distinct high-entropy `INTERNAL_SERVICE_KEY` shared only across trusted service workloads. Do not expose it to the browser or place it in `NEXT_PUBLIC_*` variables.
