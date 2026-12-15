import Link from "next/link";

export default function AgentsPage() {
  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">AI & AUTOMATION</div>
          <h1>AI agents & automation</h1>
          <p>
            See which automation workflows are operational today and which require a separate runtime.
          </p>
        </div>
        <span className="console-status pending">Autonomous AI runtime not shipped</span>
      </div>

      <section className="console-callout">
        <div className="console-callout-icon">✓</div>
        <div>
          <strong>Available today: deterministic Architecture Advisor</strong>
          <p>
            The Architecture Advisor produces rule-based architecture recommendations and validates
            customer edits. It is not an autonomous AI agent and does not execute cloud changes.
          </p>
          <Link href="/#advisor" className="console-text-link">Open Architecture Advisor →</Link>
        </div>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div>
            <h2>Customer-side discovery agents</h2>
            <p>
              The operational discovery-agent workflow is managed with cloud connections, read-only
              inventory, enrollment tokens and discovery history.
            </p>
          </div>
          <span className="console-status success">Available with customer setup</span>
        </div>
        <p className="console-body-copy">
          Agents use customer-approved, read-only permissions. Enrollment tokens are single-use and
          displayed once. An enrolled agent reports inventory; it does not receive arbitrary
          infrastructure-mutation authority.
        </p>
        <Link href="/console/infrastructure" className="console-button primary link-button">
          Manage discovery agents and inventory
        </Link>
      </section>

      <section className="console-content-grid">
        <article className="console-panel">
          <div className="console-panel-heading">
            <div>
              <h2>Autonomous troubleshooting and remediation</h2>
              <p>Not included in this release.</p>
            </div>
            <span className="console-status neutral">Not shipped</span>
          </div>
          <p className="console-body-copy">
            Automated log diagnosis, AI-generated remediation and autonomous production actions are
            not enabled. Existing governance findings and manual approval workflows remain available
            in their respective product areas.
          </p>
          <Link href="/console/governance" className="console-text-link">Review governance findings →</Link>
        </article>
        <article className="console-panel">
          <div className="console-panel-heading">
            <div>
              <h2>Model Context Protocol connectivity</h2>
              <p>Not included in this release.</p>
            </div>
            <span className="console-status neutral">Not shipped</span>
          </div>
          <p className="console-body-copy">
            A customer-scoped MCP server, external tool authorization and AI-agent sessions are not
            provided. No MCP endpoint or autonomous tool execution is advertised as operational.
          </p>
        </article>
      </section>
    </main>
  );
}
