"use client";

import { FormEvent, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useAuth } from "../components/auth-provider";

const CATALOG_API = process.env.NEXT_PUBLIC_CATALOG_API ?? "http://localhost:8001";
const ENTITLEMENTS_API = process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003";
const ADVISOR_API = process.env.NEXT_PUBLIC_ADVISOR_API ?? "http://localhost:8002";
const ORGANIZATIONS_API = process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004";

type CatalogItem = {
  id: string;
  name: string;
  category: "build" | "identify" | "adapt";
  summary: string;
  runtime: string;
  providers: string[];
  maturity: string;
  capability_note?: string;
  best_for: string[];
  tradeoffs: string[];
};

type Organization = { id: string; name: string; slug: string; role: string; plan_name: string; trial_status: string };

type ArchitectureOption = {
  id: string;
  runtime: string;
  title: string;
  fit: string;
  provider_service: string;
  why: string[];
  tradeoffs: string[];
  cost_estimate: { status: string; message: string };
};

type Recommendation = {
  recommendation_id: string;
  options: ArchitectureOption[];
  disclaimer: string;
};

const categories = [
  { id: "build", title: "Build new", subtitle: "Choose a tested starting architecture.", icon: "＋" },
  { id: "identify", title: "Identify existing", subtitle: "Start with read-only discovery and inventory.", icon: "⌕" },
  { id: "adapt", title: "Adapt existing", subtitle: "Plan gradual adoption of resources you already run.", icon: "↗" },
] as const;

export default function Home() {
  const { ready: authReady, authenticated, subject, username, email, error: authError, login, register, logout, getAccessToken } = useAuth();
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [activeOrgId, setActiveOrgId] = useState("");
  const [organizationName, setOrganizationName] = useState("My organization");
  const [organizationBusy, setOrganizationBusy] = useState(false);
  const [organizationError, setOrganizationError] = useState("");
  const [workspaceRecoveryRequired, setWorkspaceRecoveryRequired] = useState(false);
  const [workspacePlan, setWorkspacePlan] = useState<string>("Free");
  const [category, setCategory] = useState<"all" | "build" | "identify" | "adapt">("all");
  const [catalog, setCatalog] = useState<CatalogItem[]>([]);
  const [catalogError, setCatalogError] = useState("");
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [projectName, setProjectName] = useState("My SaaS application");
  const [description, setDescription] = useState("");
  const [provider, setProvider] = useState("aws");
  const [region, setRegion] = useState("ap-south-1");
  const [users, setUsers] = useState("1000");
  const [database, setDatabase] = useState("postgresql");
  const [runtime, setRuntime] = useState("managed-containers");
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null);
  const [selectedOption, setSelectedOption] = useState<ArchitectureOption | null>(null);
  const [customized, setCustomized] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function loadCatalog() {
      setLoadingCatalog(true);
      setCatalogError("");
      try {
        const response = await fetch(`${CATALOG_API}/v1/catalog?category=${category}`, { cache: "no-store" });
        if (!response.ok) throw new Error(`Catalogue request failed (${response.status})`);
        const body = await response.json();
        if (!cancelled) setCatalog(body.items ?? []);
      } catch (error) {
        if (!cancelled) setCatalogError(error instanceof Error ? error.message : "Could not load catalogue");
      } finally {
        if (!cancelled) setLoadingCatalog(false);
      }
    }
    void loadCatalog();
    return () => { cancelled = true; };
  }, [category]);

  useEffect(() => {
    let cancelled = false;
    async function loadOrganizations() {
      setOrganizationError("");
      if (!authReady || !authenticated) {
        setOrganizations([]);
        setActiveOrgId("");
        setWorkspaceRecoveryRequired(false);
        return;
      }
      try {
        const token = await getAccessToken();
        if (!token) return;
        const response = await fetch(`${ORGANIZATIONS_API}/v1/organizations`, {
          headers: { Authorization: `Bearer ${token}` },
          cache: "no-store",
        });
        if (!response.ok) throw new Error(`Could not load organizations (${response.status})`);
        const body = await response.json();
        if (!cancelled) {
          const items: Organization[] = Array.isArray(body.items) ? body.items : [];
          setOrganizations(items);
          const savedId = subject ? window.localStorage.getItem(`byoc.active-workspace:${subject}`) : null;
          const missingRememberedWorkspace = Boolean(savedId && items.length === 0);
          setWorkspaceRecoveryRequired(missingRememberedWorkspace);
          if (missingRememberedWorkspace) {
            setOrganizationError("This browser remembers a workspace for this account, but the server returned no memberships. We paused workspace creation to avoid duplicates. Retry the workspace lookup and run 'make diagnose-workspace-persistence' from the project root.");
          }
          const preferredId = typeof body.default_organization_id === "string" ? body.default_organization_id : "";
          const nextId = (savedId && items.some((item) => item.id === savedId) ? savedId : "")
            || (preferredId && items.some((item) => item.id === preferredId) ? preferredId : "")
            || items[0]?.id || "";
          setActiveOrgId(nextId);
        }
      } catch (error) {
        if (!cancelled) setOrganizationError(error instanceof Error ? error.message : "Could not load organizations");
      }
    }
    void loadOrganizations();
    return () => { cancelled = true; };
  }, [authReady, authenticated, subject, getAccessToken]);

  useEffect(() => {
    if (!authenticated || !subject || !activeOrgId || !organizations.some((org) => org.id === activeOrgId)) return;
    window.localStorage.setItem(`byoc.active-workspace:${subject}`, activeOrgId);
    let cancelled = false;
    void (async () => {
      const token = await getAccessToken();
      if (!token || cancelled) return;
      await fetch(`${ORGANIZATIONS_API}/v1/me/workspace`, {
        method: "PUT", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ organization_id: activeOrgId }), cache: "no-store",
      }).catch(() => undefined);
    })();
    return () => { cancelled = true; };
  }, [authenticated, subject, activeOrgId, organizations, getAccessToken]);

  useEffect(() => {
    if (!activeOrgId || !authenticated) { setWorkspacePlan("Free"); return; }
    let cancelled = false;
    void (async () => {
      const token = await getAccessToken();
      if (!token) return;
      const response = await fetch(`${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/usage`, {
        headers: { Authorization: `Bearer ${token}` }, cache: "no-store",
      });
      if (!response.ok) return;
      const body = await response.json();
      if (!cancelled) setWorkspacePlan(body.entitlement?.plan ?? body.plan ?? "Free");
    })().catch(() => undefined);
    return () => { cancelled = true; };
  }, [authenticated, activeOrgId, getAccessToken]);

  const countLabel = useMemo(() => `${catalog.length} catalogue patterns`, [catalog.length]);

  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOrganizationBusy(true);
    setOrganizationError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("Your session is no longer valid. Please sign in again.");
      const response = await fetch(`${ORGANIZATIONS_API}/v1/organizations`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ name: organizationName, plan_name: "Free" }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Organization creation failed (${response.status})`);
      const created: Organization = body;
      setOrganizations((items) => [...items, created]);
      setActiveOrgId(created.id);
      if (subject) window.localStorage.setItem(`byoc.active-workspace:${subject}`, created.id);
      setWorkspacePlan("Free");
      setOrganizationError(body.notice ?? "Free workspace created. Browse the platform and upgrade when you need premium features.");
    } catch (error) {
      setOrganizationError(error instanceof Error ? error.message : "Could not create organization");
    } finally {
      setOrganizationBusy(false);
    }
  }

  async function requestRecommendations(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    setRecommendation(null);
    setSelectedOption(null);
    setCustomized(null);
    try {
      if (!activeOrgId) throw new Error("Create or select an organization first.");
      const token = await getAccessToken();
      if (!token) throw new Error("Please sign in again to continue.");
      const response = await fetch(`${ADVISOR_API}/v1/recommendations`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          org_id: activeOrgId,
          project_name: projectName,
          application_description: description,
          cloud_provider: provider,
          region,
          environment: "production",
          expected_monthly_users: Number(users),
          database,
          needs_high_availability: false,
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Advisor request failed (${response.status})`);
      setRecommendation(body);
      setMessage("Recommendations generated. These are design drafts only; no cloud resources have been changed.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not generate recommendations");
    } finally {
      setBusy(false);
    }
  }

  async function customizeArchitecture(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setCustomized(null);
    setMessage("");
    try {
      if (!activeOrgId) throw new Error("Create or select an organization first.");
      const token = await getAccessToken();
      if (!token) throw new Error("Please sign in again to continue.");
      const response = await fetch(`${ADVISOR_API}/v1/architectures/customize`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          org_id: activeOrgId,
          project_name: projectName,
          cloud_provider: provider,
          region,
          runtime,
          database,
          environment: "production",
          replicas: runtime === "compose" || runtime === "docker" ? 1 : 2,
          needs_high_availability: false,
        }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Customization failed (${response.status})`);
      setCustomized(body);
      setMessage("Your edited architecture passed the starter validation rules.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not validate architecture");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">B</span><span>BYOC <small>PLATFORM</small></span></div>
        <nav><a href="#catalogue">Catalogue</a><a href="#advisor">Architecture Advisor</a><a href="#delivery-workflow">Delivery workflow</a><Link href="/capabilities">Capabilities</Link><Link href="/pricing">Pricing</Link>{authenticated && <Link href="/console/architectures">Architecture Studio</Link>}{authenticated && <Link href="/console/overview">Open console →</Link>}</nav>
        <div className="auth-actions">
          {!authReady && <span className="trial-pill">CHECKING SESSION…</span>}
          {authReady && !authenticated && <><button className="auth-link" onClick={login}>Sign in</button><button className="button primary auth-cta" onClick={register}>Create account</button></>}
          {authReady && authenticated && <><span className="signed-in-label">{username ?? email ?? "Signed in"}</span><button className="auth-link" onClick={logout}>Sign out</button></>}
        </div>
      </header>

      <section className="hero">
        <div className="eyebrow">CLOUD INFRASTRUCTURE, ON YOUR TERMS</div>
        <h1>Start with what you&apos;re building.<br/><em>We&apos;ll help design how to run it.</em></h1>
        <p>Explore architecture patterns, identify what you already have, or plan a new environment across AWS, Azure and Google Cloud.</p>
        <div className="hero-actions"><a className="button primary" href="#catalogue">Explore architectures</a><a className="button secondary" href="#advisor">Describe my application</a></div>
        <div className="trust-line"><span>✓ Customer-owned cloud</span><span>✓ Review before execution</span><span>✓ Portable infrastructure</span></div>
      </section>

      <section className="section" id="catalogue">
        <div className="section-head"><div><div className="eyebrow">START HERE</div><h2>Architecture catalogue</h2><p>Browse generic examples first. Choose a starting pattern, then customize it for your application.</p></div><div className="catalog-controls"><span className="count">{countLabel}</span><button className="all-link" onClick={() => setCategory("all")}>Show all patterns</button></div></div>
        <div className="category-grid">
          {categories.map((item) => (
            <button key={item.id} className={`category-card ${category === item.id ? "selected" : ""}`} onClick={() => setCategory(item.id)}>
              <span className="category-icon">{item.icon}</span><strong>{item.title}</strong><span>{item.subtitle}</span>
            </button>
          ))}
        </div>
        {loadingCatalog && <div className="notice">Loading catalogue…</div>}
        {catalogError && <div className="notice error">{catalogError}. Confirm the catalogue service is running.</div>}
        <div className="catalog-grid">
          {catalog.map((item) => (
            <article className="catalog-card" key={item.id}>
              <div className="card-top"><span className="tag">{item.runtime}</span><span className={`maturity ${item.maturity === "limited" ? "limited" : "sample"}`}>{item.maturity === "limited" ? "LIMITED SUPPORT" : "REFERENCE DESIGN"}</span></div>
              <h3>{item.name}</h3><p>{item.summary}</p>
              {item.capability_note && <p className="catalog-capability-note">{item.capability_note}</p>}
              <div className="small-label">GOOD FIT FOR</div><div className="chip-row">{item.best_for.slice(0, 3).map((v) => <span className="chip" key={v}>{v}</span>)}</div>
              <div className="provider-line">Providers: {item.providers.join(" · ")}</div>
              {item.category === "build" ? <button className="text-button" type="button" onClick={() => { setProjectName(item.name); setCategory(item.category); document.getElementById("advisor")?.scrollIntoView({ behavior: "smooth" }); }}>Use as a design starting point →</button> : <Link className="text-button" href={authenticated ? "/console/infrastructure" : "/#advisor"}>{authenticated ? "Open infrastructure discovery →" : "Sign in to explore discovery →"}</Link>}
            </article>
          ))}
        </div>
      </section>

      <section className="advisor-section" id="advisor">
        <div className="section-head"><div><div className="eyebrow">PERSONALIZED DESIGN · PAID FEATURE</div><h2>Tell us what you&apos;re building</h2><p>Describe your application, compare supported architectures and customize the design. No cloud resources are changed by the advisor.</p></div></div>
        {authError && <div className="notice error">{authError}</div>}
        {!authReady && <div className="notice">Checking your sign-in session…</div>}
        {authReady && !authenticated && <div className="auth-gate"><h3>Sign in to create a personalized architecture</h3><p>The generic catalogue remains public. Sign in or create a Free workspace to save your designs. Personalized recommendations and premium actions unlock after a verified payment.</p><div className="form-actions"><button className="button primary" onClick={login}>Sign in</button><button className="button secondary" onClick={register}>Create account</button></div></div>}
        {authReady && authenticated && workspaceRecoveryRequired && <div className="notice error" role="alert">{organizationError}<button className="text-button" type="button" onClick={() => window.location.reload()}>Retry workspace lookup →</button></div>}
        {authReady && authenticated && organizations.length === 0 && !workspaceRecoveryRequired && <form className="organization-create" onSubmit={createOrganization}><h3>Create your free workspace</h3><p>A free workspace keeps your organization's projects, architecture drafts and cloud connections separate. The public catalogue and product pages are available without payment; premium actions unlock after verified subscription payment.</p><label>Organization name<input value={organizationName} onChange={(e) => setOrganizationName(e.target.value)} minLength={2} maxLength={120} required /></label><button className="button primary" disabled={organizationBusy}>{organizationBusy ? "Creating workspace…" : "Create free workspace"}</button><span className="helper">No payment method is required to create a Free workspace.</span>{organizationError && <div className="notice">{organizationError}</div>}</form>}
        {authReady && authenticated && organizations.length > 0 && <>
          <div className="workspace-bar"><label>Active workspace<select value={activeOrgId} onChange={(e) => { setActiveOrgId(e.target.value); setRecommendation(null); setCustomized(null); }} aria-label="Active workspace">{organizations.map((org) => <option key={org.id} value={org.id}>{org.name} · {workspacePlan} · {org.role}</option>)}</select></label><span className="trial-pill">{workspacePlan.toUpperCase()} PLAN</span></div>
          {workspacePlan === "Free" && <div className="notice">You are on the Free plan. Browse the catalogue and dashboard previews. <Link href="/pricing">View paid plans and unlock premium features →</Link></div>}
          {organizationError && <div className="notice">{organizationError}</div>}
          <form className="advisor-form" onSubmit={requestRecommendations}>
            <label>Project name<input value={projectName} onChange={(e) => setProjectName(e.target.value)} required minLength={2}/></label>
            <label className="wide">Describe your application<textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Example: I am building a React storefront with a Node.js API, PostgreSQL and Redis. I expect around 5,000 users per month and want a production setup in India…" required minLength={20}/></label>
            <label>Cloud provider<select value={provider} onChange={(e) => setProvider(e.target.value)}><option value="aws">AWS</option><option value="azure">Microsoft Azure</option><option value="gcp">Google Cloud</option></select></label>
            <label>Region<input value={region} onChange={(e) => setRegion(e.target.value)} placeholder="ap-south-1" required/></label>
            <label>Expected monthly users<input type="number" min="1" max="100000000" value={users} onChange={(e) => setUsers(e.target.value)} required/></label>
            <label>Database<select value={database} onChange={(e) => setDatabase(e.target.value)}><option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option><option value="mongodb">MongoDB</option><option value="none">No database</option></select></label>
            <div className="wide form-actions">{workspacePlan === "Free" ? <><button className="button primary" type="button" disabled>Included with a paid plan</button><Link className="button secondary" href="/pricing">View plans to unlock</Link></> : <button className="button primary" disabled={busy}>{busy ? "Working…" : "Recommend architecture options"}</button>}<span className="helper">Your workspace membership and subscription/trial are checked by the backend.</span></div>
          </form>
          {message && <div className="notice">{message}</div>}
          {recommendation && <div className="recommendations"><div className="result-head"><h3>Recommended alternatives</h3><span className="tag">{recommendation.recommendation_id.slice(0, 8)}</span></div><div className="option-grid">{recommendation.options.map((option) => <article className="option-card" key={option.id}><div className="tag">{option.runtime}</div><h4>{option.title}</h4><p>{option.fit}</p><strong>{option.provider_service}</strong><div className="small-label">WHY IT MAY FIT</div><ul>{option.why.map((v) => <li key={v}>{v}</li>)}</ul><div className="small-label">TRADE-OFFS</div><ul>{option.tradeoffs.map((v) => <li key={v}>{v}</li>)}</ul><div className="cost-note">{option.cost_estimate.message}</div><button className="text-button" onClick={() => { setSelectedOption(option); setRuntime(option.runtime); }}>Customize this option →</button></article>)}</div><p className="disclaimer">{recommendation.disclaimer}</p></div>}
          {selectedOption && workspacePlan !== "Free" && <form className="customize-form" onSubmit={customizeArchitecture}><h3>Edit your selected architecture</h3><p>Change the provider, runtime, region or database, then validate the edited design.</p><div className="form-grid"><label>Runtime<select value={runtime} onChange={(e) => setRuntime(e.target.value)}><option value="docker">Docker</option><option value="compose">Docker Compose</option><option value="managed-containers">Managed containers</option><option value="kubernetes">Kubernetes</option><option value="helm">Kubernetes + Helm</option></select></label><label>Provider<select value={provider} onChange={(e) => setProvider(e.target.value)}><option value="aws">AWS</option><option value="azure">Microsoft Azure</option><option value="gcp">Google Cloud</option></select></label><label>Database<select value={database} onChange={(e) => setDatabase(e.target.value)}><option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option><option value="mongodb">MongoDB</option><option value="none">None</option></select></label><label>Region<input value={region} onChange={(e) => setRegion(e.target.value)}/></label></div><button className="button secondary" disabled={busy}>{busy ? "Validating…" : "Validate edited architecture"}</button></form>}
          {customized && <pre className="json-output">{JSON.stringify(customized, null, 2)}</pre>}
        </>}
      </section>

      <section className="section two-col" id="delivery-workflow">
        <div><div className="eyebrow">APPLICATION DELIVERY</div><h2>From repository to controlled deployment</h2><p>Use the live BYOC delivery workflow with your own repository and customer-managed runtime. Configure each step explicitly; production builds require an isolated BuildKit endpoint and deployments require an enrolled target agent.</p><div className="hero-actions"><Link className="button primary" href={authenticated ? "/console/integrations" : "/#advisor"}>Connect a repository</Link><Link className="button secondary" href="/pricing">Compare plans</Link></div></div>
        <div className="playground-card"><div className="playground-icon">✓</div><h3>Delivery workflow</h3><div className="pipeline"><span>Connect GitHub</span><i/> <span>Configure</span><i/> <span>Build & scan</span><i/> <span>Approve</span><i/> <span>Deploy</span></div><p>Pipeline runs are labeled simulated when local simulation mode is selected. A simulated run is not a successful image build. Real builds use a private, isolated, mTLS-protected BuildKit service; see the production deployment guide.</p><div className="console-button-row"><Link className="console-button secondary" href="/console/pipelines">Pipelines</Link><Link className="console-button secondary" href="/console/deployments">Deployments</Link></div></div>
      </section>

      <footer><div className="brand"><span className="brand-mark">B</span><span>BYOC <small>PLATFORM</small></span></div><span>BYOC Platform · Architecture and infrastructure workspace</span><span>Customer cloud ownership stays with the customer.</span></footer>
    </main>
  );
}
