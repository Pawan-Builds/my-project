# Apply BYOC v0.42.0 — FinOps cost allocation and showback

This is an incremental source overlay for a checkout that has successfully applied and validated v0.41.0. It adds read-only cost allocation reports to the existing FinOps ledger and console. It does not include customer data, credentials, `.env` secrets, virtual environments, node_modules, Terraform state, or Docker volumes.

## 1. Back up the v0.41 checkout

```bash
cd /mnt/d/startup.v2/startupv2
git status --short
git add -A
git commit -m "checkpoint before BYOC v0.42.0"
```

## 2. Extract the ZIP at the repository root

```bash
unzip -o byoc-v0.42.0-finops-cost-allocation.zip -d .
```

Review `PATCH-FILES-v0.42.0.txt` first when you have local changes to an included file.

## 3. Run focused tests

```bash
source .venv/bin/activate
make test-finops-cost-allocation-v042
```

## 4. Run the complete inherited release gate

```bash
make test-release-v042
```

The v0.42 target inherits `test-release-v041` and adds the full FinOps regression suite, Ruff checks for the changed API/schema/tests, Python compilation, and dashboard route/product/interactivity checks. The inherited v0.41 release gate includes the broader service tests, dashboard production build, Terraform validation and Docker Compose build shown in your successful v0.41 log.

## Feature and behavior

The FinOps page now supports service, account, region and resource-tag showback. API: `GET /v1/finops/allocations`. Reports use line-item actuals only; group by provider and currency; preserve negative credits; show missing tag assignments as `(untagged)`; return observation-vs-line-item reconciliation; enforce organization membership and `finops_actual_spend`; apply a bounded line-item limit; disable HTTP caching; and audit every successful report. There is no database migration.

Default cap: `FINOPS_ALLOCATION_MAX_LINE_ITEMS=50000`. Set this consistently across Architecture Advisor replicas. See `docs/operations/finops-cost-allocation-v042.md` for the contract, limits and operating guidance.
