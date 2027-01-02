# Apply BYOC v0.44.0 + v0.45.0 (cumulative overlay on v0.43.0)

This bundle contains two consecutive releases. It preserves the v0.43 commercial catalogue and checkout behavior, including Free ₹0, Base ₹35,000, Professional ₹95,000 and Enterprise ₹1,75,000 (annual-equivalent monthly prices), the existing monthly uplift and GST handling.

## 0. Preconditions

- Start from the v0.43.0 checkout whose `make test-release-v043` has completed successfully.
- Use a clean Git working tree. Keep a database backup and a tested restore path.
- Do not run the persistent migration against a guessed or production database URL. Review the target, tenant data and maintenance window first.

```bash
cd /mnt/d/startup.v2/startupv2
git status --short
git add -A
git commit -m "checkpoint before BYOC v0.44-v0.45"
```

## 1. Extract the bundle

Extract `byoc-v0.44-v0.45-two-release-overlay.zip` into the repository root, preserving its paths. Do not extract into `web/dashboard` or a parent folder.

```bash
unzip -o byoc-v0.44-v0.45-two-release-overlay.zip -d .
```

## 2. Install/runtime configuration

Keep the production `INTERNAL_SERVICE_KEY` secret identical for the Architecture Advisor and Provisioning services, but rotate it from the local Compose default using your production secret manager. Do not commit it to `.env`, print it in logs, or send it in tickets.

Keep these controls enabled in production unless your approved policy explicitly differs:

```dotenv
PROVISIONING_FINOPS_PREFLIGHT_REQUIRED=true
PROVISIONING_BLOCK_OVER_BUDGET=true
```

`ARCHITECTURE_ADVISOR_URL` must resolve from both the Provisioning API and worker containers. The cost delta entered by the customer is an estimate, not a provider quote.

## 3. Persistent database migration (required before v0.44 API/worker rollout)

The release test applies migration 0010 to a disposable PostgreSQL database. That is deliberately isolated and does **not** upgrade the persistent environment. Back up the provisioning database, rehearse restore, pause/drain provisioning mutations, and confirm migrations 0001–0009 are already applied.

Ensure the PostgreSQL client (`psql`) is installed in WSL (Ubuntu: `sudo apt-get update && sudo apt-get install -y postgresql-client`). Set the explicitly selected raw PostgreSQL URL through your secret manager or read it without placing the password in shell history (it must start with `postgres://` or `postgresql://`; SQLAlchemy `postgresql+psycopg://` is not accepted by this script):

```bash
read -rsp 'Provisioning DB URL: ' BYOC_PROVISIONING_MIGRATION_DATABASE_URL; echo
export BYOC_PROVISIONING_MIGRATION_DATABASE_URL
make migrate-provisioning-v044
unset BYOC_PROVISIONING_MIGRATION_DATABASE_URL
```

The migration command checks that `public.provisioning_plans` exists, applies only `0010_cost_impact_review.sql` transactionally, verifies the new review table columns, and never drops a table or database. Do not deploy v0.44 API/worker code unless this migration succeeds. If the migration fails, stop the rollout and investigate; do not delete or recreate the database.

## 4. Deploy order

1. Deploy the Architecture Advisor service with the same `INTERNAL_SERVICE_KEY` used by Provisioning.
2. Deploy the Provisioning API and worker after migration 0010 is confirmed.
3. Deploy the dashboard.
4. Confirm service health/readiness and verify the new onboarding page with separate owner, admin, developer and viewer accounts.

For a Compose deployment, review the service names and environment file first, then rebuild only the affected services (or use the documented whole-stack deployment procedure):

```bash
docker compose config --quiet
docker compose build architecture-advisor-service provisioning-service provisioning-worker dashboard
docker compose up -d architecture-advisor-service provisioning-service provisioning-worker dashboard
```

If your Compose file uses different service names, use the exact names from `docker compose config --services`; do not guess.

## 5. Validate the two releases

```bash
source .venv/bin/activate
make test-finops-change-impact-v044
make validate-provisioning-migration-v044
make test-customer-launch-readiness-v045
make test-release-v045
```

`make test-release-v045` inherits all v0.43 release gates, including its mandatory disposable PostgreSQL 16 integration test, then validates migration 0010 on a disposable database and runs the v0.44/v0.45 gates, Ruff, compileall, dashboard lint and production build. A skipped inherited provisioning test is reported as skipped; tests are not removed to produce a green build.

## 6. Production acceptance before enabling customer changes

- Verify migration 0010 and backup/restore on a production-like database.
- Test owner/admin-only review, cross-tenant denial, plan hash/configuration drift, idempotent replay and conflicting retries.
- Test within-budget, over-budget, no-budget, currency/account/region mismatch, advisor outage, invalid internal response and budget changes between review and apply.
- Confirm both API approval and worker pre-apply recheck fail closed when the required FinOps preflight is unavailable.
- Test only the provider/resource/runtime combinations that are explicitly marked accepted in the product capability matrix.
- Verify Launch readiness shows unavailable/blocked/unknown states honestly and does not mutate infrastructure.
- Complete customer-specific security, legal, support, restore and operational acceptance before production workloads are connected.

## 7. Rollback

The 0010 migration is additive. If application rollback is required, stop v0.44 API/worker processes and restore the previous application release while leaving the additive review table and its evidence intact. Do not drop the table as part of a normal application rollback. Reconcile any in-flight provisioning job before restarting workers.

## 8. Where to find the implementation

- FinOps-aware review UI: `web/dashboard/app/console/provisioning/page.tsx`
- Read-only launch readiness: `web/dashboard/app/console/onboarding/page.tsx`
- Provisioning migration: `services/provisioning-service/migrations/0010_cost_impact_review.sql`
- Persistent migration command: `scripts/migrate_provisioning_cost_review_v044.sh`
- Product/revenue plan: `docs/product/2027-launch-and-revenue-plan.md`
- Founder sales and demo playbook: `docs/product/2027-sales-outreach-and-demo-playbook.md`
- Pilot statement of work: `docs/product/customer-pilot-sow-template.md`
- Shipped/limited capability matrix: `docs/releases/product-capability-matrix-v0.45.0.md`

## Validation note

This bundle was validated with the service suites, Python compilation, script tests and dashboard source-contract checks listed in `BUILD_STATUS-v0.44.0.md` and `BUILD_STATUS-v0.45.0.md`. The final Docker/Terraform/Ruff/TypeScript production build and real PostgreSQL migration must still be executed in the target WSL environment before calling v0.44/v0.45 production-certified.
