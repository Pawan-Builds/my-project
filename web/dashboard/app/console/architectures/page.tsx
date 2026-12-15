"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const ADVISOR_API = process.env.NEXT_PUBLIC_ADVISOR_API ?? "http://localhost:8002";

type ArchitectureOption = {
  id: string; runtime: string; title: string; fit: string; provider_service: string;
  why: string[]; tradeoffs: string[];
};
type Recommendation = { recommendation_id: string; options: ArchitectureOption[]; disclaimer: string };
type SavedArchitecture = { id: string; project_name: string; current_version: number; updated_at: string };
type ArchitectureVersionSummary = { version: number; change_note: string; created_at: string; created_by_sub?: string };
type CostEstimate = {
  status: string; currency?: string | null; estimated_monthly_total?: number | null;
  partial_subtotal?: number | null; missing_rate_codes?: string[];
  line_items?: Array<{ service_code: string; unit: string; quantity: number; unit_rate: number; monthly_cost: number }>;
  pricing_snapshot?: { source_name: string; effective_at: string; source_url: string };
  disclaimer: string;
};
type PricingStatus = { available: boolean; currency?: string; source_name?: string; effective_at?: string; message?: string };
type DraftPayload = {
  org_id: string; project_name: string; application_description: string; cloud_provider: string; region: string;
  runtime: string; database: string; environment: string; expected_monthly_users: number; monthly_budget: number | null;
  replicas: number; needs_high_availability: boolean; compute_vcpu: number; memory_gb: number; storage_gb: number;
  monthly_egress_gb: number; backup_gb: number; design_notes: string;
};

async function readBody(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  return body;
}

export default function ArchitectureStudioPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [projectName, setProjectName] = useState("My SaaS application");
  const [description, setDescription] = useState("");
  const [provider, setProvider] = useState("aws");
  const [region, setRegion] = useState("ap-south-1");
  const [runtime, setRuntime] = useState("managed-containers");
  const [database, setDatabase] = useState("postgresql");
  const [environment, setEnvironment] = useState("production");
  const [users, setUsers] = useState("2500");
  const [budget, setBudget] = useState("");
  const [replicas, setReplicas] = useState("2");
  const [highAvailability, setHighAvailability] = useState(true);
  const [vcpu, setVcpu] = useState("1");
  const [memory, setMemory] = useState("2");
  const [storage, setStorage] = useState("50");
  const [egress, setEgress] = useState("100");
  const [backup, setBackup] = useState("50");
  const [notes, setNotes] = useState("");
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null);
  const [costEstimate, setCostEstimate] = useState<CostEstimate | null>(null);
  const [pricingStatus, setPricingStatus] = useState<PricingStatus | null>(null);
  const [savedArchitectures, setSavedArchitectures] = useState<SavedArchitecture[]>([]);
  const [activeDesignId, setActiveDesignId] = useState("");
  const [selectedVersions, setSelectedVersions] = useState<ArchitectureVersionSummary[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const apiFetch = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session expired. Please sign in again.");
    const response = await fetch(`${ADVISOR_API}${path}`, {
      ...init,
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${token}`, ...(init.body ? { "Content-Type": "application/json" } : {}) },
      cache: "no-store",
    });
    return readBody(response);
  }, [getAccessToken]);

  const draftPayload = useMemo<DraftPayload | null>(() => activeOrgId ? ({
    org_id: activeOrgId, project_name: projectName, application_description: description,
    cloud_provider: provider, region, runtime, database, environment,
    expected_monthly_users: Number(users), monthly_budget: budget.trim() ? Number(budget) : null,
    replicas: Number(replicas), needs_high_availability: highAvailability,
    compute_vcpu: Number(vcpu), memory_gb: Number(memory), storage_gb: Number(storage),
    monthly_egress_gb: Number(egress), backup_gb: Number(backup), design_notes: notes,
  }) : null, [activeOrgId, projectName, description, provider, region, runtime, database, environment, users, budget, replicas, highAvailability, vcpu, memory, storage, egress, backup, notes]);

  const loadArchitectures = useCallback(async () => {
    if (!activeOrgId) { setSavedArchitectures([]); return; }
    try {
      const body = await apiFetch(`/v1/architectures?org_id=${encodeURIComponent(activeOrgId)}`);
      setSavedArchitectures(body.items ?? []);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load saved architectures."); }
  }, [activeOrgId, apiFetch]);
  useEffect(() => { void loadArchitectures(); }, [loadArchitectures]);

  useEffect(() => {
    let cancelled = false;
    async function loadPricingStatus() {
      setPricingStatus(null);
      try {
        const response = await fetch(`${ADVISOR_API}/v1/pricing/status?provider=${encodeURIComponent(provider)}&region=${encodeURIComponent(region)}`, { cache: "no-store" });
        const body = await readBody(response);
        if (!cancelled) setPricingStatus(body);
      } catch {
        if (!cancelled) setPricingStatus({ available: false, message: "Pricing catalogue status is temporarily unavailable." });
      }
    }
    if (region.trim().length >= 2) void loadPricingStatus();
    return () => { cancelled = true; };
  }, [provider, region]);

  function applyPayload(payload: Record<string, unknown>) {
    setProjectName(String(payload.project_name ?? "My SaaS application"));
    setDescription(String(payload.application_description ?? ""));
    setProvider(String(payload.cloud_provider ?? "aws"));
    setRegion(String(payload.region ?? "ap-south-1"));
    setRuntime(String(payload.runtime ?? "managed-containers"));
    setDatabase(String(payload.database ?? "postgresql"));
    setEnvironment(String(payload.environment ?? "production"));
    setUsers(String(payload.expected_monthly_users ?? 2500));
    setBudget(payload.monthly_budget == null ? "" : String(payload.monthly_budget));
    setReplicas(String(payload.replicas ?? 2));
    setHighAvailability(Boolean(payload.needs_high_availability));
    setVcpu(String(payload.compute_vcpu ?? 1));
    setMemory(String(payload.memory_gb ?? 2));
    setStorage(String(payload.storage_gb ?? 50));
    setEgress(String(payload.monthly_egress_gb ?? 100));
    setBackup(String(payload.backup_gb ?? 50));
    setNotes(String(payload.design_notes ?? ""));
    setRecommendation(null); setCostEstimate(null);
  }

  async function generateOptions(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy("recommend"); setError(""); setNotice(""); setRecommendation(null);
    try {
      if (!activeOrgId) throw new Error("Select a workspace first.");
      const body = await apiFetch("/v1/recommendations", { method: "POST", body: JSON.stringify({
        org_id: activeOrgId, project_name: projectName, application_description: description,
        cloud_provider: provider, region, environment, expected_monthly_users: Number(users),
        monthly_budget_usd: budget.trim() ? Number(budget) : null, database, needs_high_availability: highAvailability,
      }) });
      setRecommendation(body);
      setNotice("Architecture options generated. Choose one as a starting point; this does not create cloud resources.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not generate architecture options."); }
    finally { setBusy(""); }
  }

  async function estimateCost() {
    setBusy("estimate"); setError(""); setNotice(""); setCostEstimate(null);
    try {
      if (!draftPayload) throw new Error("Select a workspace first.");
      const body = await apiFetch("/v1/cost-estimates", { method: "POST", body: JSON.stringify({
        org_id: activeOrgId, cloud_provider: provider, region, runtime, database, environment,
        replicas: Number(replicas), compute_vcpu: Number(vcpu), memory_gb: Number(memory), monthly_hours: 730,
        storage_gb: Number(storage), monthly_egress_gb: Number(egress), backup_gb: Number(backup),
      }) });
      setCostEstimate(body);
      setNotice(body.status === "complete_estimate" ? "Cost estimate calculated from the active pricing snapshot." : "Pricing coverage is incomplete. No final monthly total is shown until every required rate is loaded.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not calculate an estimate."); }
    finally { setBusy(""); }
  }

  async function saveDesign() {
    setBusy("save"); setError(""); setNotice("");
    try {
      if (!draftPayload) throw new Error("Select a workspace first.");
      if (description.trim().length < 20) throw new Error("Describe the application with at least 20 characters before saving.");
      const body = activeDesignId
        ? await apiFetch(`/v1/architectures/${encodeURIComponent(activeDesignId)}/versions`, { method: "POST", body: JSON.stringify({ org_id: activeOrgId, payload: draftPayload, change_note: "Saved from Architecture Studio" }) })
        : await apiFetch("/v1/architectures", { method: "POST", body: JSON.stringify(draftPayload) });
      setActiveDesignId(body.id);
      const detail = await apiFetch(`/v1/architectures/${encodeURIComponent(body.id)}?org_id=${encodeURIComponent(activeOrgId)}`);
      setSelectedVersions(detail.versions ?? []);
      await loadArchitectures();
      setNotice(`Architecture saved as version ${body.current_version}. Earlier versions remain available in the design history.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save architecture."); }
    finally { setBusy(""); }
  }

  async function openDesign(design: SavedArchitecture) {
    setBusy(`open:${design.id}`); setError(""); setNotice("");
    try {
      const body = await apiFetch(`/v1/architectures/${encodeURIComponent(design.id)}?org_id=${encodeURIComponent(activeOrgId)}`);
      if (!body.latest_payload) throw new Error("The saved design has no current version payload.");
      setActiveDesignId(design.id); setSelectedVersions(body.versions ?? []); applyPayload(body.latest_payload);
      setNotice(`Opened ${design.project_name}, version ${design.current_version}. Saving changes creates a new immutable version.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not open saved architecture."); }
    finally { setBusy(""); }
  }

  function chooseOption(option: ArchitectureOption) {
    setRuntime(option.runtime);
    const singleHost = option.runtime === "compose" || option.runtime === "docker";
    setReplicas(singleHost ? "1" : "2");
    if (singleHost) setHighAvailability(false);
    setNotice(`${option.title} selected. Review region, sizing, data and availability before saving.`);
  }

  function startNewDesign() {
    setActiveDesignId(""); setProjectName("My SaaS application"); setDescription(""); setProvider("aws");
    setRegion("ap-south-1"); setRuntime("managed-containers"); setDatabase("postgresql"); setEnvironment("production");
    setUsers("2500"); setBudget(""); setReplicas("2"); setHighAvailability(true); setVcpu("1"); setMemory("2");
    setStorage("50"); setEgress("100"); setBackup("50"); setNotes(""); setRecommendation(null); setCostEstimate(null);
    setSelectedVersions([]); setError(""); setNotice("New unsaved architecture draft.");
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">DESIGN · VALIDATE · ESTIMATE</div><h1>Architecture Studio</h1><p>Build an architecture step by step, compare deployment patterns, save immutable design versions and estimate costs from sourced pricing data.</p></div>
        <div className="console-inline-actions"><Link className="console-button secondary" href="/#catalogue">Browse public catalogue</Link><button className="console-button primary" type="button" onClick={startNewDesign}>New design</button></div>
      </div>

      {!activeOrgId && <div className="console-alert error">Create or select a workspace before saving designs or generating personalized recommendations.</div>}
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}

      <section className="console-studio-grid">
        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>1. Describe your application</h2><p>Requirements become a validated, editable architecture draft. No cloud changes occur here.</p></div><span className="console-status neutral">{activeOrganization?.plan_name ?? "Workspace"}</span></div>
          <form className="console-studio-form" onSubmit={generateOptions}>
            <label>Project name<input value={projectName} onChange={(event) => setProjectName(event.target.value)} minLength={2} maxLength={120} required /></label>
            <label>Cloud provider<select value={provider} onChange={(event) => setProvider(event.target.value)}><option value="aws">AWS</option><option value="azure">Microsoft Azure</option><option value="gcp">Google Cloud</option></select></label>
            <label className="wide">What are you building?<textarea value={description} onChange={(event) => setDescription(event.target.value)} minLength={20} maxLength={8000} required placeholder="Example: A multi-tenant SaaS with Next.js frontend, Python API, PostgreSQL, background jobs and file uploads. Include expected load, compliance and availability needs." /></label>
            <label>Region<input value={region} onChange={(event) => setRegion(event.target.value)} minLength={2} maxLength={64} required placeholder="ap-south-1" /></label>
            <label>Environment<select value={environment} onChange={(event) => setEnvironment(event.target.value)}><option value="development">Development</option><option value="staging">Staging</option><option value="production">Production</option></select></label>
            <label>Expected monthly users<input type="number" min="1" max="100000000" value={users} onChange={(event) => setUsers(event.target.value)} required /></label>
            <label>Monthly budget (optional, USD)<input type="number" min="1" step="0.01" value={budget} onChange={(event) => setBudget(event.target.value)} placeholder="Not specified" /></label>
            <label>Database<select value={database} onChange={(event) => setDatabase(event.target.value)}><option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option><option value="mongodb">MongoDB</option><option value="none">No database</option></select></label>
            <div className="console-studio-actions"><button className="console-button primary" type="submit" disabled={busy !== "" || !activeOrgId}>{busy === "recommend" ? "Comparing options…" : "Recommend architecture options"}</button></div>
          </form>
          {recommendation && <div className="console-studio-results">{recommendation.options.map((option) => <article className="console-studio-option" key={option.id}>
            <span className="console-status neutral">{option.runtime}</span><h3>{option.title}</h3><p>{option.fit}</p><strong>{option.provider_service}</strong>
            <div className="console-kicker" style={{ marginTop: 10 }}>WHY IT MAY FIT</div><ul>{option.why.map((reason) => <li key={reason}>{reason}</li>)}</ul>
            <div className="console-kicker">TRADE-OFFS</div><ul>{option.tradeoffs.map((tradeoff) => <li key={tradeoff}>{tradeoff}</li>)}</ul>
            <button type="button" className="console-button secondary" onClick={() => chooseOption(option)}>Use this pattern</button>
          </article>)}</div>}
          {recommendation && <p className="console-studio-note">{recommendation.disclaimer}</p>}
        </article>

        <aside className="console-panel">
          <div className="console-panel-heading"><div><h2>Saved designs</h2><p>Drafts are isolated by workspace. Saving changes creates a new version.</p></div><span className="console-count-pill">{savedArchitectures.length}</span></div>
          {savedArchitectures.length === 0 ? <div className="console-empty-inline"><strong>No saved architectures yet</strong><span>Complete the form and choose Save design to create your first draft.</span></div> : <div className="console-studio-list">{savedArchitectures.map((design) => <button key={design.id} type="button" className="console-studio-design" onClick={() => void openDesign(design)} disabled={busy !== ""}>
            <span><strong>{design.project_name}</strong><small>Version {design.current_version} · {new Date(design.updated_at).toLocaleDateString()}</small></span><span className="console-status neutral">{busy === `open:${design.id}` ? "Opening…" : "Open →"}</span>
          </button>)}</div>}
          <p className="console-studio-note">Active workspace: {activeOrganization?.name ?? "—"}. Maximum 100 designs returned per workspace.</p>
          {activeDesignId && <div className="console-studio-history" aria-live="polite">
            <h3>Version history</h3>
            {selectedVersions.length === 0 ? <p className="console-studio-note">No version history is available yet.</p> : selectedVersions.map((version) => <div className="console-studio-version" key={version.version}>
              <strong>Version {version.version}</strong><span>{version.change_note}</span><small>{new Date(version.created_at).toLocaleString()}</small>
            </div>)}
          </div>}
        </aside>
      </section>

      <section className="console-panel" style={{ marginTop: 15 }}>
        <div className="console-panel-heading"><div><h2>2. Choose and size the architecture</h2><p>Adjust runtime, capacity and operational assumptions before estimating.</p></div><span className="console-status pending">Design only</span></div>
        <div className="console-studio-form">
          <label>Runtime<select value={runtime} onChange={(event) => { setRuntime(event.target.value); if (["docker", "compose"].includes(event.target.value)) { setReplicas("1"); setHighAvailability(false); } else if (Number(replicas) < 2) setReplicas("2"); }}><option value="docker">Docker on a customer host</option><option value="compose">Docker Compose</option><option value="managed-containers">Managed containers</option><option value="kubernetes">Kubernetes</option><option value="helm">Kubernetes + Helm</option></select></label>
          <label>Replicas<input type="number" min="1" max="50" value={replicas} onChange={(event) => setReplicas(event.target.value)} disabled={runtime === "docker" || runtime === "compose"} /></label>
          <label>vCPU per replica<input type="number" min="0.1" max="512" step="0.1" value={vcpu} onChange={(event) => setVcpu(event.target.value)} /></label>
          <label>Memory GB per replica<input type="number" min="0.1" max="4096" step="0.1" value={memory} onChange={(event) => setMemory(event.target.value)} /></label>
          <label>Storage GB<input type="number" min="0" max="10000000" step="1" value={storage} onChange={(event) => setStorage(event.target.value)} /></label>
          <label>Monthly egress GB<input type="number" min="0" max="10000000" step="1" value={egress} onChange={(event) => setEgress(event.target.value)} /></label>
          <label>Backup storage GB<input type="number" min="0" max="10000000" step="1" value={backup} onChange={(event) => setBackup(event.target.value)} /></label>
          <label className="wide">Design notes<textarea value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={4000} placeholder="Compliance, network, backup, recovery and scaling notes…" /></label>
          <label className="wide" style={{ flexDirection: "row", alignItems: "center" }}><input type="checkbox" checked={highAvailability} onChange={(event) => { setHighAvailability(event.target.checked); if (event.target.checked && Number(replicas) < 2 && !["docker", "compose"].includes(runtime)) setReplicas("2"); }} disabled={runtime === "docker" || runtime === "compose"} style={{ width: "auto" }} /> Require high availability (minimum two replicas)</label>
        </div>
        <div className="console-studio-actions" style={{ marginTop: 14 }}>
          <button className="console-button primary" type="button" onClick={() => void saveDesign()} disabled={busy !== "" || !activeOrgId || description.trim().length < 20}>{busy === "save" ? "Saving…" : activeDesignId ? "Save new version" : "Save design"}</button>
          <button className="console-button secondary" type="button" onClick={() => void estimateCost()} disabled={busy !== "" || !activeOrgId}>{busy === "estimate" ? "Estimating…" : "Estimate monthly cost"}</button>
          <span className="console-studio-note">Pricing snapshot: {pricingStatus?.available ? `${pricingStatus.source_name} · ${pricingStatus.currency} · effective ${pricingStatus.effective_at}` : pricingStatus?.message ?? "Checking pricing availability…"}</span>
        </div>
      </section>

      {costEstimate && <section className="console-panel" style={{ marginTop: 15 }}>
        <div className="console-panel-heading"><div><h2>3. Cost estimate</h2><p>Calculated from the active imported price snapshot for the selected provider and region.</p></div><span className={`console-status ${costEstimate.status === "complete_estimate" ? "success" : "pending"}`}>{costEstimate.status.replaceAll("_", " ")}</span></div>
        <div className="console-estimate-total"><span className="console-metric-label">{costEstimate.status === "complete_estimate" ? "Estimated monthly total" : "Available partial subtotal — not a final total"}</span><strong>{costEstimate.estimated_monthly_total == null ? "Not available" : `${costEstimate.currency} ${costEstimate.estimated_monthly_total.toFixed(2)}`}</strong></div>
        {costEstimate.line_items && costEstimate.line_items.length > 0 && <table className="console-estimate-lines"><tbody>{costEstimate.line_items.map((line) => <tr key={line.service_code}><td>{line.service_code}<br/><small>{line.quantity} {line.unit} × {line.unit_rate}</small></td><td>{costEstimate.currency} {line.monthly_cost.toFixed(2)}</td></tr>)}</tbody></table>}
        {costEstimate.missing_rate_codes && costEstimate.missing_rate_codes.length > 0 && <div className="console-alert error">Missing pricing rates: {costEstimate.missing_rate_codes.join(", ")}</div>}
        {costEstimate.pricing_snapshot && <p className="console-studio-note">Source: <a href={costEstimate.pricing_snapshot.source_url} target="_blank" rel="noreferrer">{costEstimate.pricing_snapshot.source_name}</a> · Effective {costEstimate.pricing_snapshot.effective_at}</p>}
        <p className="console-studio-note">{costEstimate.disclaimer}</p>
      </section>}

      <section className="console-note" style={{ marginTop: 15 }}>
        <strong>Safety boundary:</strong> Architecture Studio saves design records and calculates estimates only. It does not generate Terraform plans, approve infrastructure changes or provision resources. Those are separate workflows with their own permissions and approvals.
      </section>
    </main>
  );
}
