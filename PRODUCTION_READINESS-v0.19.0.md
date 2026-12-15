# v0.19.0 — Build and production-readiness report

## Delivered

- Per-organization SHA-256 hash-chain heads and monotonically increasing audit sequences.
- Canonical event hashing over event identity, organization, actor, event type, resource, summary, details and UTC timestamp.
- Consistent transactional append integration for API, worker and customer-CI writers (event row plus chain-head update). Existing business-action transaction boundaries are preserved.
- Chain verification for event hashes, adjacent links, sequence continuity, genesis anchor and stored head consistency.
- Legacy pre-v0.19 events explicitly excluded from verified coverage and counted separately.
- Owner/admin-only bounded ZIP evidence export with JSONL, manifest and SHA256SUMS.
- Audit Logs dashboard route using the already registered `/console/audit-logs` navigation entry.
- Additive PostgreSQL migration `0008_audit_integrity.sql`.

## Validation performed in this build environment

The focused audit suite contains 9 tests and passed. The complete provisioning-service suite contains 79 tests and passed in this reconstructed test workspace.

| Check | Result | Boundary |
|---|---:|---|
| Focused audit unit/API suite | 9 passed | SQLite integration/test database |
| Complete provisioning-service suite | 79 passed | Test workspace with a temporary auth import shim because the reconstructed patch workspace did not include `packages/platform-common` |
| Python compilation | Passed | `compileall` over provisioning app and tests |
| Bash syntax | Passed | Migration script |
| PostgreSQL migration/concurrency | Not run | `psql` and Docker were not available in this build environment; requires a live PostgreSQL service and multi-writer deployment |
| Full dashboard lint/build | Not run | The reconstructed patch workspace did not include dashboard `package.json` / lockfile; run in the complete repository |
| AWS/Azure/GCP live integration | Not run | Requires customer-owned disposable sandbox accounts |
| Production security certification | Not performed | Requires independent review and live environment evidence |

The 79 passing service tests are useful regression evidence, but the test-only auth shim is not a substitute for running the suite against the actual shared authentication package in the complete repository.

## Required production gates

1. Run migration 0008 against a restored PostgreSQL staging copy; verify idempotent re-run, backup restore and old-event compatibility.
2. Run concurrent audit appends from at least two API replicas and two worker replicas for the same organization; verify no duplicate sequence, missing link, duplicate event, head mismatch or lost append during transaction retry/failover.
3. Verify every audit writer is on v0.19 before treating events as chained. Confirm the event inventory includes API, worker, customer-CI and any other service-side emitters.
4. Run full-chain verification for small and >10,000-event organizations; confirm partial-window status is never displayed as a complete verification pass.
5. Test tampering, deleted/missing rows, altered head, rollback, worker crash and database failover in staging. Raise an operational alert on `failed` integrity status.
6. Review audit detail fields for secrets and personal data; confirm export authorization, tenant isolation, storage encryption, retention and deletion policy.
7. Run dashboard `npm ci`, lint, type-check and production build using the production lockfile; run browser E2E for owner/admin vs developer/viewer access and file download.
8. Add independently administered WORM/KMS/signature anchoring before describing the audit history as immutable or externally verifiable.
9. Complete independent application security review, image/dependency scans, backup/restore rehearsal, monitoring, incident ownership and launch runbooks.

## Important limitations

The chain starts at migration 0008. Historical v0.18 and earlier events are preserved, but not backfilled into a trusted chain. The database chain is tamper-evident against accidental or partial modification; it is not immutable against a privileged database administrator. This release is service-tested and migration-ready, but it is not production-certified until the gates above pass.
