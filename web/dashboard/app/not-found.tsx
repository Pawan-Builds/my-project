import Link from "next/link";

export default function NotFound() {
  return (
    <main className="public-shell">
      <section className="section" style={{ maxWidth: 760, margin: "70px auto", textAlign: "center" }}>
        <div className="eyebrow">BYOC PLATFORM</div>
        <h1>Page not found</h1>
        <p>The address may be outdated or incorrect. Return to the architecture catalogue or open your workspace.</p>
        <div className="hero-actions" style={{ justifyContent: "center" }}>
          <Link className="button primary" href="/">Open catalogue</Link>
          <Link className="button secondary" href="/console/overview">Open console</Link>
        </div>
      </section>
    </main>
  );
}
