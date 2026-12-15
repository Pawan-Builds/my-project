import Link from "next/link";

export default function ConsoleNotFound() {
  return (
    <main className="console-page">
      <section className="console-panel console-route-not-found">
        <div className="console-kicker">CONSOLE ROUTE</div>
        <h1>We couldn't find that console page</h1>
        <p>The link may be from an older dashboard version or the address may contain a typo. Use one of the current console sections below.</p>
        <div className="console-section-link-grid">
          <Link className="console-section-link-card" href="/console/workspace"><span className="console-section-link-title">Workspace</span><span className="console-section-link-description">Projects, overview and environments.</span><span className="console-section-link-action">Open section →</span></Link>
          <Link className="console-section-link-card" href="/console/build"><span className="console-section-link-title">Build</span><span className="console-section-link-description">Architecture, integrations and pipelines.</span><span className="console-section-link-action">Open section →</span></Link>
          <Link className="console-section-link-card" href="/console/operate"><span className="console-section-link-title">Operate</span><span className="console-section-link-description">Deployments, infrastructure and governance.</span><span className="console-section-link-action">Open section →</span></Link>
          <Link className="console-section-link-card" href="/console/manage"><span className="console-section-link-title">Manage</span><span className="console-section-link-description">Audit, usage and workspace settings.</span><span className="console-section-link-action">Open section →</span></Link>
        </div>
        <p><Link href="/console/overview">← Return to workspace overview</Link></p>
      </section>
    </main>
  );
}
