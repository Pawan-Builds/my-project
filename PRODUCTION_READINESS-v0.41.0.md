# Production-readiness boundary — BYOC v0.41.0

## Controls included

- Server-side organization membership check and paid-feature entitlement check.
- Organization ID is always part of the database predicate; data from other organizations is not queried.
- Inclusive date window capped at 400 days.
- Observation count and service-line count caps. Oversized exports fail with HTTP 413 and are not partially returned.
- CSV serialization uses the standard library writer. Untrusted text cells are protected from spreadsheet formula interpretation. Numeric spend amounts are not rewritten.
- Successful export operations are recorded in the existing tenant-scoped audit table.
- Responses are explicitly non-cacheable and use `X-Content-Type-Options: nosniff`.
- Dashboard uses an authenticated fetch and does not embed or expose provider credentials.
- No schema migration.

## Required staging acceptance before production rollout

1. Verify export access with a member of the correct organization, a non-member, and a workspace without the `finops_actual_spend` entitlement.
2. Verify API gateway and CORS permit the authenticated CSV route and do not cache responses.
3. Exercise the maximum export bounds against a production-like database and confirm memory/response limits at the gateway.
4. Verify exported totals against the JSON spend API and the original provider source for AWS, Azure, and GCP.
5. Verify audit retention, access policy, and export visibility for the organization's operators.

Unit tests do not replace these live acceptance steps. No claim is made that a production deployment or real provider billing reconciliation has occurred.
