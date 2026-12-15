# BYOC v0.22.1 — Catalogue contract & customer acceptance

## Fixed

- Updated all public catalogue entries to use only the supported maturity values `reference` and `limited`.
- Added a non-empty `capability_note` to each catalogue entry so reference designs and constrained live workflows cannot be mistaken for fully supported production deployment paths.
- Added catalogue validation at module startup, unique item IDs, category validation and defensive-copy behavior for catalogue reads.
- Added item-detail and immutability tests.
- Corrected the product-surface check so it verifies the real customer-side discovery-agent workflow in Infrastructure instead of expecting it on the separate AI Agents page.
- Replaced the retired static Clusters & Environments mock with a server redirect to the live Infrastructure inventory and discovery workflow.
- Rewrote the AI Agents page to identify the deterministic Advisor and customer-side discovery agents as available, while clearly stating autonomous AI agents and MCP connectivity are not shipped.

## Added

- Read-only customer acceptance runner for service health, OpenAPI route contracts, public pages, catalogue metadata and authenticated customer-facing read APIs.
- Free-customer mode that reports permitted paid-feature denial as `GATED`, not as feature success.
- Paid-customer mode that requires premium read surfaces to return HTTP 200 and a non-Free active/trialing subscription.
- Redacted JSON evidence report output.
- Customer acceptance runbook, feature evidence matrix and CSV evidence template.
- Unit tests for catalogue response validation and Free/paid entitlement classification.

## Compatibility

- No database migration.
- No new external runtime dependency; acceptance probe uses Python standard library.
- Existing URLs are preserved. `/console/clusters` redirects to `/console/infrastructure`.
- Existing public catalogue categories and item IDs are preserved. Catalogue version is incremented to `2026.12.1`.
