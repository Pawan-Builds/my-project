# BYOC v0.28.0 patch instructions

Base: v0.27.0 (last customer-confirmed release)
Patch type: additive application, migration, CI and test overlay
Database migration: `services/provisioning-service/migrations/0009_execution_safety.sql`
Payment/provider templates/dashboard: unchanged

## 1. Protect the repository and data

```bash
git status --short
```

Commit or stash any unrelated local changes before extracting this patch. Do not remove Docker volumes, PostgreSQL data, Keycloak realm data, Redis data, cloud state buckets or customer state files.

## 2. Apply the overlay

Extract the v0.28.0 ZIP at the repository root, preserving paths. Review `PATCH-FILES-v0.28.0.txt`.

## 3. Run local checks

```bash
source .venv/bin/activate

git diff --check
ruff check services packages scripts
python -m compileall -q services packages scripts
python -m pytest -q scripts/tests
(cd services/provisioning-service && PYTHONPATH=$PWD:../../packages/platform-common python -m pytest -q)
make validate-provisioning-migration-v028
make test-provisioning-execution-v028
```

`test_postgres_execution_safety_v028.py` is skipped in the ordinary SQLite suite. The `test-provisioning-postgres-v028` and `test-release-v028` Make targets fail closed unless `BYOC_PROVISIONING_TEST_DATABASE_URL` points to a disposable, fully migrated PostgreSQL database. See `docs/provisioning/durable-execution-v0.28.0.md` for an isolated PostgreSQL 16 Docker test container. After creating that test database and exporting its URL, run `make test-provisioning-postgres-v028` and `make test-release-v028`. The hosted release workflow runs the same integration test against PostgreSQL 16 after applying all migrations. Never treat a skipped test as a PostgreSQL pass.

## 4. Production database migration

Before rollout:

1. Back up PostgreSQL and verify restore capability.
2. Put provisioning mutations into maintenance mode and stop all old provisioning API/worker replicas from accepting new jobs.
3. Let safe running jobs finish. Do not forcibly terminate an apply merely to shorten the maintenance window. Migration 0009 intentionally blocks if any job remains `running`.
4. Run the duplicate queued-job diagnostic in `docs/provisioning/durable-execution-v0.28.0.md` and resolve any duplicate stack lane by operator review.
5. Apply migration 0009 using the migration-only principal:

```bash
psql "$PROVISIONING_ADMIN_DATABASE_URL" -v ON_ERROR_STOP=1 \
  -f services/provisioning-service/migrations/0009_execution_safety.sql
```

6. Verify the new columns and index, then deploy API and worker images from the same commit before re-enabling provisioning mutations.

Do not set `PROVISIONING_AUTO_CREATE_SCHEMA=true` in production. Do not remove the new index/columns during application rollback; see the durable-execution document.

## 5. Runtime and staging verification

```bash
docker compose config --quiet
docker compose build provisioning-service provisioning-worker
docker compose up -d --force-recreate provisioning-service provisioning-worker
bash scripts/ci/smoke-compose-stack.sh
```

In a disposable staging environment, test concurrent requests for one stack (second request must receive HTTP 409), lease renewal, worker termination before apply, and worker termination after apply begins. Confirm the latter becomes `reconciliation_required` and is not requeued. Reconcile any cloud-side partial outcome before another write operation.

## 6. Promotion

Require the hosted `full-platform-release-validation` workflow to pass, especially `Provisioning PostgreSQL migration and execution constraint`. Stage only files listed in `PATCH-FILES-v0.28.0.txt`. Never commit `.env`, OIDC tokens, cloud credentials, state files, plan artifacts or acceptance reports.
