# BYOC v0.41.0 build status — audited FinOps CSV export

## Implemented

- Added `/v1/finops/spend/export.csv` with organization membership and `finops_actual_spend` entitlement enforcement.
- Added inclusive date filtering (maximum 400 days), optional cloud provider filtering, deterministic ordering, and explicit observation/line-item caps.
- Exports preserve daily spend totals and include service line items as a JSON column.
- CSV text formula prefixes are neutralized; numeric credits/debits remain unchanged.
- Successful exports are audited without storing exported financial values in the audit record.
- Responses are marked non-cacheable and use `nosniff`.
- Added authenticated dashboard CSV download for the active reporting period.
- Added tests for successful export, CSV content, spreadsheet formula injection, audit records, tenant isolation, entitlement enforcement, invalid date windows, and size limits.

## No migration

This feature uses the existing FinOps spend observations, line items, and audit tables. No schema change is required.

## Validation commands

```bash
make test-finops-spend-export-v041
make test-release-v041
```

The authoring environment validates unit/integration tests and static dashboard checks. It does not attest to production gateway routing, live identity/entitlement integration, or real multi-tenant staging acceptance.
