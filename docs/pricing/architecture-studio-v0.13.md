# Architecture Studio and cost estimation — v0.13.0

## What this milestone does

- Adds the authenticated Architecture Studio at `/console/architectures`.
- Keeps the public architecture catalogue available at `/#catalogue` and adds permanent entry points from the console navigation and Overview page.
- Persists architecture drafts in the Architecture Advisor service's own PostgreSQL database.
- Stores immutable numbered versions and exposes organization-scoped list/detail/version history endpoints.
- Calculates monthly planning estimates only from an imported provider/region pricing snapshot.
- Stores pricing source metadata, effective timestamp and a SHA-256 checksum for each snapshot.
- Does not provision cloud resources, run Terraform or treat an incomplete price catalog as a final total.

## Navigation changes

The console header is grouped into four compact menus:

- Workspace: Overview and Clusters.
- Build: Architecture Studio, public catalogue, Architecture Advisor, Integrations and Pipelines.
- Operate: Deployments, Infrastructure, Provisioning and Agents.
- Manage: Audit logs and Settings.

A persistent **Architecture catalogue** link also opens `/#catalogue`. The Overview page has direct **Open Architecture Studio** and **Explore public catalogue** actions.

## Database and migration

The Architecture Advisor now owns a dedicated `architecture_advisor` PostgreSQL database. Fresh local volumes create it through the PostgreSQL init script. Existing volumes must be upgraded with:

```bash
make migrate-architecture-v013
```

The migration is additive. It creates `architecture_designs`, `architecture_versions`, `pricing_snapshots` and `pricing_rates`; it does not delete or rewrite organization, infrastructure, pipeline, deployment or provisioning data.

Local development may use `ARCHITECTURE_AUTO_CREATE_SCHEMA=true`. Production must first apply the SQL migration and then set `ARCHITECTURE_AUTO_CREATE_SCHEMA=false`.

## Architecture API

All personalized architecture routes require a verified Keycloak bearer token, active organization membership and feature-specific entitlements: `architecture_advisor` for recommendations, `architecture_builder` for saved designs, `architecture_versioning` for new versions and `cost_estimation` for cost estimates. A missing feature is denied by the API even if another architecture feature is enabled.

- `POST /v1/architectures` creates draft version 1.
- `GET /v1/architectures?org_id=...` lists up to 100 drafts for the verified organization.
- `GET /v1/architectures/{id}?org_id=...` returns the current payload and immutable version history.
- `POST /v1/architectures/{id}/versions` appends a new immutable version. The URL organization and payload organization must match. A database uniqueness constraint prevents duplicate version numbers.
- `POST /v1/cost-estimates` calculates from the active price snapshot for the selected provider and region.

Architecture records are always queried with the organization ID as part of the database filter. A client-supplied `org_id` alone is never treated as authorization.

## Pricing snapshots

No fake/default cloud prices are shipped. An estimate is only meaningful when a current rate catalog is imported for the exact provider and region. This release accepts snapshots through an internal operator endpoint:

`POST /v1/internal/pricing/snapshots`

Required operator configuration:

```dotenv
ARCHITECTURE_PRICING_IMPORT_ENABLED=true
ARCHITECTURE_PRICING_IMPORT_TOKEN=<separate-random-operator-token>
PRICING_SNAPSHOT_MAX_AGE_DAYS=30
```

The pricing import token must be separate from `INTERNAL_SERVICE_KEY`, cloud credentials and Keycloak secrets. Use it only from an operator-controlled workstation or private administrative network. Never expose `/v1/internal/*` through a public gateway. For production, keep `ARCHITECTURE_PRICING_IMPORT_ENABLED=false` except during a controlled private import window; disable it again after import and rotate the token on the normal secret rotation schedule.

The snapshot template has an empty `rates` array and is intentionally not importable. The following is a schema illustration only; the placeholder string is not a numeric rate and will be rejected until replaced with a verified numeric value:

```json
{
  "provider": "aws",
  "region": "ap-south-1",
  "currency": "USD",
  "source_name": "Official provider pricing export",
  "source_url": "https://official-provider-pricing-source",
  "effective_at": "2026-12-01T00:00:00Z",
  "rates": [
    {"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"},
    {"service_code": "compute.memory_gb_hour", "unit": "GB-hour", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"},
    {"service_code": "storage.gb_month", "unit": "GB-month", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"},
    {"service_code": "network.egress_gb", "unit": "GB", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"},
    {"service_code": "database.instance_hour", "unit": "instance-hour", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"},
    {"service_code": "backup.gb_month", "unit": "GB-month", "amount": "REPLACE_WITH_VERIFIED_NUMERIC_RATE"}
  ]
}
```

**The placeholder strings above are not valid API values. Never substitute guessed or illustrative rates.** Populate each amount from the official price source and confirm its unit, currency, region, SKU applicability, tenancy/OS assumptions and effective date. A production workflow should automate this export/normalization and peer-review step before importing snapshots.

Import with:

```bash
curl --fail-with-body -X POST http://localhost:8002/v1/internal/pricing/snapshots \
  -H "Content-Type: application/json" \
  -H "X-Pricing-Import-Token: $ARCHITECTURE_PRICING_IMPORT_TOKEN" \
  --data-binary @pricing-snapshot.json
```

The service deactivates the previous active snapshot for the same provider/region and retains its rows for traceability. A partial unique index permits only one active snapshot per provider/region. The API computes a canonical SHA-256 checksum on import. Re-importing the exact same provider/region snapshot returns the existing snapshot instead of creating a duplicate. Snapshots older than `PRICING_SNAPSHOT_MAX_AGE_DAYS` are marked stale and cannot produce a final estimate.

### Rate code contract

| Service code | Unit | Quantity used |
|---|---|---|
| `compute.vcpu_hour` | `vCPU-hour` | vCPU × replicas × monthly hours |
| `compute.memory_gb_hour` | `GB-hour` | Memory GB × replicas × monthly hours |
| `storage.gb_month` | `GB-month` | Storage GB |
| `network.egress_gb` | `GB` | Monthly egress GB |
| `database.instance_hour` | `instance-hour` | Monthly hours when a database is selected |
| `backup.gb_month` | `GB-month` | Backup storage GB |

Every non-zero component required by a design must have a matching rate. Missing rates produce an `incomplete_estimate` with a partial subtotal and no final total. A complete total is produced only when all requested components have matching rates.

The model uses 730 hours per month by default. It currently excludes taxes, support plans, NAT gateways, load balancers, logging/metrics, free tier credits and discounts not explicitly encoded in the imported rates. Estimates are planning aids, not provider quotes or bills.

## Verification

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make migrate-architecture-v013
make test-advisor
make test

cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..

docker compose config --quiet
docker compose up --build -d architecture-advisor-service dashboard
curl -fsS http://localhost:8002/health
curl -fsS http://localhost:8002/ready
```

## Production gate — not a certification

Before real customer use, validate and harden: provider-specific price extraction and peer review; currency conversion if offered; additional resource families (network, load balancers, logging, managed cache/queues, multi-AZ and failover); pricing freshness/coverage monitoring; independent authorization/tenant-isolation tests; DB encryption/backups/restore; rate-import audit and token rotation; and a full design-to-plan-to-approval end-to-end test in disposable accounts. The current estimator only prices the six explicit cost components above and must not be marketed as a complete bill forecast.
