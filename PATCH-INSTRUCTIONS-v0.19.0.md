# BYOC v0.19.0 — Incremental patch installation

## Baseline

Apply this patch to the tested BYOC v0.18.0 repository only. It is an overlay, not a replacement repository. Do not extract it into a clean directory and expect it to be independently runnable.

## 1. Checkpoint and database backup

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.19.0"
mkdir -p backups
backup_file="backups/provisioning-before-v019-$(date -u +%Y%m%dT%H%M%SZ).sql"
docker compose exec -T postgres sh -lc 'pg_dump -U "$POSTGRES_USER" -d provisioning' > "$backup_file"
test -s "$backup_file"
```

Keep the backup in encrypted, access-controlled storage outside the normal application volume. Verify the backup by restoring it to a disposable PostgreSQL instance before relying on it.

## 2. Overlay the patch

Extract `byoc-audit-integrity-evidence-patch-v0.19.0.zip` into the existing repository root, preserving the directory structure. Review `git diff` before deployment.

## 3. Apply migration 0008

Run after confirming v0.18 migration `0007_compliance_monitoring.sql` is already applied:

```bash
./scripts/migrate-provisioning-v019.sh
```

Or use the full migration target when provisioning migrations have not yet been applied in the target environment:

```bash
make migrate-provisioning-v019
```

The migration is additive. Legacy audit rows stay in place with NULL chain metadata; do not manually rewrite or delete them.

## 4. Run tests and static checks

```bash
make test-audit-integrity
make test-provisioning
make test
make lint
```

For the dashboard, from the existing locked dashboard workspace:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

Use the repository's committed Node version and lockfile. Do not replace a committed lockfile with a newly generated one during a patch upgrade.

## 5. Deploy the API, worker and dashboard together

```bash
docker compose config --quiet
docker compose up --build -d provisioning-service provisioning-worker dashboard
docker compose ps -a
curl -fsS http://localhost:8009/health
curl -fsS http://localhost:8009/ready
```

Both health routes should report service version `0.19.0`. Deploy all audit writers together; while any v0.18 process is still writing, those writes remain legacy/un-chained.

## 6. Verify in staging

Use an organization with disposable test data:

```bash
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8009/v1/organizations/$ORG_ID/provisioning/audit/integrity?limit=10000"
```

A complete chain that fits within the 10,000-event verification window should report `status: verified` and `verified: true`. A larger chain may report `partial_window_verified`; that is not a full-chain pass. A mismatch reports `failed` and must be investigated as a security event.

Open `/console/audit-logs` in the dashboard. Verify that an owner/admin can export an evidence ZIP and that a developer/viewer cannot. Inspect `manifest.json`, `audit-events.jsonl` and `SHA256SUMS.txt` in the bundle.

## Rollback

The migration is additive and v0.18 code ignores the additional columns/table. In most code rollback cases, deploy the previous application image and leave migration 0008 in place. Writes made by v0.18 during rollback will be reported as legacy/un-chained. Do not restore the pre-migration database backup over live writes. Restore only under an approved recovery procedure with a write freeze and explicit data-loss assessment.

## Data and behavior notes

- The hash chain covers new user, worker and customer-CI audit events written by v0.19.
- Events created before migration 0008, and events written by any old v0.18 process after migration, are not chained.
- Evidence export is owner/admin-only, bounded to 5,000 events and 25 MiB of JSONL; date ranges are limited to 366 days.
- Exports contain existing audit details. Treat them as sensitive operational records and store/share them only under the organization's data-handling policy.
- Hash chaining is tamper-evident, not WORM storage or a digital signature. A privileged database operator could rewrite both events and hashes. Independent KMS signing or immutable storage is not part of this patch.
