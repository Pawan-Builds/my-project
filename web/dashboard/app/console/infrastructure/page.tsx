"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_INFRASTRUCTURE_API ?? "http://localhost:8008";

type Provider = "aws" | "azure" | "gcp";
type Connection = {
  id: string; provider: Provider; name: string; scope_id: string; tenant_id: string | null;
  role_arn: string | null; regions: string[]; status: string; last_verified_at: string | null;
  last_error_code: string | null; created_at: string;
};
type Agent = {
  id: string; name: string; agent_type: string; status: string; agent_version: string | null;
  capabilities: string[]; last_seen_at: string | null; created_at: string;
};
type DiscoveryRun = {
  id: string; source_type: string; connection_id: string | null; agent_id: string | null;
  status: string; scope: Record<string, unknown>; attempts: number; item_count: number;
  error_code: string | null; error_summary: string | null; created_at: string;
  completed_at: string | null;
};
type InventoryItem = {
  id: string; provider: string; resource_type: string; resource_id: string; name: string;
  region: string | null; location: string | null; lifecycle_state: string | null;
  inventory_status: string; metadata: Record<string, unknown>; last_seen_at: string;
};
type Enrollment = { id: string; name: string; enrollment_token: string; enrollment_expires_at: string; agent_type: string };
type ConnectionCreated = Connection & { external_id?: string; platform_principal_arn?: string | null; authorization_note?: string };
type AdoptionAssessment = {
  inventory_resource_id: string; name: string; provider: string; resource_type: string;
  resource_id: string; region: string | null; eligible: boolean; reason: string | null;
  terraform_type: string | null; terraform_address_preview: string | null; import_id: string | null;
};
type AdoptionBundle = {
  id: string; provider: string; account_id: string; connection_id: string; status: string;
  state_backend_mode: string; resource_count: number; bundle_sha256: string;
  created_at: string; imported_reported_at: string | null; verification: string | null;
};
type AdoptionResource = {
  id: string; bundle_id: string; inventory_resource_id: string; resource_type: string;
  resource_id: string; terraform_type: string; terraform_address: string; import_id: string;
  region: string; status: string; change_status: string;
};

function stateClass(value: string) {
  if (["connected", "completed", "present"].includes(value)) return "success";
  if (["failed", "error", "revoked", "not_seen"].includes(value)) return "error";
  if (["queued", "running", "pending_authorization", "pending_enrollment"].includes(value)) return "pending";
  return "neutral";
}

async function parseResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  return body;
}

export default function InfrastructurePage() {
  const { activeOrgId } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [tab, setTab] = useState<"identify" | "adapt" | "build">("identify");
  const [provider, setProvider] = useState<Provider>("aws");
  const [connectionName, setConnectionName] = useState("Production AWS");
  const [scopeId, setScopeId] = useState("");
  const [tenantId, setTenantId] = useState("");
  const [roleArn, setRoleArn] = useState("");
  const [regions, setRegions] = useState("ap-south-1");
  const [agentName, setAgentName] = useState("On-prem discovery agent");
  const [agentType, setAgentType] = useState("on_prem");
  const [connections, setConnections] = useState<Connection[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [runs, setRuns] = useState<DiscoveryRun[]>([]);
  const [inventory, setInventory] = useState<InventoryItem[]>([]);
  const [createdConnection, setCreatedConnection] = useState<ConnectionCreated | null>(null);
  const [createdAgent, setCreatedAgent] = useState<Enrollment | null>(null);
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [providerFilter, setProviderFilter] = useState("all");
  const [inventoryFilter, setInventoryFilter] = useState("present");
  const [adoptionSelected, setAdoptionSelected] = useState<string[]>([]);
  const [adoptionAssessment, setAdoptionAssessment] = useState<AdoptionAssessment[]>([]);
  const [adoptionBundles, setAdoptionBundles] = useState<AdoptionBundle[]>([]);
  const [adoptionResources, setAdoptionResources] = useState<AdoptionResource[]>([]);
  const [adoptionBackendMode, setAdoptionBackendMode] = useState<"existing" | "s3">("existing");
  const [adoptionBucket, setAdoptionBucket] = useState("");
  const [adoptionKey, setAdoptionKey] = useState("byoc/adopted/default.tfstate");
  const [adoptionRegion, setAdoptionRegion] = useState("ap-south-1");
  const [adoptionKmsKey, setAdoptionKmsKey] = useState("");
  const [reportBundleId, setReportBundleId] = useState("");
  const [importReportJson, setImportReportJson] = useState("");

  const api = useCallback(async (path: string, init: RequestInit = {}) => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
    const send = (accessToken: string) => fetch(`${API}${path}`, {
      ...init,
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${accessToken}`, ...(init.body ? { "Content-Type": "application/json" } : {}) },
      cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    return parseResponse(response);
  }, [getAccessToken]);

  const load = useCallback(async () => {
    if (!activeOrgId) {
      setConnections([]); setAgents([]); setRuns([]); setInventory([]); setLoading(false); return;
    }
    setLoading(true); setError("");
    try {
      const [c, a, r, i] = await Promise.all([
        api(`/v1/organizations/${activeOrgId}/infrastructure/connections`),
        api(`/v1/organizations/${activeOrgId}/infrastructure/agents`),
        api(`/v1/organizations/${activeOrgId}/infrastructure/runs?limit=30`),
        api(`/v1/organizations/${activeOrgId}/infrastructure/inventory?limit=200&inventory_status=${inventoryFilter}`),
      ]);
      setConnections(c.items ?? []); setAgents(a.items ?? []); setRuns(r.items ?? []); setInventory(i.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load infrastructure data");
    } finally { setLoading(false); }
  }, [activeOrgId, api, inventoryFilter]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!activeOrgId) return;
    const timer = window.setInterval(() => { void load(); }, 10000);
    return () => window.clearInterval(timer);
  }, [activeOrgId, load]);

  async function addConnection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!activeOrgId) return;
    setBusy("connection"); setError(""); setNotice(""); setCreatedConnection(null);
    try {
      const body: Record<string, unknown> = { provider, name: connectionName, scope_id: scopeId.trim() };
      if (provider === "aws") { body.role_arn = roleArn.trim(); body.regions = regions.split(",").map(x => x.trim()).filter(Boolean); }
      if (provider === "azure") body.tenant_id = tenantId.trim();
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/connections`, { method: "POST", body: JSON.stringify(body) });
      setCreatedConnection(result as ConnectionCreated);
      setNotice(`${provider.toUpperCase()} connection registered. Follow the authorization instructions, then start read-only discovery.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create cloud connection"); }
    finally { setBusy(""); }
  }

  async function startCloudDiscovery(id: string) {
    if (!activeOrgId) return;
    setBusy(`scan:${id}`); setError(""); setNotice("");
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/connections/${id}/discover`, { method: "POST", body: JSON.stringify({ refresh: true }) });
      setNotice(`Discovery run ${result.run.id} queued. The infrastructure worker will perform a read-only scan.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not queue discovery"); }
    finally { setBusy(""); }
  }

  async function revokeConnection(id: string) {
    if (!activeOrgId || !window.confirm("Revoke this discovery connection? Existing inventory is retained.")) return;
    setBusy(`revoke:${id}`); setError("");
    try { await api(`/v1/organizations/${activeOrgId}/infrastructure/connections/${id}`, { method: "DELETE" }); setNotice("Connection revoked. Existing inventory has been retained."); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not revoke connection"); }
    finally { setBusy(""); }
  }

  async function addAgent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!activeOrgId) return;
    setBusy("agent"); setError(""); setNotice(""); setCreatedAgent(null);
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/agents`, { method: "POST", body: JSON.stringify({ name: agentName, agent_type: agentType }) });
      setCreatedAgent(result as Enrollment); setNotice("One-time enrollment token generated. Copy it now; it will not be shown again."); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create discovery agent"); }
    finally { setBusy(""); }
  }

  async function startAgentDiscovery(id: string) {
    if (!activeOrgId) return;
    setBusy(`agent-scan:${id}`); setError("");
    try { const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/agents/${id}/discover`, { method: "POST", body: JSON.stringify({}) }); setNotice(`Local discovery run ${result.run.id} queued.`); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "Could not queue agent discovery"); }
    finally { setBusy(""); }
  }

  async function loadAdoptionData() {
    if (!activeOrgId) return;
    const [bundlesResult, resourcesResult] = await Promise.all([
      api(`/v1/organizations/${activeOrgId}/infrastructure/adoption/bundles`),
      api(`/v1/organizations/${activeOrgId}/infrastructure/adoption/resources`),
    ]);
    setAdoptionBundles(bundlesResult.items ?? []);
    setAdoptionResources(resourcesResult.items ?? []);
  }

  async function assessAdoption() {
    if (!activeOrgId || adoptionSelected.length === 0) return;
    setBusy("adoption-assess"); setError(""); setNotice("");
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/adoption/assess`, {
        method: "POST", body: JSON.stringify({ inventory_resource_ids: adoptionSelected }),
      });
      setAdoptionAssessment(result.items ?? []);
      setNotice("Adoption eligibility assessment completed. No infrastructure or Terraform state was changed.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not assess adoption eligibility"); }
    finally { setBusy(""); }
  }

  async function createAdoptionBundle() {
    if (!activeOrgId || adoptionSelected.length === 0) return;
    setBusy("adoption-bundle"); setError(""); setNotice("");
    try {
      const body: Record<string, unknown> = {
        inventory_resource_ids: adoptionSelected,
        state_backend_mode: adoptionBackendMode,
      };
      if (adoptionBackendMode === "s3") {
        body.backend_bucket = adoptionBucket;
        body.backend_key = adoptionKey;
        body.backend_region = adoptionRegion;
        if (adoptionKmsKey.trim()) body.backend_kms_key_id = adoptionKmsKey.trim();
      }
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/adoption/bundles`, {
        method: "POST",
        headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify(body),
      });
      const bundle = result.bundle as AdoptionBundle;
      setReportBundleId(bundle.id);
      setNotice(`Adoption source bundle ${bundle.id} generated. It has not changed your cloud resources or Terraform state.`);
      await loadAdoptionData();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not generate adoption bundle"); }
    finally { setBusy(""); }
  }

  async function downloadAdoptionBundle(bundleId: string) {
    if (!activeOrgId) return;
    setBusy(`adoption-download:${bundleId}`); setError("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
      const url = `${API}/v1/organizations/${activeOrgId}/infrastructure/adoption/bundles/${bundleId}/download`;
      const send = (accessToken: string) => fetch(url, { headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store" });
      let response = await send(token);
      if (response.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (token) response = await send(token);
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : `Download failed (${response.status})`);
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl; anchor.download = `byoc-adoption-${bundleId}.zip`;
      document.body.appendChild(anchor); anchor.click(); anchor.remove();
      URL.revokeObjectURL(objectUrl);
      setNotice(`Downloaded adoption bundle ${bundleId}. Review its README and Terraform plan before applying.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not download adoption bundle"); }
    finally { setBusy(""); }
  }

  async function submitImportReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId || !reportBundleId) return;
    setBusy("adoption-report"); setError(""); setNotice("");
    try {
      const report = JSON.parse(importReportJson);
      const result = await api(`/v1/organizations/${activeOrgId}/infrastructure/adoption/bundles/${reportBundleId}/report`, {
        method: "POST", body: JSON.stringify(report),
      });
      setNotice(`Import report recorded as ${result.verification}. BYOC has not independently inspected your Terraform state.`);
      setImportReportJson("");
      await loadAdoptionData();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not record import report; verify the JSON matches the bundle"); }
    finally { setBusy(""); }
  }

  useEffect(() => {
    if (tab !== "adapt" || !activeOrgId) return;
    void loadAdoptionData().catch(err => setError(err instanceof Error ? err.message : "Could not load adoption history"));
    // This effect is intentionally scoped to opening Adapt and the active organization.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, activeOrgId]);

  const visibleInventory = inventory.filter(item => providerFilter === "all" || item.provider === providerFilter);

  return <main className="console-page">
    <div className="console-page-heading">
      <div><div className="console-kicker">DISCOVER · ADOPT · CREATE</div><h1>Infrastructure Center</h1><p>Identify what your organization already runs before deciding what to build or adapt.</p></div>
      <button className="console-button secondary" onClick={() => void load()} disabled={loading}>↻ Refresh inventory</button>
    </div>

    <div className="console-tabs" role="tablist" aria-label="Infrastructure workflows">
      <button className={`console-tab${tab === "identify" ? " active" : ""}`} onClick={() => setTab("identify")}>01 · Identify existing</button>
      <button className={`console-tab${tab === "adapt" ? " active" : ""}`} onClick={() => setTab("adapt")}>02 · Adapt existing</button>
      <button className={`console-tab${tab === "build" ? " active" : ""}`} onClick={() => setTab("build")}>03 · Build new</button>
    </div>

    {error && <div className="console-global-alert error" role="alert">{error}</div>}
    {notice && <div className="console-global-alert success" role="status">{notice}</div>}

    {tab === "identify" && <>
      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">CLOUD ACCOUNT DISCOVERY</div><h2>Connect a cloud account</h2><p>Connections use delegated read-only access. Do not upload access keys, passwords or service-account JSON keys.</p></div></div>
        <form className="console-form infra-form-grid" onSubmit={addConnection}>
          <label>Provider<select value={provider} onChange={e => setProvider(e.target.value as Provider)}><option value="aws">Amazon Web Services</option><option value="azure">Microsoft Azure</option><option value="gcp">Google Cloud</option></select></label>
          <label>Connection name<input value={connectionName} onChange={e => setConnectionName(e.target.value)} required minLength={2} maxLength={120}/></label>
          <label>{provider === "aws" ? "12-digit AWS account ID" : provider === "azure" ? "Azure subscription ID" : "GCP project ID"}<input value={scopeId} onChange={e => setScopeId(e.target.value)} required placeholder={provider === "aws" ? "123456789012" : provider === "azure" ? "00000000-0000-0000-0000-000000000000" : "my-project-id"}/></label>
          {provider === "aws" && <>
            <label>Customer IAM role ARN<input value={roleArn} onChange={e => setRoleArn(e.target.value)} required placeholder="arn:aws:iam::123456789012:role/ByocReadOnlyDiscovery"/></label>
            <label className="infra-field-wide">Regions (comma separated)<input value={regions} onChange={e => setRegions(e.target.value)} placeholder="ap-south-1, ap-southeast-1"/><span className="console-help">Up to 10 regions by default. Limit is configurable.</span></label>
          </>}
          {provider === "azure" && <label>Azure tenant ID<input value={tenantId} onChange={e => setTenantId(e.target.value)} required placeholder="00000000-0000-0000-0000-000000000000"/></label>}
          <div className="infra-field-wide"><button className="console-button primary" type="submit" disabled={busy === "connection"}>{busy === "connection" ? "Registering…" : "Register read-only connection"}</button></div>
        </form>
        {createdConnection?.external_id && <div className="console-notice-card">
          <h3>AWS authorization details — copy the ExternalId now</h3>
          <p><strong>ExternalId:</strong> <code>{createdConnection.external_id}</code></p>
          <p><strong>Platform principal:</strong> <code>{createdConnection.platform_principal_arn ?? "Not configured on this local platform; configure AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN before customer onboarding."}</code></p>
          <p>{createdConnection.authorization_note}</p>
          <button className="console-button secondary" onClick={() => navigator.clipboard.writeText(createdConnection.external_id ?? "")}>Copy ExternalId</button>
        </div>}
        {createdConnection?.authorization_note && createdConnection.provider !== "aws" && <div className="console-notice-card"><h3>Provider authorization instructions</h3><p>{createdConnection.authorization_note}</p></div>}
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">REGISTERED CONNECTIONS</div><h2>Cloud accounts</h2></div><span className="console-count-pill">{connections.length}</span></div>
        {connections.length === 0 ? <div className="console-empty-state">No cloud accounts connected yet. Register an account above to begin read-only discovery.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Connection</th><th>Scope</th><th>Status</th><th>Last verified</th><th>Actions</th></tr></thead><tbody>{connections.map(item => <tr key={item.id}><td><strong>{item.name}</strong><div className="console-help">{item.provider.toUpperCase()}</div></td><td><code>{item.scope_id}</code></td><td><span className={`console-status ${stateClass(item.status)}`}>{item.status}</span></td><td>{item.last_verified_at ? new Date(item.last_verified_at).toLocaleString() : "Not yet verified"}</td><td><div className="console-inline-actions"><button className="console-button secondary small" onClick={() => void startCloudDiscovery(item.id)} disabled={busy === `scan:${item.id}` || item.status === "revoked"}>{busy === `scan:${item.id}` ? "Queueing…" : "Identify"}</button><button className="console-button danger small" onClick={() => void revokeConnection(item.id)} disabled={busy === `revoke:${item.id}` || item.status === "revoked"}>Revoke</button></div></td></tr>)}</tbody></table></div>}
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">CUSTOMER-SIDE DISCOVERY</div><h2>Docker, Kubernetes, on-premises and VMs</h2><p>Register an outbound-only agent on an existing host or cluster. It gathers metadata with read-only commands.</p></div></div>
        <form className="console-form infra-form-grid" onSubmit={addAgent}>
          <label>Agent name<input value={agentName} onChange={e => setAgentName(e.target.value)} required minLength={2}/></label>
          <label>Target type<select value={agentType} onChange={e => setAgentType(e.target.value)}><option value="on_prem">On-premises / VM host</option><option value="docker_host">Docker host</option><option value="kubernetes">Kubernetes cluster</option><option value="vm">Virtual machine</option></select></label>
          <div className="infra-field-wide"><button className="console-button primary" type="submit" disabled={busy === "agent"}>{busy === "agent" ? "Creating…" : "Create discovery agent"}</button></div>
        </form>
        {createdAgent && <div className="console-notice-card"><h3>One-time enrollment token</h3><code className="infra-token">{createdAgent.enrollment_token}</code><p>Expires: {new Date(createdAgent.enrollment_expires_at).toLocaleString()}</p><button className="console-button secondary" onClick={() => navigator.clipboard.writeText(createdAgent.enrollment_token)}>Copy token</button><p className="console-help">The token is displayed once. Use an environment variable when enrolling; do not pass it as a CLI argument.</p></div>}
        {agents.length > 0 && <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Agent</th><th>Type</th><th>Status</th><th>Last seen</th><th>Action</th></tr></thead><tbody>{agents.map(item => <tr key={item.id}><td><strong>{item.name}</strong><div className="console-help">{item.agent_version ?? "Awaiting enrollment"}</div></td><td>{item.agent_type}</td><td><span className={`console-status ${stateClass(item.status)}`}>{item.status}</span></td><td>{item.last_seen_at ? new Date(item.last_seen_at).toLocaleString() : "Never"}</td><td><button className="console-button secondary small" disabled={item.status !== "connected" || busy === `agent-scan:${item.id}`} onClick={() => void startAgentDiscovery(item.id)}>Identify</button></td></tr>)}</tbody></table></div>}
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">DISCOVERY HISTORY</div><h2>Recent scans</h2></div></div>
        {runs.length === 0 ? <div className="console-empty-state">No discovery runs yet.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Run</th><th>Source</th><th>Status</th><th>Resources</th><th>Created</th></tr></thead><tbody>{runs.map(run => <tr key={run.id}><td><code>{run.id}</code>{run.error_summary && <div className="console-help">{run.error_summary}</div>}</td><td>{run.source_type === "cloud" ? "Cloud account" : "Customer agent"}</td><td><span className={`console-status ${stateClass(run.status)}`}>{run.status}</span></td><td>{run.item_count}</td><td>{new Date(run.created_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">DISCOVERED INVENTORY</div><h2>Resources</h2><p>Metadata only. Secrets, environment values, user data and credentials are excluded.</p></div><span className="console-count-pill">{visibleInventory.length}</span></div>
        <div className="infra-filter-row"><label>Provider<select value={providerFilter} onChange={e => setProviderFilter(e.target.value)}><option value="all">All providers</option><option value="aws">AWS</option><option value="azure">Azure</option><option value="gcp">GCP</option><option value="docker">Docker</option><option value="kubernetes">Kubernetes</option><option value="onprem">On-premises</option></select></label><label>Inventory state<select value={inventoryFilter} onChange={e => setInventoryFilter(e.target.value)}><option value="present">Present</option><option value="not_seen">Not seen in latest scan</option></select></label></div>
        {visibleInventory.length === 0 ? <div className="console-empty-state">{loading ? "Loading inventory…" : "No resources discovered for this filter."}</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Resource</th><th>Provider</th><th>Type</th><th>Region / Location</th><th>State</th><th>Last seen</th></tr></thead><tbody>{visibleInventory.map(item => <tr key={item.id}><td><strong>{item.name}</strong><div className="console-help"><code>{item.resource_id}</code></div></td><td>{item.provider}</td><td>{item.resource_type}</td><td>{item.region ?? item.location ?? "—"}</td><td><span className={`console-status ${stateClass(item.inventory_status)}`}>{item.inventory_status}</span></td><td>{new Date(item.last_seen_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
      </section>
    </>}

    {tab === "adapt" && <>
      <section className="console-section-card">
        <div className="console-kicker">PHASE 2 · CUSTOMER-CONTROLLED TERRAFORM ADOPTION</div>
        <h2>Adopt existing AWS resources</h2>
        <p>Select recently discovered AWS resources to generate a reusable Terraform import bundle. BYOC does not execute the import or receive your Terraform state; you run the reviewed plan in your own environment.</p>
        <div className="console-notice-card">
          <strong>v0.8 safety boundary</strong>
          <p>Supported: EC2 instances, VPCs, subnets, security groups, S3 buckets, RDS DB instances, EKS clusters and ECS clusters. Azure, GCP, customer-agent resources and unknown AWS types remain Identify-only.</p>
          <p>Import bundles are source artifacts. Importing changes the customer's Terraform state, not the cloud resource itself. Review the full Terraform plan and stop if it contains create, update, replace or delete actions.</p>
        </div>
        <div className="console-section-heading"><div><h3>1. Select inventory resources</h3><p>Only resources discovered from an active AWS connection within the last 24 hours are eligible.</p></div><span className="console-count-pill">{adoptionSelected.length} selected</span></div>
        {inventory.filter(item => item.provider === "aws" && item.inventory_status === "present").length === 0 ? <div className="console-empty-state">No present AWS inventory resources. Connect AWS and run Identify first.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Select</th><th>Resource</th><th>Type</th><th>Region</th><th>Last seen</th></tr></thead><tbody>{inventory.filter(item => item.provider === "aws" && item.inventory_status === "present").map(item => <tr key={item.id}><td><input aria-label={`Select ${item.name}`} type="checkbox" checked={adoptionSelected.includes(item.id)} onChange={e => setAdoptionSelected(current => e.target.checked ? [...current, item.id] : current.filter(id => id !== item.id))}/></td><td><strong>{item.name}</strong><div className="console-help"><code>{item.resource_id}</code></div></td><td>{item.resource_type}</td><td>{item.region ?? "—"}</td><td>{new Date(item.last_seen_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
        <div className="console-inline-actions"><button className="console-button secondary" onClick={() => void assessAdoption()} disabled={busy === "adoption-assess" || adoptionSelected.length === 0}>{busy === "adoption-assess" ? "Assessing…" : "Assess eligibility"}</button></div>
        {adoptionAssessment.length > 0 && <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Resource</th><th>Terraform type</th><th>Import ID</th><th>Eligibility</th></tr></thead><tbody>{adoptionAssessment.map(item => <tr key={item.inventory_resource_id}><td>{item.name}<div className="console-help">{item.resource_type}</div></td><td><code>{item.terraform_type ?? "—"}</code></td><td><code>{item.import_id ?? "—"}</code></td><td><span className={`console-status ${item.eligible ? "success" : "error"}`}>{item.eligible ? "Eligible" : item.reason}</span></td></tr>)}</tbody></table></div>}
      </section>
      <section className="console-section-card">
        <div className="console-kicker">2. CUSTOMER-OWNED TERRAFORM STATE</div><h3>Choose state backend</h3>
        <label>Backend<select value={adoptionBackendMode} onChange={e => setAdoptionBackendMode(e.target.value as "existing" | "s3")}><option value="existing">Use my existing Terraform backend</option><option value="s3">Generate customer-owned S3 backend configuration</option></select></label>
        {adoptionBackendMode === "s3" && <div className="console-form infra-form-grid"><label>S3 bucket<input value={adoptionBucket} onChange={e => setAdoptionBucket(e.target.value)} placeholder="company-terraform-state" required/></label><label>State key<input value={adoptionKey} onChange={e => setAdoptionKey(e.target.value)} required/></label><label>Backend region<input value={adoptionRegion} onChange={e => setAdoptionRegion(e.target.value)} required/></label><label>KMS key ARN (optional)<input value={adoptionKmsKey} onChange={e => setAdoptionKmsKey(e.target.value)} placeholder="arn:aws:kms:..."/></label><p className="console-help infra-field-wide">The S3 bucket must already exist with versioning, encryption and public access blocked. BYOC never creates or owns this state bucket.</p></div>}
        <button className="console-button primary" onClick={() => void createAdoptionBundle()} disabled={busy === "adoption-bundle" || adoptionAssessment.length === 0 || adoptionAssessment.some(item => !item.eligible)}>{busy === "adoption-bundle" ? "Generating…" : "Generate Terraform import bundle"}</button>
      </section>
      <section className="console-section-card">
        <div className="console-kicker">3. ADOPTION BUNDLES</div><h3>Generated bundles</h3>
        {adoptionBundles.length === 0 ? <div className="console-empty-state">No adoption bundles generated yet.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Bundle</th><th>Resources</th><th>State backend</th><th>Status</th><th>Actions</th></tr></thead><tbody>{adoptionBundles.map(bundle => <tr key={bundle.id}><td><code>{bundle.id}</code><div className="console-help">{new Date(bundle.created_at).toLocaleString()}</div></td><td>{bundle.resource_count}</td><td>{bundle.state_backend_mode}</td><td><span className={`console-status ${bundle.status === "customer_reported_imported" ? "success" : "pending"}`}>{bundle.status}</span></td><td><button className="console-button secondary small" onClick={() => { setReportBundleId(bundle.id); void downloadAdoptionBundle(bundle.id); }} disabled={busy === `adoption-download:${bundle.id}`}>{busy === `adoption-download:${bundle.id}` ? "Downloading…" : "Download source"}</button></td></tr>)}</tbody></table></div>}
        {adoptionBundles.length > 0 && <div className="console-notice-card"><strong>Report a completed customer-side import</strong><p>After reviewing and applying your saved Terraform import plan, run `bash report-import.sh` in the bundle directory. Paste its minimal JSON output below. Never paste raw state, plan JSON, credentials or secret values.</p><form className="console-form" onSubmit={submitImportReport}><label>Bundle<select value={reportBundleId} onChange={e => setReportBundleId(e.target.value)}><option value="">Select bundle</option>{adoptionBundles.map(bundle => <option key={bundle.id} value={bundle.id}>{bundle.id}</option>)}</select></label><label>Minimal import report JSON<textarea value={importReportJson} onChange={e => setImportReportJson(e.target.value)} rows={8} placeholder='{"state_serial":1,"backend_mode":"existing","source_commit":null,"resources":[...]}' /></label><button className="console-button primary" type="submit" disabled={busy === "adoption-report" || !reportBundleId || !importReportJson.trim()}>{busy === "adoption-report" ? "Recording…" : "Record customer-reported import"}</button></form></div>}
      </section>
      <section className="console-section-card"><div className="console-kicker">ADOPTION TRACKING</div><h3>Customer-reported resources</h3><p>Changes shown here are inventory fingerprint changes since the customer-reported import. They are not a Terraform plan and are not proof of configuration drift.</p>{adoptionResources.length === 0 ? <div className="console-empty-state">No imported resources have been reported yet.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Terraform address</th><th>Resource ID</th><th>Import status</th><th>Observed inventory</th></tr></thead><tbody>{adoptionResources.map(item => <tr key={item.id}><td><code>{item.terraform_address}</code></td><td><code>{item.resource_id}</code></td><td>{item.status}</td><td>{item.change_status}</td></tr>)}</tbody></table></div>}</section>
    </>}

    {tab === "build" && <section className="console-section-card"><div className="console-kicker">BUILD NEW INFRASTRUCTURE</div><h2>Start from the Architecture Center</h2><p>Build is available through the Architecture Advisor and approved templates. Infrastructure Center keeps identification and adoption separate so existing resources are not accidentally replaced.</p><Link className="console-button primary" href="/console/overview">Return to workspace overview</Link></section>}
  </main>;
}
