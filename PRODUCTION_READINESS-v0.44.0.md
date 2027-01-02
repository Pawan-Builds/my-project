# Production readiness — v0.44.0

## Scope

FinOps-aware managed-provisioning plan approval. The release adds a tenant-scoped estimate/budget check to an existing reviewed Terraform apply workflow.

## Safeguards

- Customer-declared monthly cost delta is validated as a positive decimal and paired with a three-letter currency.
- The review is only available to organisation owners/admins and is bound to the saved plan digest, target ID/revision, organisation and stack configuration fingerprint.
- A review is immutable per saved plan; altered retries conflict rather than silently changing the record.
- Review evidence is append-only with a separate audit event.
- Internal advisor requests require the shared internal service key. Required preflight fails closed on network, non-200 or invalid response.
- The API rechecks budget at approval, and the worker rechecks immediately before apply. Over-budget status blocks by default.
- Migration 0010 is additive and transactionally creates a constrained review table. A separate explicit-target runner validates the existing provisioning baseline, applies migration 0010 to the chosen persistent PostgreSQL database, verifies the new columns and never drops a database.

## Capability boundaries

- The monthly cost delta is an estimate supplied by the customer/operator. It is not a provider quote, automatic cloud-pricing calculation, invoice forecast or guaranteed saving.
- Budget context depends on imported spend coverage, correct account/region mapping and matching currency.
- `no_budget_configured` is reported explicitly. It is not silently described as within budget; organisational no-budget approval policy must be agreed.
- The control plane does not mutate resources during review. Apply remains a separate owner/admin action and uses the existing execution safety controls.

## Required production acceptance

1. Back up the persistent provisioning database and rehearse restore. Pause provisioning writes, explicitly set `BYOC_PROVISIONING_MIGRATION_DATABASE_URL`, run `make migrate-provisioning-v044`, and verify the new table before deploying the v0.44 API/worker. Then run full `make test-release-v044` from a clean checkout; confirm real PostgreSQL 16 migration 0010 and all prior migrations.
2. Verify owner/admin/developer/viewer permissions, cross-tenant access denial, idempotency conflicts and plan/configuration staleness.
3. Test under-budget, over-budget, no-budget, mismatched currency/account/region, service outage and invalid internal response.
4. Change a budget after review and before apply; prove API and worker rechecks block stale approval.
5. Rotate the internal service key through the production secret manager and verify fail-closed behavior during mismatch.
6. Rehearse backup/restore around migration 0010 and verify audit evidence after restore.
7. Execute real provider staging tests in disposable accounts for only the templates enabled in that environment. Do not turn on arbitrary Terraform/HCL execution.
