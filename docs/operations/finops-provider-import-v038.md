# BYOC v0.38.0 — Customer-controlled cloud billing imports

## Purpose and operating boundary

v0.38 closes the provider-data ingestion gap in the existing FinOps service. It adds customer-run Azure Cost Management and Google Cloud Billing BigQuery exporters, plus one authenticated uploader for the existing tenant-scoped `POST /v1/finops/spend/daily` API. The existing AWS Cost Explorer exporter remains the AWS source.

The collectors run in the customer's environment and use the provider's existing CLI identity. BYOC does not receive, persist, or proxy AWS/Azure/GCP credentials. Only normalized cost observations are sent to the BYOC FinOps API. The uploader uses a Keycloak access token from the user's existing session and requires HTTPS except for explicit localhost development. It refuses HTTP redirects so a bearer token cannot be forwarded to another host.

This is a scheduled/manual import integration, not a continuous background billing sync. A customer or authorized operator must run the export and import steps. Re-importing a date is supported by the existing API: identical content is idempotent; corrected content replaces that day's observation. The uploader validates the full file before sending any observation; each exporter and the importer enforce a maximum of 400 daily observations per file. The API imports observations individually. If a later observation fails, earlier records may already be committed; rerun the same file after correcting the issue. Identical rows are not duplicated.

## Provider sources and measurement semantics

| Provider | Collector | Source metric / grouping | Identity used |
|---|---|---|---|
| AWS | `scripts/export-aws-cost-explorer.py` | Cost Explorer `UnblendedCost`, daily by service | AWS 12-digit account ID, verified through STS |
| Azure | `scripts/export-azure-cost-management-v038.py` | Cost Management `PreTaxCost`, daily by service and resource location | Subscription UUID from Azure CLI account context |
| Google Cloud | `scripts/export-gcp-billing-bigquery-v038.py` | Standard/detailed BigQuery export, daily `cost + credits`, by billed project, service, region and cost type | Billed project ID; unallocated rows use the billing export host project ID and are tagged `allocation_status=unallocated` |

These metrics are not interchangeable invoice totals. AWS UnblendedCost, Azure PreTaxCost and Google Cloud net cost have different provider semantics and may be updated after initial publication. BYOC preserves provider, source name, currency, account scope and line-item tags. It does not silently convert currencies. Reconcile reports with the provider's invoice/billing view before using them for accounting or tax reporting.

The current daily ledger supports one currency for a given provider/account/region/date. Collectors reject a source response that returns more than one currency for that same daily scope rather than silently combining unlike currencies. Choose the correct Azure subscription and GCP billing account/table before export.

## Prerequisites and least-privilege access

### AWS

Use the existing AWS Cost Explorer export helper and a dedicated IAM Identity Center profile or read-only role with only `ce:GetCostAndUsage`. The policy is in `infra/aws/finops-cost-explorer-readonly-policy.json`. Do not use root credentials or long-lived access keys.

```bash
aws sso login --profile byoc-admin
python scripts/export-aws-cost-explorer.py --profile byoc-admin --days 30 --output byoc-aws-daily-spend.json
```

### Azure

Install Azure CLI and sign in using the customer's approved interactive, federated or workload identity flow. Grant the identity the built-in **Cost Management Reader** role at the subscription scope (or a narrower supported scope with the required query permission). Do not grant Contributor/Owner merely to read cost data.

```bash
az login
python scripts/export-azure-cost-management-v038.py \
  --subscription-id "$AZURE_SUBSCRIPTION_ID" --days 30 \
  --output byoc-azure-daily-spend.json
```

The script verifies that Azure CLI's selected subscription matches the requested UUID, obtains a short-lived Management API token in memory, calls the Cost Management Query API over HTTPS, validates pagination URLs remain on `management.azure.com` and within the selected subscription, and writes the export atomically. On POSIX systems, the file is mode `0600`; on Windows, the file inherits the destination directory ACL, which must be restricted to the customer operator.

### Google Cloud

Enable Standard or Detailed Cloud Billing export to BigQuery. Install Google Cloud CLI and configure Application Default Credentials. Grant the identity the minimum access needed to create BigQuery query jobs in the billing export project (for example, BigQuery Job User at the project scope) and read the export dataset/table (for example, BigQuery Data Viewer at the dataset scope). Avoid downloading service-account keys.

```bash
gcloud auth application-default login
python scripts/export-gcp-billing-bigquery-v038.py \
  --billing-project-id "$GCP_BILLING_PROJECT_ID" \
  --table "$GCP_BILLING_TABLE" \
  --billing-account-id "$GCP_BILLING_ACCOUNT_ID" \
  --days 30 --output byoc-gcp-daily-spend.json
```

`--table` must be a fully qualified `project.dataset.table`, and its project must equal `--billing-project-id`. The query uses named parameters for billing account and date bounds, limits bytes billed (default 10 GiB), caps the result size, and includes credit amounts in net cost. Usage is grouped by actual billed project, usage region, service and cost type to retain allocation evidence. The `account_id` for allocated rows is the billed project ID. Rows without a billed project use the billing export host project as the account key and explicitly carry `allocation_status=unallocated` so they are not presented as a known project allocation.

## Authenticated upload to the BYOC workspace

The authenticated user's token and organization membership are checked by the existing FinOps API. The API also checks active FinOps entitlement and role permissions. Do not paste a service-account key, cloud access token, or other provider secret into the FinOps dashboard or into cost tags.

First validate a generated file without making a request:

```bash
python scripts/import-finops-spend-v038.py \
  --input byoc-azure-daily-spend.json --org-id "$BYOC_ORG_ID" \
  --api-base-url "https://api.example.com" --dry-run
```

Then supply a current Keycloak access token through the environment (not the command line or shell history) and import:

```bash
read -rsp 'BYOC access token: ' BYOC_FINOPS_API_TOKEN; echo
export BYOC_FINOPS_API_TOKEN
python scripts/import-finops-spend-v038.py \
  --input byoc-azure-daily-spend.json --org-id "$BYOC_ORG_ID" \
  --api-base-url "https://api.example.com"
unset BYOC_FINOPS_API_TOKEN
```

Use the matching filename for AWS or GCP exports. For local-only testing, `http://localhost` / `http://127.0.0.1` is permitted; all non-local API origins must use HTTPS. The uploader rejects redirects, limits input to 20 MiB and 400 observations, verifies provider account IDs, dates, currencies, duplicate daily keys, line-item uniqueness and daily total reconciliation before the first upload. It retries transient network/429/5xx responses with bounded backoff. It never prints the bearer token.

The API endpoint applies the signed-in user's organization scope; a workspace ID in the input file is ignored and replaced by `--org-id`. The importer requires an active `finops_actual_spend` entitlement and a role permitted to import actuals. The API remains the final authority for membership, entitlement, retention and database uniqueness.

## Operating cadence and retention

Run collectors on a customer-controlled schedule after provider data has had time to settle. Re-import an overlapping date window to apply provider revisions; the API will replace corrected daily content. Keep the JSON exports access-restricted because they contain customer financial information. Delete local copies according to the customer's retention policy after successful upload and reconciliation. Do not upload cost exports to public issue trackers or CI artifacts.

## Acceptance required before broad production enablement

The automated tests in this release exercise parsing, parameterization, normalization, tenant-safe uploader payload construction, currency collision handling, URL allow-lists and reconciliation using fixtures; they do not access real cloud accounts. Before enabling the connector for a customer, verify each source with a read-only identity and reconcile at least one completed billing period against the provider console/invoice:

1. AWS: confirm the intended account, `UnblendedCost` metric, credits/refunds and currency.
2. Azure: confirm subscription, Cost Management Reader access, `PreTaxCost` semantics, resource locations and currency.
3. Google Cloud: confirm export table schema, billing account, billing project, BigQuery query cost cap, credits, cost types, billed-project allocation and currency.
4. BYOC: verify workspace selection, active entitlement, import role, daily checksum/idempotency, corrected-day replacement, budget signals and audit records in a staging workspace.
5. Verify API TLS, reverse-proxy request size limits, Keycloak issuer/audience/signature validation and access-token expiry/refresh behavior in the deployed environment.

This release does not implement automatic resource optimization, automatic cloud budget creation, invoice reconciliation, FX conversion, tax/accounting certification, email/Slack delivery or scheduled cloud credential storage. Optimization remains recommendation-only; any infrastructure change must use the existing reviewed plan, hash-bound approval and apply workflow.
