# BYOC v0.22.0 — Product surface completion matrix

This matrix describes the shipped repository surface. "Available" means the code and API path exist; production use still requires deployment-specific configuration and staging validation.

## Available in the platform

- Public reference architecture catalogue.
- OIDC account, organization, membership, persistent workspace preference and project management.
- Owner/admin workspace display-name and URL-slug editing.
- Deterministic Architecture Advisor and Architecture Studio workflows.
- Read-only AWS/Azure/GCP cloud discovery and customer-side Docker, Kubernetes, VM and on-premises discovery agents.
- Selected provider-specific provisioning templates with customer-owned state, approval and verification boundaries.
- Read-only governance drift assessments, compliance findings and acknowledgement workflows.
- Audit hash-chain verification and bounded evidence exports.
- Usage event ledger, idempotent ingestion, aggregation, entitlement and quota preflight APIs.

## Requires operator or customer configuration

- Cloud discovery and provisioning require correct IAM/RBAC roles, account scopes, credentials/identity federation, KMS and customer-owned state stores.
- GitHub workflows require a registered GitHub App, webhook secret and repository authorization.
- Real image build/scan/push requires `PIPELINE_EXECUTOR=buildkit`, an isolated remote BuildKit endpoint with mutual TLS, a registry connection and production KMS-backed secret encryption. Local simulation is not a real build.
- Customer runtime deployment requires an enrolled customer-side agent and a public HTTPS control-plane URL reachable from the target.
- Paid subscriptions require configured Stripe products and allowlisted Price IDs, signed webhook verification and entitlement reconciliation.
- FinOps ingestion requires provider billing exports or supported APIs and permissions.

## Limited scope

- Infrastructure adoption/import bundles are supported only for the AWS resource types explicitly implemented by the adoption API; Azure/GCP import execution and automatic state execution are not shipped.
- Kubernetes support provides customer-side, read-only inventory; it is not a managed Kubernetes control plane and does not expose arbitrary cluster mutation.
- Local pipeline simulation validates source/configuration and records `SIMULATED`; it does not build, scan or publish an image.
- Audit hash chaining detects tampering relative to stored hashes and chain heads; independent WORM storage, external signatures and third-party certification are separate controls.

## Not shipped in v0.22.0

- Autonomous AI agents and customer-scoped MCP server. The Advisor remains deterministic.
- BYOC self-service SAML federation and SCIM lifecycle provisioning.
- Long-lived personal API tokens.
- Supported Helm/OCI control-plane installer and air-gapped update channel.
- Built-in outbound email/Slack notification delivery.
- Signed standalone customer-agent installer. Current install path uses the version-controlled source package and documented runtime tools.

## Release validation

Run the complete release gate from the repository root:

```bash
make test-release-v022
```

That target runs all service test suites, volume-persistence tests, dashboard route/product-surface checks, TypeScript type-check and the Next.js production build. The target must pass in the actual release environment before declaring the product release candidate ready.
