# Changelog — v0.20.0

## Added
- Append-only usage ledger in the entitlements database with unique organization/source/idempotency keys.
- Internal, authenticated usage ingestion, monthly summary and quota preflight endpoints.
- UTC calendar-month quota calculation for API requests, deployments, resource scans, compute minutes and storage GB-hours.
- Configurable plan quota policy through `ENTITLEMENTS_PLAN_QUOTAS_JSON`; invalid policy fails startup.
- OIDC-protected organization usage endpoint with an organization-service membership check for the token subject.
- Customer-facing Usage & billing console page and navigation entry.
- PostgreSQL migration `0001_usage_metering.sql` with positive-quantity checks, indexes, uniqueness and immutable-row trigger.
- Production startup checks for PostgreSQL, strong internal key, HTTPS OIDC settings and explicit plan quota policy.

## Important boundaries
- This release does not collect payments, create invoices, calculate taxes, start subscriptions or implement a payment-provider integration.
- Quota preflight is advisory and does not reserve capacity or hard-block workloads.
- Product services must be instrumented with durable event production before usage totals can be treated as complete or chargeable.
