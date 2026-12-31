# BYOC v0.28.0 — durable provisioning execution

## Goal and safety boundary

v0.28.0 serializes queued/running provisioning and governance work per stack and adds database-backed worker lease heartbeats with a monotonically increasing fencing generation. It does not change Terraform plan contents, approval binding, provider role assumption, or apply semantics.

The database is the authority for queue ownership. An API-side pre-check is only a friendly error path; PostgreSQL's partial unique index is the final concurrency guard across API and worker replicas.

## Database migration 0009

Apply `services/provisioning-service/migrations/0009_execution_safety.sql` with the production migration principal after taking and verifying a PostgreSQL backup. The migration:

- adds `lease_generation BIGINT NOT NULL DEFAULT 0`;
- adds nullable `lease_heartbeat_at TIMESTAMPTZ`;
- refuses to migrate while any job is `running`, so an older worker without fencing cannot straddle the schema change;
- rejects migration if more than one `queued` job already exists for a stack;
- creates unique partial index `uq_provisioning_job_active_stack` on `stack_id` for non-null stack IDs whose status is `queued` or `running`.

It does not delete, cancel, or reorder existing jobs. If the migration is blocked, use this read-only diagnostic query:

```sql
SELECT stack_id,
       COUNT(*) AS active_job_count,
       ARRAY_AGG(id ORDER BY created_at) AS job_ids,
       ARRAY_AGG(kind ORDER BY created_at) AS job_kinds,
       ARRAY_AGG(status ORDER BY created_at) AS job_statuses
FROM provisioning_jobs
WHERE stack_id IS NOT NULL
  AND status IN ('queued', 'running')
GROUP BY stack_id
HAVING COUNT(*) > 1;
```

Inspect every listed job against its Terraform plan, remote state lock, provider activity and audit events. If any apply may have started, route it to explicit reconciliation; do not mark it failed or requeue it just to make the migration pass. Retry migration 0009 only after all old workers have drained and each stack has at most one queued job. The migration runs transactionally; either guard failure rolls back the column and index changes.

Example production migration invocation (run through your approved migration runner, not from the public API container):

```bash
psql "$PROVISIONING_ADMIN_DATABASE_URL" \
  -v ON_ERROR_STOP=1 \
  -f services/provisioning-service/migrations/0009_execution_safety.sql
```

## Worker lease and fencing behavior

- Claiming a queued job increments `lease_generation` and stores only the keyed hash of a new random lease token.
- PostgreSQL workers renew the lease in an independent heartbeat thread. The update succeeds only when job ID, `running` state, token hash, generation and unexpired lease all match.
- A stale worker cannot renew a newer generation, and an expired lease is never revived.
- Critical state transitions use the same generation and token predicates. A worker that loses ownership cannot commit a stale success/failure transition.
- A job whose apply had started when its lease expires is moved to `reconciliation_required`; it is never automatically requeued. Existing Terraform remote-state locking remains an additional protection, not a replacement for this queue fence.
- Non-apply jobs may be requeued only under the existing bounded-attempt policy. Their stale database writes are fenced out.
- SQLite is development/test-only; the independent heartbeat thread is disabled there because SQLite cannot safely model the multi-connection worker pattern. Production configuration already rejects SQLite.

## Per-stack operation serialization

Only one `queued` or `running` job may exist for a stack at a time. Conflicting API requests return HTTP 409 and should be retried after the active operation reaches a terminal state. On-demand drift scans and scheduled compliance scans use the same lane. A scheduled monitor skips a busy stack and advances its next-run deadline instead of creating a duplicate assessment.

The partial index permits historical terminal jobs to remain queryable. `reconciliation_required` is intentionally a human-review state, not an automatic retry state.

## Deployment order

1. Back up PostgreSQL and verify that a restore point exists.
2. Put provisioning mutations into maintenance mode and stop all old provisioning API/worker replicas from accepting new jobs.
3. Let safe running jobs finish. Do not forcibly terminate an apply merely to shorten the maintenance window. Reconcile any uncertain apply first; migration 0009 intentionally refuses to proceed while any job remains `running`.
4. Run the duplicate queued-job diagnostic query above; resolve any duplicate stack lane by operator review.
5. Apply migration 0009 using a migration-only database principal.
6. Verify both new columns and the partial unique index in `pg_catalog` / `information_schema`.
7. Deploy the v0.28.0 provisioning API and worker images together, then re-enable mutations. Do not roll back the database migration.
8. Run the read-only runtime smoke and the real PostgreSQL execution integration job.
9. Perform a staging-only worker interruption test on a non-production stack and verify that an apply started before interruption goes to `reconciliation_required`.

## Rollback

If the application release must be rolled back, keep migration 0009 and its unique index in place. The prior application version can ignore the added nullable/metadata columns, but it will still benefit from the database uniqueness constraint. Do not drop the index or columns during an application rollback. Reintroducing an older worker without lease fencing increases stale-worker risk; pause provisioning workers until a compatible release is restored.

## Operational requirements and limits

- Monitor queued-job age, heartbeat age, lease-expiration recoveries, `reconciliation_required` counts and HTTP 409 operation conflicts.
- Alert on any lease expiry during apply and require operator reconciliation before another write operation.
- Keep remote Terraform state versioning, encryption, locking and backups enabled for each supported provider.
- This release does not provide per-job VM/microVM isolation, network egress filtering, SSRF protection, external host attestation, or independent disaster recovery. Container hardening from v0.26 remains useful but is not a hostile-code sandbox.
- The PostgreSQL integration test in CI applies all migrations to a disposable PostgreSQL 16 service and verifies real unique-index and lease-renewal behavior. SQLite tests do not replace that integration test.

## Disposable local PostgreSQL integration test

The SQLite suite intentionally skips the PostgreSQL-only integration module. To run it locally, use a disposable PostgreSQL 16 container and a test database that contains all provisioning migrations. Do not point this test at production or a database with customer data. Example single-shell sequence:

```bash
set -euo pipefail
container=byoc-v028-postgres-test
cleanup() { docker rm -f "$container" >/dev/null 2>&1 || true; }
cleanup
docker run -d --name "$container" -p 55432:5432 \
  -e POSTGRES_DB=byoc_v028_test \
  -e POSTGRES_USER=byoc_test \
  -e POSTGRES_PASSWORD=byoc-v028-local-test-only \
  postgres:16 >/dev/null
trap cleanup EXIT
until docker exec "$container" pg_isready -U byoc_test -d byoc_v028_test >/dev/null 2>&1; do sleep 1; done
for migration in services/provisioning-service/migrations/*.sql; do
  docker exec -i "$container" psql -U byoc_test -d byoc_v028_test -v ON_ERROR_STOP=1 -f - < "$migration"
done
export BYOC_PROVISIONING_TEST_DATABASE_URL='postgresql+psycopg://byoc_test:byoc-v028-local-test-only@127.0.0.1:55432/byoc_v028_test'
python -m pip install -r services/provisioning-service/requirements-dev.txt
make test-provisioning-postgres-v028
```

To run the entire release gate while that temporary database is available, replace the last command with `make test-release-v028`. The shell trap removes only this disposable test container; it does not touch the application's Compose database or volumes.
