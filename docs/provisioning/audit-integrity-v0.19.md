# BYOC Audit Integrity & Evidence Export — v0.19.0

## Purpose

v0.19.0 adds tamper-evident per-organization hash chaining to the existing provisioning audit stream and a bounded evidence-bundle export. It does not create the independent Audit microservice defined in the long-term architecture; the chain remains owned by the provisioning service's audit table.

## Hash-chain behavior

- Each organization has an independent chain head row in `provisioning_audit_chain_heads`.
- New user, worker and customer-CI audit events are appended through one helper. The event row and chain-head update commit or roll back together. Existing route-level commit boundaries are preserved, so this release does not guarantee that every earlier business-state mutation and its subsequent audit append are one indivisible transaction.
- PostgreSQL appenders lock the organization head with `SELECT ... FOR UPDATE`; initialization uses `INSERT ... ON CONFLICT DO NOTHING`.
- Event digests use SHA-256 over the prior digest plus canonical JSON containing the audit event identity, organization, actor, event type, resource, summary, details and UTC timestamp.
- A unique organization/sequence index prevents duplicate chain sequence numbers.
- Rollbacks roll back the event and chain-head update together.
- Events created before migration 0008 remain available with NULL chain metadata. They are reported as legacy/unanchored and are not falsely represented as verified.

This is tamper-evident within the application/database trust boundary. It is **not** WORM storage, a digital signature, a regulatory attestation, or protection against a database superuser who can rewrite every event and the chain head. A later hardening release should anchor periodic chain-head digests in an independently administered KMS/signing system or immutable object store, with separate credentials and retention policy.

## API

- `GET /v1/organizations/{org_id}/provisioning/audit/integrity?limit=10000`
  - Requires workspace membership.
  - Checks event hashes, adjacent links, sequence continuity and the stored chain head.
  - Returns `verified` only when the entire chain from genesis was checked. When the chain exceeds the requested window (maximum 10,000), it returns `partial_window_verified` if the selected newest window is internally sound. A mismatch returns `failed`.
  - Reports the count of pre-v0.19 legacy events without chain metadata.
- `GET /v1/organizations/{org_id}/provisioning/audit/export?start_at=...&end_at=...&limit=5000`
  - Owner/admin only.
  - Produces a ZIP containing `audit-events.jsonl`, `manifest.json` and `SHA256SUMS.txt`.
  - Maximum 5,000 events, 25 MiB uncompressed JSONL, and a maximum 366-day requested range.
  - Export includes existing event detail data and chain metadata where available. The export action is recorded after the bundle is generated, so the new export event appears in subsequent audit queries rather than inside its own bundle. Review data classification before sharing an export externally.

## Migration

Apply `services/provisioning-service/migrations/0008_audit_integrity.sql` after v0.18 migration 0007. The script is additive. It does not rehash legacy rows, change existing event payloads, or modify customer cloud resources or Terraform state.

## Operational notes

- Back up the provisioning database and verify restore before migration.
- Confirm all API and worker processes are deployed together; mixed v0.18/v0.19 writers would produce unchained legacy events until all writers upgrade.
- Run migration 0008 once before deploying v0.19 workers/API.
- Monitor failed chain verification and treat it as a security incident pending investigation; do not silently reset the head.
- Keep audit exports in approved encrypted storage with restricted access and retention.
- PostgreSQL concurrency and failover behavior must be load-tested with multiple writers before production certification. SQLite is only for local tests.

## Verification

The focused suite covers isolated organization chains, hash tampering, head tampering, transaction rollback, partial-window status, organization-scoped API verification and owner/admin-only export. Production acceptance additionally requires live PostgreSQL migration/restore testing, multi-worker concurrent append tests, security review and independent anchoring/retention decisions.
