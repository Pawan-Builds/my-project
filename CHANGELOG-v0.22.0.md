# BYOC v0.22.0 — Product Surface Completion & Launch Readiness

## Added
- Public `/capabilities` page describing live capabilities, setup prerequisites, limited scope and items not shipped.
- Owner/admin workspace profile editing (display name and URL slug) through an authenticated organization API endpoint.
- Regression coverage for profile persistence, slug uniqueness, unknown fields, empty updates and membership/role isolation.
- Dashboard product-surface validation script, now included in the standard dashboard lint command.
- `make test-release-v022` as a single release gate for backend suites, volume persistence, dashboard routing/product checks, TypeScript type-check and Next.js build.

## Fixed
- Discovery Agents route entitlement mapping now checks `infrastructure_discovery`, matching the actual API feature.
- Public homepage Delivery workflow link now points to the existing section anchor.
- Local pipeline wording consistently identifies simulation as `SIMULATED`; it does not imply an image was built.
- Deployment-agent enrollment messaging clearly requires a public HTTPS control-plane URL for customer-side targets and identifies that a signed standalone installer is not included.

## No database migration
Workspace profile editing updates existing `organizations.name` and `organizations.slug` columns. No schema change or data reset is required.
