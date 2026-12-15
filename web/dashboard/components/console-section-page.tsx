import Link from "next/link";
import { notFound } from "next/navigation";
import { getConsoleNavigationGroup } from "../lib/console-navigation";

export function ConsoleSectionPage({ sectionId }: { sectionId: string }) {
  const section = getConsoleNavigationGroup(sectionId);
  if (!section) notFound();

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">BYOC CONSOLE · {section.label.toUpperCase()}</div>
          <h1>{section.label}</h1>
          <p>{section.description}</p>
        </div>
        <span className="console-status neutral">Section overview</span>
      </div>
      <section className="console-section-card console-section-landing" aria-label={`${section.label} pages`}>
        <div className="console-panel-heading">
          <div>
            <h2>{section.label} pages</h2>
            <p>Choose a destination. Each card opens its corresponding workspace page.</p>
          </div>
          <span className="console-count-pill">{section.items.length} pages</span>
        </div>
        <div className="console-section-link-grid">
          {section.items.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="console-section-link-card"
            >
              <span className="console-section-link-title">{item.label}</span>
              <span className="console-section-link-description">{item.description}</span>
              <span className="console-section-link-action">Open page <span aria-hidden="true">→</span></span>
            </Link>
          ))}
        </div>
      </section>
      <div className="console-section-back"><Link href="/console/overview">← Back to workspace overview</Link></div>
    </main>
  );
}
