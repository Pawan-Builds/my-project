# BYOC v0.22.1 — Product surface and evidence matrix

This matrix describes the product surface after v0.22.1. An API route or rendered page is not, by itself, proof of a production-ready integration.

## Available in code; staging evidence required

- Public reference architecture catalogue. Each entry is labelled `reference` or `limited` and includes a capability note.
- OIDC accounts, organizations, memberships, persistent workspace preference and projects.
- Owner/admin workspace profile editing.
- Deterministic Architecture Advisor and Architecture Studio workflows.
- Cloud account connections, read-only AWS/Azure/GCP discovery and customer-side Docker/Kubernetes/VM/on-premises discovery-agent enrollment.
- Supported provider-specific provisioning templates with customer-owned state, approval and verification boundaries.
- Governance drift assessments, compliance findings, monitor history and acknowledgement workflows.
- Audit hash-chain verification and bounded evidence exports.
- Usage event ledger, idempotent ingestion, aggregation, entitlement and quota preflight APIs.
- FinOps data workflows, subject to provider export/API configuration.
- Customer deployment agent and deployment job lifecycle, subject to public HTTPS routing and customer enrollment.

The legacy `/console/clusters` route now redirects to `/console/infrastructure`, which is the single live inventory/discovery workflow. The AI Agents page distinguishes the deterministic Advisor and customer-side discovery agents from the autonomous AI/MCP runtime, which is not shipped.

## Requires operator/customer configuration

- Cloud discovery/provisioning: least-privilege IAM/RBAC, account scope, identity federation, KMS and customer-owned state stores.
- GitHub: registered GitHub App, webhook secret and repository authorization.
- Real image build/scan/push: isolated remote BuildKit with mTLS, registry connection and production KMS-backed secret encryption. Local simulation is not a build.
- Customer runtime deployment: enrolled customer agent and publicly reachable HTTPS control-plane URL.
- Paid plans (updated by v0.23.0): Razorpay API/webhook credentials, verified NEFT/RTGS beneficiary, billing reconciliation operator and legal/GST seller configuration. Razorpay uses captured-payment verification; bank transfers require operator reconciliation.
- FinOps: provider billing exports or supported APIs.

## Limited scope / not shipped

- Infrastructure adoption/import is limited to AWS resource types explicitly implemented by the adoption API; Azure/GCP import execution and automatic state mutation are not shipped.
- Kubernetes support is customer-side read-only inventory; there is no BYOC-managed Kubernetes control plane or Helm release execution.
- Audit hash chaining is tamper-evident relative to stored hashes/chain head; it is not independent WORM storage or third-party certification.
- Autonomous AI agents and customer-scoped MCP server are not shipped; the Advisor is deterministic.
- SAML/SCIM self-service, personal API tokens, Helm/OCI and air-gapped installer, built-in email/Slack delivery and signed standalone customer-agent installer are not shipped.

## Required evidence

Use `docs/operations/customer-acceptance-v0.22.1.md` plus the v0.23.0 billing addendum. Run the version-appropriate release gate, platform preflight, Free/paid customer checks, Razorpay test-mode and bank reconciliation acceptance, and all capability-specific staging tests. Record evidence in `docs/operations/customer-acceptance-evidence-template.csv`. Do not mark a capability as passed solely because a page renders, a route exists, a unit test passes or a simulated pipeline completes.
