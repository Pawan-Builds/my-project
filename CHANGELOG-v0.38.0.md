# Changelog — v0.38.0

## Added
- Azure Cost Management daily cost exporter authenticated via Azure CLI.
- Google Cloud Billing BigQuery exporter authenticated via Google Cloud CLI Application Default Credentials.
- Shared authenticated CLI uploader for normalized daily AWS/Azure/GCP cost observations.
- Private atomic JSON export files and provider-specific billing integration runbook.
- Azure/GCP FinOps daily-import API contract tests.

## Hardened
- AWS Cost Explorer export now validates completed date ranges, rejects mixed-currency observations and writes exports atomically with POSIX mode `0600` (Windows uses the destination directory ACL).
- Provider API requests use HTTPS-only host allow-lists, short retry bounds, response-size limits and no automatic redirect forwarding.
- GCP SQL table identifiers are strictly validated and all variable values use BigQuery query parameters; bytes billed and result size are capped.
- Importer validates all rows and daily line-item totals before transmitting, overwrites any JSON workspace ID with the explicit `--org-id`, and requires HTTPS for non-local API origins.

## Not included
- Continuous background billing sync, cloud credential storage, final invoice reconciliation, currency conversion, tax accounting, automatic rightsizing or infrastructure remediation.
