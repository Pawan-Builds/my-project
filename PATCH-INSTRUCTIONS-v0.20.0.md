# BYOC v0.20.0 — Incremental installation

Apply this patch to the tested v0.19.0 repository. Do not extract it over an older release.

## 1. Checkpoint and backup

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.20.0"

# Run from the host with PostgreSQL client tools installed.
docker compose exec -T postgres sh -lc 'pg_dump --format=custom --no-owner --no-acl -U "$POSTGRES_USER" -d entitlements' \
  > entitlements-before-v020.dump
```

Protect the dump as a secret because it contains customer entitlement data.

## 2. Extract the patch

Copy the ZIP to the repository root and extract it there:

```bash
unzip -o byoc-usage-metering-entitlements-patch-v0.20.0.zip -d .
```

Do not remove `.env`, database volumes, Terraform state, cloud credentials or customer configuration.

## 3. Configure

Update `.env`:

```dotenv
NEXT_PUBLIC_ENTITLEMENTS_API=http://localhost:8003
ENTITLEMENTS_METERING_ALLOWED_SOURCES=provisioning-service,infrastructure-service,deployment-service,architecture-advisor-service,pipeline-service
USAGE_MAX_BACKFILL_DAYS=31
```

Before production, also set a unique 32+ character `INTERNAL_SERVICE_KEY`, HTTPS `OIDC_ISSUER`/`OIDC_JWKS_URL`, exact `CORS_ORIGINS`, `APP_ENV=production`, and an explicitly approved `ENTITLEMENTS_PLAN_QUOTAS_JSON`. Do not expose the internal service key using a `NEXT_PUBLIC_*` variable.

## 4. Apply the additive entitlements migration

Ensure PostgreSQL and the v0.19 services are running, then:

```bash
make migrate-entitlements-v020
```

The migration targets the dedicated `entitlements` database, not `provisioning`.

## 5. Build and restart

```bash
docker compose build entitlements-service dashboard
docker compose up -d entitlements-service dashboard
docker compose ps -a
```

The entitlements Docker build context changes to repository root so that `packages/platform-common` can be installed for OIDC token validation.

## 6. Test and verify

```bash
make test-usage-metering
make test-entitlements
make test
```

Then verify:

```bash
curl -fsS http://localhost:8003/health
curl -fsS http://localhost:8003/v1/plans
```

Sign in to the dashboard, select a workspace and open **Manage → Usage & billing**. Confirm the correct workspace plan, UTC month and meter totals display. A new workspace may show zero usage until its product services report events.

## 7. Internal usage event example

Use a real organization ID and a fresh idempotency key. Do not run from a browser and do not expose the internal key:

```bash
curl -fsS -X POST http://localhost:8003/v1/internal/usage \
  -H "X-Internal-Service-Key: ${INTERNAL_SERVICE_KEY}" \
  -H "Content-Type: application/json" \
  -d '{
    "org_id": "org_REPLACE_ME",
    "meter_name": "deployments",
    "quantity": "1",
    "source": "provisioning-service",
    "idempotency_key": "deployment-REPLACE_WITH_JOB_ID",
    "metadata": {"provider": "aws", "environment": "staging"}
  }'
```

A repeated identical event returns `already_recorded`; reusing the idempotency key for different content returns HTTP 409.

## Rollback

Revert the code patch to the v0.19.0 checkpoint and rebuild the service/dashboard. The migration is additive and the usage table can remain unused during rollback. Do not drop the table or delete ledger rows as part of routine rollback.
