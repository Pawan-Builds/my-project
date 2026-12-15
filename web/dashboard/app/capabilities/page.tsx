import Link from "next/link";

const groups = [
  {
    title: "Available in the platform",
    status: "Available",
    items: [
      ["Public architecture catalogue", "Browse generic reference designs without signing in.", "/#catalogue"],
      ["Workspace and project management", "OIDC-authenticated organizations, memberships, persistent workspace selection and project records.", "/console/overview"],
      ["Architecture Advisor and Studio", "Deterministic recommendations, editable architecture records and versioned design workflows; premium APIs remain entitlement-gated.", "/console/architectures"],
      ["Cloud inventory and discovery agents", "Read-only AWS/Azure/GCP discovery plus customer-side Docker, Kubernetes, VM and on-prem metadata collection.", "/console/infrastructure"],
      ["Governance, compliance and audit", "Refresh-only drift assessment, policy findings, acknowledgement, audit integrity verification and bounded evidence exports.", "/console/governance"],
      ["Usage and entitlement ledger", "Idempotent usage events, monthly aggregation, plan entitlement checks and quota preflight.", "/console/billing"],
    ],
  },
  {
    title: "Available with provider or operator setup",
    status: "Configuration required",
    items: [
      ["Cloud provisioning", "Only explicitly supported provider/template combinations. Customer IAM/RBAC, state storage, KMS and provider credentials must be configured before approval and execution.", "/console/provisioning"],
      ["GitHub integration", "Requires a correctly installed GitHub App, webhook secret, organization permissions and repository authorization.", "/console/integrations"],
      ["Real image build and scan", "Requires PIPELINE_EXECUTOR=buildkit, an isolated remote BuildKit endpoint with mTLS, registry access and production KMS. Local simulation is not a build.", "/console/pipelines"],
      ["Customer runtime deployment", "Requires an enrolled customer-side deployment agent, public HTTPS control-plane URL and an approved target/runtime.", "/console/deployments"],
      ["Paid subscriptions", "Requires configured Razorpay credentials or verified NEFT/RTGS bank reconciliation, supplier GST identity and server-side entitlement activation. Browser redirects never activate paid access.", "/pricing"],
      ["FinOps ingestion", "Requires provider billing exports or supported cost APIs, correct account scopes and import permissions.", "/console/finops"],
    ],
  },
  {
    title: "Supported with defined limitations",
    status: "Limited scope",
    items: [
      ["Infrastructure adoption", "Customer-reviewed Terraform import bundles exist for the supported AWS resource types. Azure/GCP import execution and automatic Terraform state execution are not included.", "/console/infrastructure"],
      ["Kubernetes operations", "Customer-side read-only discovery is supported. This does not provide a managed Kubernetes control plane or arbitrary cluster mutation.", "/console/clusters"],
      ["Local pipeline execution", "The local executor validates source/configuration and records SIMULATED runs. It does not build, scan or push an image.", "/console/pipelines"],
      ["Compliance evidence", "Assessment and audit evidence are available, but external WORM storage, independent signatures and a third-party compliance certification are separate controls.", "/console/audit-logs"],
    ],
  },
  {
    title: "Not included in this release",
    status: "Not shipped",
    items: [
      ["Autonomous AI agents and MCP server", "The current Advisor is deterministic. No autonomous AI runtime or customer-scoped MCP server is shipped." , null],
      ["SAML and SCIM self-service", "Identity federation and lifecycle provisioning must be handled by the configured identity provider; BYOC does not expose SAML/SCIM endpoints." , null],
      ["Personal API tokens", "Long-lived user API tokens are deliberately disabled; use OIDC sessions and server-side service credentials." , null],
      ["Helm/OCI and air-gapped control-plane installer", "The supported deployment artifact in this repository is Docker Compose. A supported Helm/OCI upgrade and air-gap channel is not shipped." , null],
      ["Built-in email/Slack alert delivery", "Budget thresholds and findings can be stored, but outbound notification delivery requires a separately configured and verified notification integration." , null],
    ],
  },
];

export default function CapabilitiesPage() {
  return (
    <main className="capability-shell">
      <header className="capability-header">
        <Link href="/" className="capability-brand"><span className="brand-mark">B</span><span>BYOC <small>PLATFORM</small></span></Link>
        <nav><Link href="/#catalogue">Catalogue</Link><Link href="/pricing">Pricing</Link><Link href="/console/overview">Open console →</Link></nav>
      </header>
      <section className="capability-hero">
        <span className="eyebrow">PRODUCT SCOPE & INTEGRATION READINESS</span>
        <h1>Know what is live, what needs setup, and what is not shipped.</h1>
        <p>BYOC is an infrastructure control plane. This matrix describes the current repository capability boundary; a feature may require your cloud account, identity provider, registry, BuildKit service or billing credentials before it can run.</p>
      </section>
      {groups.map((group) => (
        <section className="capability-section" key={group.title}>
          <div className="capability-section-heading"><h2>{group.title}</h2><span>{group.status}</span></div>
          <div className="capability-grid">
            {group.items.map(([title, detail, href]) => (
              <article className="capability-card" key={title}>
                <h3>{title}</h3><p>{detail}</p>
                {href && <Link href={href}>Open feature →</Link>}
              </article>
            ))}
          </div>
        </section>
      ))}
      <section className="capability-disclaimer"><strong>Production note</strong><p>Repository implementation and passing unit tests do not prove that external cloud accounts, payment providers, identity policies, backup systems or customer deployment targets are configured. Complete the operator deployment checklist and staging acceptance tests before enabling customer production workloads.</p></section>
      <footer className="capability-footer"><span>BYOC Platform</span><span>Customer-owned cloud · Approval before execution</span></footer>
    </main>
  );
}
