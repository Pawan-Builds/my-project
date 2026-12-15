"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const DEPLOYMENTS_API = process.env.NEXT_PUBLIC_DEPLOYMENTS_API ?? "http://localhost:8007";
const PIPELINES_API = process.env.NEXT_PUBLIC_PIPELINES_API ?? "http://localhost:8006";

type RuntimeType = "docker_compose" | "kubernetes" | "helm";
type Target = {
  id: string; name: string; runtime_type: RuntimeType; description: string | null;
  status: string; agent_id: string | null; agent_version: string | null;
  capabilities: string[]; last_seen_at: string | null; created_at: string;
};
type BuildRun = {
  id: string; repository_full_name: string; branch_name: string; commit_sha: string;
  event_type?: string; event_action?: string; pull_request_number?: number | null;
  status: string; image_ref: string | null; image_digest: string | null; created_at: string;
};
type Preview = {
  id: string; target_id: string; deployment_id: string; repository_id: string;
  pull_request_number: number; status: string; expires_at: string;
  last_error: string | null; created_at: string;
};
type Deployment = {
  id: string; target_id: string; pipeline_run_id: string; application_name: string;
  runtime_type: RuntimeType; image_ref: string; image_digest: string; immutable_image_ref: string;
  status: string; plan_hash: string | null; plan_summary: Record<string, unknown> | null;
  plan_output?: string | null; last_error: string | null; attempts: number;
  created_at: string; updated_at: string; completed_at: string | null;
  events?: Array<{ id: string; event_type: string; message: string; created_at: string; actor_type: string }>;
};

type CreatedTarget = { id: string; name: string; runtime_type: RuntimeType; enrollment_token: string; enrollment_expires_at: string };

async function decodeResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return body;
}

function runtimeLabel(runtime: RuntimeType) {
  return runtime === "docker_compose" ? "Docker Compose" : runtime === "kubernetes" ? "Kubernetes" : "Helm";
}

function stateClass(state: string) {
  if (["succeeded", "connected"].includes(state)) return "success";
  if (["failed", "cancelled", "revoked"].includes(state)) return "error";
  if (["planning", "planning_queued", "deploying", "deployment_queued", "pending_enrollment", "needs_reconciliation"].includes(state)) return "pending";
  return "neutral";
}

function defaultRuntimeConfig(runtime: RuntimeType) {
  if (runtime === "docker_compose") return {
    project_name: "byoc-app", service_name: "app", container_port: 3000,
    host_port: 8080, environment: {}, run_as_user: "10001:10001",
  };
  if (runtime === "kubernetes") return {
    namespace: "byoc-apps", deployment_name: "app", service_name: "app",
    replicas: 2, container_port: 3000, service_type: "ClusterIP",
    cpu_request: "100m", cpu_limit: "500m", memory_request: "128Mi", memory_limit: "512Mi",
  };
  return {
    namespace: "byoc-apps", release_name: "app",
    chart_ref: "oci://registry.example.com/charts/app", chart_version: "1.0.0",
    chart_sha256: "REPLACE_WITH_64_CHARACTER_SHA256", values: {},
  };
}

export default function DeploymentsPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [targets, setTargets] = useState<Target[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [previews, setPreviews] = useState<Preview[]>([]);
  const [runs, setRuns] = useState<BuildRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [createdTarget, setCreatedTarget] = useState<CreatedTarget | null>(null);
  const [targetName, setTargetName] = useState("Development host");
  const [targetRuntime, setTargetRuntime] = useState<RuntimeType>("docker_compose");
  const [targetDescription, setTargetDescription] = useState("");
  const [selectedTarget, setSelectedTarget] = useState("");
  const [selectedRun, setSelectedRun] = useState("");
  const [applicationName, setApplicationName] = useState("my-app");
  const [isPreview, setIsPreview] = useState(false);
  const [previewTtlHours, setPreviewTtlHours] = useState(24);
  const [runtimeJson, setRuntimeJson] = useState(JSON.stringify(defaultRuntimeConfig("docker_compose"), null, 2));
  const [selectedDeployment, setSelectedDeployment] = useState<Deployment | null>(null);
  const [planHashInput, setPlanHashInput] = useState("");

  const apiFetch = useCallback(async (base: string, path: string, init: RequestInit = {}) => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
    const send = (accessToken: string) => fetch(`${base}${path}`, {
      ...init,
      headers: {
        ...(init.headers ?? {}),
        Authorization: `Bearer ${accessToken}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      },
      cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    return decodeResponse(response);
  }, [getAccessToken]);

  const selectedRunRecord = useMemo(() => runs.find((run) => run.id === selectedRun && run.status === "succeeded" && run.image_ref && run.image_digest && (!isPreview || (run.event_type === "pull_request" && ["opened", "synchronize", "reopened"].includes(run.event_action ?? "")))) ?? null, [runs, selectedRun, isPreview]);
  const usableTargets = useMemo(() => targets.filter((target) => target.status === "connected"), [targets]);
  const succeededRuns = useMemo(() => runs.filter((run) => run.status === "succeeded" && run.image_ref && run.image_digest && (!isPreview || (run.event_type === "pull_request" && ["opened", "synchronize", "reopened"].includes(run.event_action ?? "")))), [runs, isPreview]);

  const load = useCallback(async () => {
    if (!activeOrgId) {
      setTargets([]); setDeployments([]); setPreviews([]); setRuns([]); setLoading(false); return;
    }
    setLoading(true); setError("");
    try {
      const [targetBody, deploymentBody, previewBody, runBody] = await Promise.all([
        apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployment-targets`),
        apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployments?limit=50`),
        apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/previews`),
        apiFetch(PIPELINES_API, `/v1/organizations/${activeOrgId}/pipeline-runs?limit=100`),
      ]);
      setTargets(targetBody.items ?? []);
      setDeployments(deploymentBody.items ?? []);
      setPreviews(previewBody.items ?? []);
      setRuns(runBody.items ?? []);
      setSelectedTarget((current) => (targetBody.items ?? []).some((x: Target) => x.id === current) ? current : ((targetBody.items ?? []).find((x: Target) => x.status === "connected")?.id ?? ""));
      setSelectedRun((current) => (runBody.items ?? []).some((x: BuildRun) => x.id === current && x.status === "succeeded") ? current : ((runBody.items ?? []).find((x: BuildRun) => x.status === "succeeded" && x.image_digest)?.id ?? ""));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load deployment data");
    } finally {
      setLoading(false);
    }
  }, [activeOrgId, apiFetch]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!activeOrgId) return;
    const timer = window.setInterval(() => { void load(); }, 8000);
    return () => window.clearInterval(timer);
  }, [activeOrgId, load]);

  const openDeployment = useCallback(async (id: string) => {
    if (!activeOrgId) return;
    try {
      const body = await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployments/${id}`);
      setSelectedDeployment(body as Deployment);
      setPlanHashInput(body.plan_hash ?? "");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load deployment details"); }
  }, [activeOrgId, apiFetch]);

  useEffect(() => {
    if (!selectedDeployment?.id) return;
    const refreshed = deployments.find((item) => item.id === selectedDeployment.id);
    if (refreshed && refreshed.status !== selectedDeployment.status) void openDeployment(refreshed.id);
  }, [deployments, selectedDeployment?.id, selectedDeployment?.status, openDeployment]);

  async function createTarget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId) return;
    setBusy("create-target"); setError(""); setNotice(""); setCreatedTarget(null);
    try {
      const body = await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployment-targets`, {
        method: "POST", body: JSON.stringify({ name: targetName, runtime_type: targetRuntime, description: targetDescription || null }),
      });
      setCreatedTarget(body as CreatedTarget);
      setNotice("Target created. The enrollment token is shown once; copy it now and enroll the customer-side agent.");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create target"); }
    finally { setBusy(""); }
  }

  async function createDeployment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId || !selectedTarget || !selectedRunRecord) return;
    setBusy("create-deployment"); setError(""); setNotice("");
    try {
      let runtimeConfig: Record<string, unknown>;
      try { runtimeConfig = JSON.parse(runtimeJson); }
      catch { throw new Error("Runtime configuration must be valid JSON."); }
      const body = await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployments`, {
        method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({ target_id: selectedTarget, pipeline_run_id: selectedRun, application_name: applicationName, runtime_config: runtimeConfig, is_preview: isPreview, preview_ttl_hours: previewTtlHours }),
      });
      setNotice(`${isPreview ? "Pull-request preview" : "Deployment"} ${body.id} queued for a customer-side plan. Review the plan before approving execution.`);
      await load();
      await openDeployment(body.id);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not request deployment"); }
    finally { setBusy(""); }
  }

  async function approveDeployment() {
    if (!activeOrgId || !selectedDeployment?.id || !selectedDeployment.plan_hash) return;
    setBusy("approve"); setError("");
    try {
      await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployments/${selectedDeployment.id}/approve`, {
        method: "POST", body: JSON.stringify({ plan_hash: planHashInput }),
      });
      setNotice("The exact reviewed plan was approved. The target agent can now execute it.");
      await load(); await openDeployment(selectedDeployment.id);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not approve deployment"); }
    finally { setBusy(""); }
  }

  async function deploymentAction(id: string, action: "retry" | "rollback" | "cancel") {
    if (!activeOrgId) return;
    setBusy(`${action}-${id}`); setError("");
    try {
      await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployments/${id}/${action}`, { method: "POST", body: JSON.stringify({}) });
      setNotice(action === "rollback" ? "Rollback requested. A new plan must be reviewed and approved." : `Deployment ${action} requested.`);
      await load(); await openDeployment(id);
    } catch (err) { setError(err instanceof Error ? err.message : `Could not ${action} deployment`); }
    finally { setBusy(""); }
  }

  async function cleanupPreview(preview: Preview) {
    if (!activeOrgId) return;
    if (!window.confirm(`Queue cleanup for PR #${preview.pull_request_number}?`)) return;
    setBusy(`preview-cleanup-${preview.id}`); setError("");
    try {
      await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/previews/${preview.id}/cleanup`, { method: "POST", body: JSON.stringify({}) });
      setNotice(`Cleanup queued for PR #${preview.pull_request_number}. The customer-side agent must be online to remove runtime resources.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not queue preview cleanup"); }
    finally { setBusy(""); }
  }

  async function revokeTarget(target: Target) {
    if (!activeOrgId || !window.confirm(`Revoke agent access for ${target.name}? Queued jobs will be cancelled.`)) return;
    setBusy(`revoke-${target.id}`); setError("");
    try {
      await apiFetch(DEPLOYMENTS_API, `/v1/organizations/${activeOrgId}/deployment-targets/${target.id}`, { method: "DELETE" });
      setNotice(`Target ${target.name} was revoked.`); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not revoke target"); }
    finally { setBusy(""); }
  }

  const enrollCommand = createdTarget
    ? `cd services/deployment-service\npython -m pip install -r requirements.txt\nread -rsp "Enrollment token: " BYOC_ENROLLMENT_TOKEN; echo\nexport BYOC_ENROLLMENT_TOKEN\npython -m app.agent enroll --url https://YOUR-BYOC-CONTROL-PLANE --target-id ${createdTarget.id} --enrollment-token-env BYOC_ENROLLMENT_TOKEN\nunset BYOC_ENROLLMENT_TOKEN`
    : "";

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">APPLICATION DELIVERY</div><h1>Deployments</h1><p>Connect a customer-owned runtime, select a successful immutable build, review the exact change plan and approve execution in {activeOrganization?.name ?? "your organization"}.</p></div>
        <button className="console-button secondary" onClick={() => void load()} disabled={loading}>Refresh</button>
      </div>

      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}

      <section className="console-metric-grid three">
        <article className="console-metric-card"><span className="console-metric-label">Deployment targets</span><strong>{targets.length}</strong><span className="console-metric-note">Customer-owned hosts and clusters</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Connected agents</span><strong>{targets.filter((target) => target.status === "connected").length}</strong><span className="console-metric-note">Agents reporting a recent heartbeat</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Successful build artifacts</span><strong>{succeededRuns.length}</strong><span className="console-metric-note">Immutable images available to deploy</span></article>
      </section>

      <section className="console-content-grid">
        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>1. Register a deployment target</h2><p>Create a one-time enrollment code for an agent running in your own environment.</p></div></div>
          <form className="console-form" onSubmit={createTarget}>
            <label>Target name<input value={targetName} onChange={(event) => setTargetName(event.target.value)} minLength={2} maxLength={120} required /></label>
            <label>Runtime<select value={targetRuntime} onChange={(event) => setTargetRuntime(event.target.value as RuntimeType)}><option value="docker_compose">Docker Compose host</option><option value="kubernetes">Existing Kubernetes cluster</option><option value="helm">Existing Kubernetes cluster (Helm)</option></select></label>
            <label>Description (optional)<input value={targetDescription} onChange={(event) => setTargetDescription(event.target.value)} maxLength={500} placeholder="e.g. staging cluster in ap-south-1" /></label>
            <button className="console-button primary" type="submit" disabled={busy === "create-target" || !activeOrgId}>{busy === "create-target" ? "Creating target…" : "Create deployment target"}</button>
          </form>
          {createdTarget && <div className="console-note">
            <strong>One-time enrollment token — copy it now</strong>
            <p>Target ID: <code>{createdTarget.id}</code></p>
            <textarea className="deployment-code" readOnly value={createdTarget.enrollment_token} rows={2} />
            <button className="console-button secondary" type="button" onClick={() => navigator.clipboard.writeText(createdTarget.enrollment_token)}>Copy enrollment token</button>
            <p>Current installation method: use the version-controlled deployment-agent source package and the documented runtime tools on the target host. A signed standalone installer is not included in this release. Enter the one-time token at the hidden prompt; it is not placed in shell history or process arguments:</p>
            <textarea className="deployment-code" readOnly value={enrollCommand} rows={3} />
            <button className="console-button secondary" type="button" onClick={() => navigator.clipboard.writeText(enrollCommand)}>Copy enrollment command</button>
            <p>Enrollment expires at {new Date(createdTarget.enrollment_expires_at).toLocaleString()}. Before enrolling an external host, configure the deployment service with the public HTTPS control-plane URL reachable by that customer target. Do not use localhost for customer-side agents.</p>
          </div>}
        </article>

        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>2. Deployment targets</h2><p>Targets are owned by this organization. Agent credentials are stored as keyed hashes and shown only once at enrollment.</p></div><span className="console-count-pill">{targets.length}</span></div>
          {loading ? <div className="console-empty-inline">Loading deployment targets…</div> : targets.length === 0 ? <div className="console-empty-inline"><strong>No deployment targets yet</strong><span>Register a Docker Compose host or Kubernetes target to begin.</span></div> : <div className="console-project-list">
            {targets.map((target) => <div className="console-project-row" key={target.id}>
              <span className="console-project-icon">{target.runtime_type === "docker_compose" ? "DC" : "K8"}</span>
              <span className="console-project-name"><strong>{target.name}</strong><span>{runtimeLabel(target.runtime_type)} · {target.last_seen_at ? `Seen ${new Date(target.last_seen_at).toLocaleString()}` : "Never connected"}</span></span>
              <span className={`console-status ${stateClass(target.status)}`}>{target.status.replaceAll("_", " ")}</span>
              {target.status !== "revoked" && <button className="console-button secondary" type="button" onClick={() => void revokeTarget(target)} disabled={busy === `revoke-${target.id}`}>Revoke</button>}
            </div>)}
          </div>}
        </article>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading"><div><h2>3. Request a deployment</h2><p>Only successful pipeline runs with a real image digest are eligible. Simulated builds cannot be deployed.</p></div></div>
        <form className="console-form deployment-create-form" onSubmit={createDeployment}>
          <label>Connected target<select value={selectedTarget} onChange={(event) => setSelectedTarget(event.target.value)} required><option value="">Select a target</option>{usableTargets.map((target) => <option key={target.id} value={target.id}>{target.name} · {runtimeLabel(target.runtime_type)}</option>)}</select></label>
          <label>Successful pipeline image<select value={selectedRun} onChange={(event) => setSelectedRun(event.target.value)} required><option value="">Select a successful build</option>{succeededRuns.map((run) => <option key={run.id} value={run.id}>{run.repository_full_name} · {run.branch_name} · {run.commit_sha.slice(0, 8)}</option>)}</select></label>
          <label>Application name<input value={applicationName} onChange={(event) => setApplicationName(event.target.value)} pattern="[a-z0-9]([a-z0-9-]{0,58}[a-z0-9])?" minLength={2} maxLength={60} required /></label>
          <label className="deployment-preview-toggle"><input type="checkbox" checked={isPreview} onChange={(event) => setIsPreview(event.target.checked)} /> Create an isolated pull-request preview</label>
          {isPreview && <label>Preview lifetime<select value={previewTtlHours} onChange={(event) => setPreviewTtlHours(Number(event.target.value))}><option value={4}>4 hours</option><option value={12}>12 hours</option><option value={24}>24 hours</option><option value={48}>48 hours</option><option value={72}>72 hours</option><option value={168}>7 days</option></select></label>}
          {isPreview && <div className="console-note">Preview builds must come from a same-repository pull request. The platform gives each PR a distinct Compose project or Kubernetes Deployment/Service names and cleans it up when the PR closes or its TTL expires. Kubernetes previews require a customer-precreated, namespace-scoped preview namespace and use ClusterIP only. Helm previews are disabled until chart cluster-scope resources can be policy-validated. Runtime agents must be running for cleanup to execute.</div>}
          <label>Runtime configuration (JSON)<textarea className="deployment-code" value={runtimeJson} onChange={(event) => setRuntimeJson(event.target.value)} rows={12} spellCheck={false}/></label>
          <div className="console-note"><strong>Important:</strong> environment values that may contain secrets are rejected. Use target-side secret management. Helm requires an exact chart version and SHA-256 archive digest. The customer agent will generate a plan first; nothing is applied until an authorized user approves its exact hash.</div>
          <button className="console-button primary" type="submit" disabled={busy === "create-deployment" || !selectedTarget || !selectedRunRecord}>{busy === "create-deployment" ? "Requesting plan…" : "Create deployment plan"}</button>
        </form>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading"><div><h2>4. Pull-request previews</h2><p>Preview workloads are isolated by pull request and target. Closing a PR or reaching its TTL queues customer-side cleanup.</p></div><span className="console-count-pill">{previews.length}</span></div>
        {previews.length === 0 ? <div className="console-empty-inline"><strong>No preview environments</strong><span>Enable preview mode when requesting a deployment from a successful pull-request build.</span></div> : <div className="console-project-list">
          {previews.map((preview) => <div className="console-project-row" key={preview.id}>
            <span className="console-project-icon">PR</span>
            <span className="console-project-name"><strong>Pull request #{preview.pull_request_number}</strong><span>Expires {new Date(preview.expires_at).toLocaleString()} · {preview.deployment_id}</span>{preview.last_error && <small>{preview.last_error}</small>}</span>
            <span className={`console-status ${stateClass(preview.status)}`}>{preview.status.replaceAll("_", " ")}</span>
            {!(["cleaned", "cleanup_queued", "cleaning"].includes(preview.status)) && <button className="console-button secondary" type="button" onClick={() => void cleanupPreview(preview)} disabled={busy === `preview-cleanup-${preview.id}`}>Queue cleanup</button>}
          </div>)}
        </div>}
      </section>

      <section className="console-content-grid">
        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>5. Deployment history</h2><p>Plan, approval, execution and recovery status for this organization.</p></div><span className="console-count-pill">{deployments.length}</span></div>
          {deployments.length === 0 ? <div className="console-empty-inline"><strong>No deployments yet</strong><span>Connect a target and select a successful pipeline run.</span></div> : <div className="console-project-list">
            {deployments.map((deployment) => <button type="button" className="deployment-row-button" key={deployment.id} onClick={() => void openDeployment(deployment.id)}>
              <span className="console-project-icon">{deployment.runtime_type === "docker_compose" ? "DC" : "K8"}</span>
              <span className="console-project-name"><strong>{deployment.application_name}</strong><span>{deployment.immutable_image_ref.slice(0, 72)} · {new Date(deployment.created_at).toLocaleString()}</span></span>
              <span className={`console-status ${stateClass(deployment.status)}`}>{deployment.status.replaceAll("_", " ")}</span>
            </button>)}
          </div>}
        </article>

        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>6. Review and approve</h2><p>Approval is bound to the exact plan hash, not simply the deployment request.</p></div></div>
          {!selectedDeployment ? <div className="console-empty-inline"><strong>Select a deployment</strong><span>Choose a row in Deployment history to inspect its plan, execution logs and audit events.</span></div> : <>
            <div className="console-panel-heading"><div><h3>{selectedDeployment.application_name}</h3><p>{selectedDeployment.id} · {runtimeLabel(selectedDeployment.runtime_type)}</p></div><span className={`console-status ${stateClass(selectedDeployment.status)}`}>{selectedDeployment.status.replaceAll("_", " ")}</span></div>
            <p className="console-body-copy">Image: <code>{selectedDeployment.immutable_image_ref}</code></p>
            {selectedDeployment.plan_hash && <><label className="deployment-label">Reviewed plan SHA-256</label><textarea className="deployment-code" readOnly rows={2} value={selectedDeployment.plan_hash}/><label className="deployment-label">Approval hash (must match exactly)</label><input className="deployment-hash-input" value={planHashInput} onChange={(event) => setPlanHashInput(event.target.value)} /></>}
            {selectedDeployment.plan_output && <><label className="deployment-label">Plan output</label><pre className="deployment-output">{selectedDeployment.plan_output}</pre></>}
            {selectedDeployment.last_error && <div className="console-alert error">{selectedDeployment.last_error}</div>}
            {selectedDeployment.status === "awaiting_approval" && <button className="console-button primary" type="button" onClick={() => void approveDeployment()} disabled={busy === "approve" || planHashInput !== selectedDeployment.plan_hash}>{busy === "approve" ? "Approving…" : "Approve exact plan and deploy"}</button>}
            {selectedDeployment.status === "succeeded" && <button className="console-button secondary" type="button" onClick={() => void deploymentAction(selectedDeployment.id, "rollback")} disabled={busy.startsWith("rollback-")}>Plan rollback to this image</button>}
            {["failed", "needs_reconciliation"].includes(selectedDeployment.status) && <button className="console-button secondary" type="button" onClick={() => void deploymentAction(selectedDeployment.id, "retry")} disabled={busy.startsWith("retry-")}>Generate a fresh plan</button>}
            {["planning_queued", "awaiting_approval", "deployment_queued", "failed", "needs_reconciliation"].includes(selectedDeployment.status) && <button className="console-button secondary" type="button" onClick={() => void deploymentAction(selectedDeployment.id, "cancel")} disabled={busy.startsWith("cancel-")}>Cancel deployment</button>}
            <div className="deployment-events"><strong>Event history</strong>{(selectedDeployment.events ?? []).map((event) => <div className="deployment-event" key={event.id}><span>{new Date(event.created_at).toLocaleString()}</span><b>{event.event_type.replaceAll("_", " ")}</b><small>{event.message}</small></div>)}</div>
          </>}
        </article>
      </section>

      <div className="console-note"><strong>Production boundary:</strong> the deployment service coordinates changes, but the customer-side agent executes them. The agent must run in a customer-controlled environment with narrowly scoped Docker/Kubernetes permissions and HTTPS access to the control plane. A Docker daemon socket grants powerful host control; prefer rootless Docker where possible. Do not connect production clusters until you have reviewed agent RBAC, TLS and recovery behaviour.</div>
    </main>
  );
}
