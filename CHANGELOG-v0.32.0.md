# Changelog — v0.32.0

- Added a read-only reconciliation phase for deployment jobs whose apply lease expired or whose agent reports an apply failure. The customer-side agent inspects actual runtime state instead of replaying an apply.
- Added organization-scoped reconciliation evidence with a report hash, reporting agent ID/version, observed image reference/digest, attempt number and bounded summary.
- An interrupted deployment is marked successful only when inspection verifies the exact approved immutable image and a healthy runtime state.
- Unknown, degraded or mismatched target states remain blocked. Retry and cancellation are allowed only after an `absent` observation; another inspection requires an explicit owner/admin request.
- Added a recovery sweep so expired apply leases are transitioned even when the customer-side agent is offline.
- Added tests for Compose, Kubernetes and Helm read-only reconciliation, queue idempotency, digest drift, lease expiry and tenant-scoped evidence.
- Added additive migration `0003_reconciliation_evidence.sql`; service startup creates the evidence table using the existing SQLAlchemy schema migration path.
