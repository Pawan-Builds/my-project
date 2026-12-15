# BYOC Platform v0.13.0 — Architecture Studio & Cost Estimation

This is an **incremental ZIP overlay** for the existing `Startup.v2/startupV2` repository after v0.12.0. Extract it into the existing repository root. It does not replace the project, reset PostgreSQL or remove Docker volumes.

## Included capabilities

- Architecture Studio at `/console/architectures` with workload questionnaire, deterministic architecture options, editable capacity assumptions, save/list/load and immutable version history.
- Feature-specific server-side entitlements for recommendations, architecture builder, versioning and cost estimation.
- Dedicated `architecture_advisor` PostgreSQL database with additive tables and a readiness endpoint.
- Pricing snapshot import with separate operator token, source URL, effective date, canonical SHA-256 checksum, duplicate-import protection and freshness enforcement.
- Estimates use only imported provider/region rates. No sample provider rates are bundled. Missing or stale prices never produce a final monthly total.
- Console navigation grouped into Workspace, Build, Operate and Manage; permanent public Architecture catalogue link; direct Overview shortcuts.

Architecture Studio is a design and estimation tool. It does not provision resources or run Terraform.

## 1. Checkpoint your existing v0.12 project

From your existing WSL project root:

```bash
cd /mnt/c/users/pawan/Downloads/Startup.v2/startupV2
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.13.0"
```

If the repository is not under Git, make a full backup before continuing.

## 2. Overlay the ZIP

Download `byoc-architecture-studio-cost-estimation-patch-v0.13.0.zip` and extract it into the existing repository root:

```bash
unzip -o ~/Downloads/byoc-architecture-studio-cost-estimation-patch-v0.13.0.zip -d .
```

Do not extract into a new empty project directory. Keep your existing `.env`, `.git`, `.venv`, `node_modules`, cloud credentials, databases and volumes.

## 3. Configure local development

Keep existing values and add/verify these entries in your current `.env`:

```dotenv
APP_ENV=development
ARCHITECTURE_AUTO_CREATE_SCHEMA=true
ARCHITECTURE_PRICING_IMPORT_ENABLED=true
ARCHITECTURE_PRICING_IMPORT_TOKEN=<a-new-random-operator-only-token>
PRICING_SNAPSHOT_MAX_AGE_DAYS=30
NEXT_PUBLIC_ADVISOR_API=http://localhost:8002
```

Generate the operator token separately:

```bash
openssl rand -hex 32
```

The `ARCHITECTURE_PRICING_IMPORT_TOKEN` must be distinct from `INTERNAL_SERVICE_KEY`, Keycloak secrets, GitHub secrets and all cloud credentials. Store it only in your ignored `.env` or a secret manager. Do not commit it or put it in browser code.

For production, set `APP_ENV=production`, `ARCHITECTURE_AUTO_CREATE_SCHEMA=false` and `ARCHITECTURE_PRICING_IMPORT_ENABLED=false`. Keep the import endpoint disabled except during a controlled private operator import window. Never expose `/v1/internal/pricing/*` through a public gateway.

## 4. Back up the database and apply the additive migration

Start PostgreSQL:

```bash
docker compose up -d postgres
```

Before a production migration, take a PostgreSQL backup and test its restore. For local development, apply:

```bash
make migrate-architecture-v013
```

This creates the `architecture_advisor` database if it is missing and applies `services/architecture-advisor-service/migrations/0001_architecture_studio.sql`. It creates architecture design/version and pricing snapshot/rate tables. It does not drop or rewrite other service databases.

PostgreSQL init SQL runs only on a newly created volume. The migration script is the supported upgrade path for existing volumes. Never run `docker compose down -v` to apply this patch.

## 5. Run tests and static checks

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt

make test-advisor
make test
python -m compileall -q services/architecture-advisor-service/app services/entitlements-service/app
```

Run dashboard checks:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

The TypeScript syntax check alone is not a substitute for the full Next.js production build.

## 6. Rebuild the affected services

```bash
docker compose config --quiet
docker compose up --build -d architecture-advisor-service entitlements-service dashboard
docker compose ps
```

Inspect logs:

```bash
docker compose logs --tail=150 architecture-advisor-service entitlements-service dashboard
```

Check API health and database readiness:

```bash
curl -fsS http://localhost:8002/health
curl -fsS http://localhost:8002/ready
```

Open:

- Console Overview: `http://localhost:3000/console/overview`
- Architecture Studio: `http://localhost:3000/console/architectures`
- Public architecture catalogue: `http://localhost:3000/#catalogue`
- Architecture Advisor API docs: `http://localhost:8002/docs`

The console header should show four compact groups: **Workspace**, **Build**, **Operate** and **Manage**, plus a persistent **Architecture catalogue** shortcut. On Overview, use **Open Architecture Studio** or **Explore public catalogue**.

## 7. Load a verified pricing snapshot

No AWS/Azure/GCP prices are bundled. Do not import the template's placeholder metadata or guessed sample values. A cost estimate will correctly show `pricing_snapshot_required` until a current source snapshot is imported for the exact provider and region.

Obtain the needed service rates from an official provider price source, peer-review the region, SKU, unit, currency, operating-system/tenancy and effective-date assumptions, then create a JSON file matching `docs/pricing/pricing-snapshot-template.v0.13.json` and the rate-code contract in `docs/pricing/architecture-studio-v0.13.md`.

Import from an operator-controlled workstation/private network:

```bash
export ARCHITECTURE_PRICING_IMPORT_TOKEN='<the exact .env value>'
curl --fail-with-body -X POST http://localhost:8002/v1/internal/pricing/snapshots \
  -H 'Content-Type: application/json' \
  -H "X-Pricing-Import-Token: $ARCHITECTURE_PRICING_IMPORT_TOKEN" \
  --data-binary @pricing-snapshot.json
```

Re-importing the same provider/region/checksum returns the existing snapshot. A current snapshot older than `PRICING_SNAPSHOT_MAX_AGE_DAYS` cannot produce a final estimate. Missing rate rows produce an incomplete estimate with no final total. After a controlled production import, disable the endpoint again and rotate the operator token according to the secret-rotation policy.

## 8. Customer workflow

1. Sign in and select the correct organization/workspace.
2. Open Architecture Studio from Overview or the Build menu.
3. Describe the workload, select provider/region/environment and generate candidate patterns.
4. Compare trade-offs and select a starting pattern.
5. Adjust runtime, replica, CPU, memory, storage, egress and backup assumptions.
6. Save the design; later saves append a new immutable version.
7. Request a cost estimate. Review snapshot source, effective date, line items, missing rates and exclusions.
8. Only after a design is reviewed should it move to separate provisioning workflows. Saving or estimating in Architecture Studio never changes a cloud account.

## Production limitations and release gate

This is a production-oriented implementation milestone, not production certification. Before real customers rely on it, complete full Next.js build and browser E2E checks, migration/restore rehearsal, PostgreSQL concurrency testing, pricing-source ingestion and peer-review automation, additional cost components and uncertainty model, independent authorization/tenant review, audit integration, rate-import monitoring, token rotation, encryption/backup verification and a complete design-to-approved-provisioning test in disposable accounts.

The current estimate only covers the six documented rate components. It is not a guaranteed bill forecast or a provider quote. Azure/GCP pricing snapshots may be imported only when verified provider/region data has been supplied; this patch does not fetch official price feeds automatically.
