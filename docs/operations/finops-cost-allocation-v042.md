# FinOps cost allocation and showback — v0.42.0

## Purpose and safety boundary

The allocation endpoint provides read-only showback from the provider-supplied line items already stored in the FinOps spend ledger. It does not create invoices, move money, change cloud resources, estimate savings, or convert currencies. It is intended to help workspace members understand where imported costs are recorded before they make a separately reviewed infrastructure or financial decision.

Every result is grouped independently by cloud provider and ISO currency. Credits remain negative. No cross-currency totals are calculated. Tag reports use only the exact tag key selected by the caller; missing or blank tag values are grouped as `(untagged)`. No missing tag is guessed from a resource name, service, account, or region.

## API

`GET /v1/finops/allocations`

Required query parameter:

- `org_id`: active organization identifier.

Optional query parameters:

- `start_date`, `end_date`: ISO calendar dates. Defaults to the current reporting month through the FinOps reporting date. The interval must be ordered and cannot exceed 400 days.
- `provider`: `aws`, `azure`, or `gcp`.
- `group_by`: `service` (default), `account`, `region`, or `tag`.
- `tag_key`: required only with `group_by=tag`; 1–64 printable characters, with no surrounding whitespace.

The caller must be a member of the organization, have an active verified subscription, and have the `finops_actual_spend` entitlement. The endpoint uses the same membership/entitlement boundary as the existing spend APIs. It does not require an owner role because it is a read-only report; the access itself is audited.

Example:

```bash
curl --fail-with-body --silent --show-error \
  -H "Authorization: Bearer ${BYOC_ACCESS_TOKEN}" \
  "${BYOC_FINOPS_API_BASE_URL}/v1/finops/allocations?org_id=${FINOPS_ORG_ID}&group_by=tag&tag_key=team&start_date=2026-12-01&end_date=2026-12-31"
```

The response includes groups with `provider`, `currency`, `dimension_value`, and `amount`; counts for observations, line items and observed days; and per-currency reconciliation between imported observation totals and allocated line-item totals. Imports are accepted with up to one cent of line-item reconciliation tolerance, so consumers must inspect `reconciliation_delta` rather than assuming exact equality. The report is served with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

## Limits and errors

`FINOPS_ALLOCATION_MAX_LINE_ITEMS` defaults to `50000` and is clamped to a safe range of 1–100000. The endpoint counts matching line items before aggregation and responds with HTTP 413 when the configured cap is exceeded; it never silently truncates a report. Invalid date windows or grouping/tag combinations return HTTP 422. Missing membership is returned as HTTP 404 to avoid exposing organization existence; missing entitlement returns HTTP 403 (or HTTP 402 for an inactive subscription).

Newly imported resource tag keys are limited to 64 characters and tag values to 256 characters. Tag keys and values cannot contain control characters. For pre-v0.42 records with a longer tag value, the report label is bounded to a 240-character prefix plus a short SHA-256 suffix so that large legacy labels cannot create unbounded responses or merge different values silently.

## Audit evidence

Each successfully completed report writes `spend.allocation_reported` to `finops_audit_events`, including the grouping dimension, selected tag key, provider/date filters, observation count, line-item count, group count and currency count. Raw tag values and individual line-item contents are not copied into the audit event. Failed/over-limit requests do not emit a completed-report audit event.

## Operations

No database migration is required; the feature reads `finops_spend_observations` and `finops_spend_line_items`, and writes to the existing FinOps audit table. Deploy the Architecture Advisor service and dashboard together so the UI controls match the API contract. Configure `FINOPS_ALLOCATION_MAX_LINE_ITEMS` consistently across service replicas. Monitor `spend.allocation_reported` audit volume and HTTP 413 responses; reduce the query date range or provider scope before increasing a cap.

## Acceptance

Run `make test-finops-cost-allocation-v042` for the full FinOps API regression suite, then `make test-release-v042` for the inherited v0.41 release gate plus v0.42 tests, changed-file Ruff checks, compilation, and dashboard source-contract checks. The release gate does not replace a live browser acceptance test or production database/cloud canary.
