# v0.28.0 — Durable provisioning execution

- Added additive PostgreSQL migration 0009 for fenced lease-generation metadata and one active operation per stack.
- Added database-backed worker lease heartbeat and monotonic fencing generation. Expired leases are never renewed by a stale worker.
- Kept started Terraform applies out of automatic retry; expiry during apply transitions to `reconciliation_required`.
- Serialized on-demand drift scans and scheduled compliance scans with other operations on the same stack.
- Added fail-closed migration duplicate detection, regression tests and a real PostgreSQL 16 CI integration test.
- No provider template, pricing, payment, workspace or Terraform plan/apply contract changes.

This is an execution-safety release, not a production certification. See `PRODUCTION_READINESS-v0.28.0.md` and `docs/provisioning/durable-execution-v0.28.0.md`.
