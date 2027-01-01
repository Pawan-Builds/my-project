# BYOC v0.42.0 — FinOps cost allocation and showback

- Added read-only FinOps showback grouped by cloud service, account/subscription/project, region, or an exact resource tag key.
- Kept amounts separated by provider and currency; negative credits are preserved and no FX conversion is implied.
- Added explicit untagged grouping and per-currency reconciliation between imported observation totals and allocated line items.
- Enforced organization membership, active subscription and `finops_actual_spend` entitlement.
- Added date and tag validation, a configurable line-item cap with HTTP 413 on overflow, no-store response headers and access audit records.
- Added an interactive allocation report section to the FinOps console and source-contract validation.
- Added operations documentation and `make test-release-v042`; no schema migration required.
