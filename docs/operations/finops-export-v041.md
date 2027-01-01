# FinOps CSV export — v0.41.0

## API

`GET /v1/finops/spend/export.csv` accepts:

- `org_id` (required)
- `start_date` and `end_date` (optional; inclusive, ordered, maximum 400 days)
- `provider` (optional: `aws`, `azure`, or `gcp`)

The caller must be a member of the organization and the workspace must have the `finops_actual_spend` entitlement. The endpoint exports only that organization's observations. It includes one CSV record per daily observation and serializes the reconciled service lines into the `line_items_json` column, avoiding row multiplication or loss of daily totals.

## Safety controls

- Default caps: 5,000 daily observations and 50,000 service line items.
- Optional environment overrides: `FINOPS_EXPORT_MAX_OBSERVATIONS` (clamped to 1–5,000) and `FINOPS_EXPORT_MAX_LINE_ITEMS` (clamped to 1–100,000).
- Requests exceeding a cap return HTTP 413; data is never silently truncated.
- Exported text cells that could be interpreted as spreadsheet formulas are prefixed with an apostrophe. Signed numeric spend values remain unchanged.
- Responses use `Cache-Control: no-store`, `Pragma: no-cache` and `X-Content-Type-Options: nosniff`.
- Successful downloads write a `spend.exported` audit event containing the requested range, provider filter, and record counts, without copying exported spend values into the audit log.

## Dashboard

The FinOps console's **Export current period CSV** action downloads the active reporting period using the existing bearer-token flow, including the existing one-time 401 token refresh behavior.

## Validation

Run:

```bash
make test-finops-spend-export-v041
make test-release-v041
```

No database migration is introduced. Production acceptance must still verify the endpoint behind the deployed API gateway, CORS policy, identity provider, and real entitlement service.
