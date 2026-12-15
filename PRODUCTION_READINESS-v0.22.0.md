# v0.22.0 production readiness assessment

## Delivered by this patch

- Workspace name and slug updates are exposed through an authenticated PATCH endpoint and limited to owner/admin members.
- Slugs are normalized, syntax-checked and protected by the existing unique database constraint; uniqueness conflicts return HTTP 409.
- Empty updates and unknown request fields are rejected.
- Workspace profile edits persist in existing organization columns; no database migration is introduced.
- Discovery Agents now uses the infrastructure-discovery entitlement key rather than the unrelated AI troubleshooting flag.
- The public homepage Delivery workflow anchor is corrected.
- A public capability matrix and regression checks make the current product boundary explicit.
- User-facing pipeline copy clearly distinguishes simulation from a real image build.

## Product surfaces and completion boundaries

See `docs/releases/product-surface-matrix-v0.22.0.md` and the public `/capabilities` page.

The main dashboard surfaces now contain implemented workflows rather than generic planned/coming-soon placeholders: workspace/project management, architecture advisor/studio, cloud inventory, customer-side discovery agents, infrastructure connection/adoption workflows, governance, compliance, audit evidence, usage/billing and FinOps. Some workflows remain limited or require external configuration as documented in the matrix.

## Not certified by this patch

This release does not ship an autonomous AI/MCP runtime, SAML/SCIM self-service, personal API tokens, a signed standalone customer-agent installer, a Helm/OCI or air-gapped installer, or built-in email/Slack notification delivery. It does not convert local pipeline simulation into production builds. Real builds still require a separately operated isolated BuildKit/mTLS endpoint, registry and KMS configuration.

Live cloud credentials, IAM/RBAC, customer-owned Terraform state, Stripe products/Price IDs and webhook endpoints, public HTTPS control-plane routing, identity-provider MFA, backups/restore and operational monitoring remain deployment/customer prerequisites.

## Promotion criteria

1. `npm ci` succeeds from the lockfile.
2. `make test-release-v022` completes with no failures.
3. PostgreSQL organization API profile-update tests pass against the deployed database engine.
4. Docker images build and the health/readiness endpoints remain healthy after restart.
5. Browser E2E validates workspace persistence, profile editing, navigation, entitlement gating and all primary route loads.
6. Customer-sandbox tests verify each enabled provider/template and agent target; unsupported combinations remain disabled.
7. BuildKit, registry scanning/publishing, signed artifact distribution and Stripe test/live webhook workflows are verified before enabling those production paths.
8. Backup/restore, tenant isolation, incident response, monitoring and security review are approved.

This patch is a product-surface completion and engineering hardening release. It is not a declaration that every external integration is configured or that the startup is certified for unrestricted public production workloads.
