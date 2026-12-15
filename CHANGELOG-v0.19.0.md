# Changelog — v0.19.0

## Audit integrity and evidence export

- Added organization-scoped SHA-256 chained audit records and persisted chain heads.
- Routed provisioning API, worker and customer-CI audit writes through a transactional append helper.
- Added integrity verification API with genesis, sequence, predecessor and head checks.
- Added owner/admin-only evidence ZIP export containing JSONL events, manifest and SHA256SUMS.
- Added audit logs dashboard page.
- Corrected five console page component import paths that otherwise resolve outside the dashboard source tree.
- Added PostgreSQL migration 0008 and `migrate-provisioning-v019` / `test-audit-integrity` Make targets.
- Preserved and identified pre-v0.19 records as legacy/un-chained.

## Compatibility and safety

- Additive schema change; no customer cloud resources or Terraform state are modified.
- No new cloud permissions or provider API calls.
- No automatic infrastructure remediation.
- Hash-chain integrity is not a WORM or digital-signature guarantee.
