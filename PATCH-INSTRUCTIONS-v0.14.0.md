# BYOC Platform v0.14.0 — FinOps, Budgets and Cost Optimization

This is an **incremental ZIP overlay** for the tested `Startup.v2/startupV2` v0.13.0 repository. It adds FinOps functionality to the existing Architecture Advisor service and database. It is not a full project archive.

## 1. Back up before applying

From the project root:

```bash
git status --short
git add -A && git commit -m "checkpoint before BYOC v0.14.0"
```

Back up the `architecture_advisor` database and verify the backup can be restored. Do not include `.env`, cloud credentials, SSO cache, secrets or customer cost exports in Git.

## 2. Extract the ZIP

Extract `byoc-finops-budgeting-cost-optimization-patch-v0.14.0.zip` into the **existing repository root**, preserving paths:

```bash
unzip -o ~/Downloads/byoc-finops-budgeting-cost-optimization-patch-v0.14.0.zip -d .
```

The patch does not replace `.env`, PostgreSQL volumes, Keycloak data or unrelated source files.

## 3. Environment configuration

Keep all existing v0.13 environment values. Ensure these values are present in `.env`:

```dotenv
APP_ENV=development
ARCHITECTURE_AUTO_CREATE_SCHEMA=true
ARCHITECTURE_PRICING_IMPORT_ENABLED=true
ARCHITECTURE_PRICING_IMPORT_TOKEN=<your-existing-separate-pricing-import-token>
PRICING_SNAPSHOT_MAX_AGE_DAYS=30

FINOPS_ANOMALY_MULTIPLIER=2.0
FINOPS_FORECAST_MIN_DAYS=7
FINOPS_MAX_IMPORT_AGE_DAYS=400
NEXT_PUBLIC_ADVISOR_API=http://localhost:8002
```

Do not overwrite your existing Keycloak, database, internal service or pricing-import secrets. `FINOPS_*` settings are safe operational thresholds, not cloud credentials.

For production-like deployment set `APP_ENV=production` and `ARCHITECTURE_AUTO_CREATE_SCHEMA=false` after applying the versioned SQL migration. The service validates required tables at startup.

## 4. Install dependencies and migrate

From the repository root:

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
docker compose up -d postgres
make migrate-finops-v014
```

The migration runner first ensures the existing `architecture_advisor` database/schema is at v0.13, then applies `0002_finops.sql`. The SQL is additive and uses `IF NOT EXISTS`; it does not drop existing architecture or pricing data. Do not run `docker compose down -v`.

## 5. Tests

```bash
make test-finops
make test-advisor
make test
python -m compileall -q services/architecture-advisor-service/app scripts/export-aws-cost-explorer.py
```

## 6. Dashboard build and service restart

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..

docker compose config --quiet
docker compose up --build -d architecture-advisor-service entitlements-service dashboard
docker compose ps -a
```

Inspect logs and endpoints:

```bash
docker compose logs --tail=150 architecture-advisor-service entitlements-service dashboard
curl -i http://localhost:8002/health
curl -i http://localhost:8002/ready
```

Open `http://localhost:3000/console/finops` after signing in and selecting the intended workspace. The console also includes a link from Overview and the Operate navigation group.

## 7. Configure AWS Cost Explorer read access (optional)

The FinOps service does not need AWS access keys. The operator-run export helper uses AWS CLI/Identity Center SSO credentials in the local shell.

1. In the dedicated AWS account's IAM Identity Center permission set (or a separate read-only role), attach the policy document `infra/aws/finops-cost-explorer-readonly-policy.json`. It grants only `ce:GetCostAndUsage`.
2. Configure/login to your AWS CLI profile (for example `byoc-admin`). Never use root credentials or create long-lived access keys.
3. Run:

```bash
aws sso login --profile byoc-admin
aws sts get-caller-identity --profile byoc-admin
python scripts/export-aws-cost-explorer.py --profile byoc-admin --days 30 --output byoc-aws-daily-spend.json
```

4. Verify the account ID, date range, currency and report totals. Cost Explorer is queried in `us-east-1`; resource cost rows are grouped by service. The exported file contains cost data, not credentials.
5. Open `/console/finops`, select the correct workspace, and paste the JSON contents into **Import daily actual spend**. The console accepts the JSON array from the helper and sends observations one by one. Repeating the same file is idempotent; corrected reports replace the corresponding observation day.

AWS Cost Explorer data can be delayed or revised. The helper uses daily `UnblendedCost`; that is not necessarily the final payable invoice after tax, credits, discounts and billing adjustments. For organizations with consolidated billing, verify that the active profile and Cost Explorer account scope match the account whose costs you intend to import.

Azure and GCP can import the same normalized JSON observation format, but native billing API exporters are not included in v0.14.

## 8. What this release does and does not do

Implemented: budgets, actual-spend import, reconciliation, threshold signals, a conservative run-rate forecast, anomaly prompts, service concentration recommendations, audit history and an AWS Cost Explorer export helper.

Not included: invoice/payment ledger, FX conversion, automated Azure/GCP billing ingestion, outbound email/SNS/Slack alerts, automated resource rightsizing, automatic cloud-resource mutation or guaranteed savings estimates. Recommendations are review prompts; any actual infrastructure change must continue through the separate provision/approval/apply process.

## 9. File list

See `PATCH-FILES-v0.14.0.txt` for the exact overlay manifest.

See `docs/pricing/finops-v0.14.md` and `PRODUCTION_READINESS.md` for the data contract, forecast semantics, permissions and production validation gates.
