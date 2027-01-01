# BYOC v0.41.0 — Audited FinOps CSV exports

- Added a tenant-scoped, entitlement-checked CSV export API for daily cloud spend.
- Bounded exports by observation count, line-item count, and a maximum 400-day inclusive range; oversized exports fail explicitly rather than truncating.
- Preserved daily totals with service line items embedded as JSON in each CSV row.
- Protected untrusted textual cells against spreadsheet formula injection while preserving numeric credits and debits.
- Added no-store response headers and a `spend.exported` audit event.
- Added an authenticated dashboard action to download the current reporting period.
- Hardened the v0.40 calendar-boundary test fixtures to remain valid across future dates.
- No database migration or cloud credential changes.
