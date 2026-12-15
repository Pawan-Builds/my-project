"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const PIPELINES_API = process.env.NEXT_PUBLIC_PIPELINES_API ?? "http://localhost:8006";
const GITHUB_API = process.env.NEXT_PUBLIC_GITHUB_API ?? "http://localhost:8005";

type Repository = {
  repository_id: string;
  full_name: string;
  default_branch: string;
  selected: boolean;
  available: boolean;
  archived: boolean;
  detected_technologies: string[];
};

type PipelineConfig = {
  id: string;
  repository_id: string;
  repository_full_name: string;
  enabled: boolean;
  dockerfile_path: string;
  context_path: string;
  test_target: string | null;
  default_branch: string;
  branches: string[];
  trigger_push: boolean;
  trigger_pull_request: boolean;
  registry_id: string | null;
};

type RegistryConnection = {
  id: string;
  name: string;
  registry_host: string;
  repository_prefix: string;
  username: string;
  secret_configured: boolean;
};

type PipelineRun = {
  id: string;
  repository_id: string;
  repository_full_name: string;
  event_type: string;
  event_action: string | null;
  branch_name: string;
  commit_sha: string;
  status: string;
  stage: string;
  image_ref: string | null;
  image_digest: string | null;
  sbom_sha256: string | null;
  has_sbom: boolean;
  has_build_provenance: boolean;
  failure_code: string | null;
  failure_message: string | null;
  attempts: number;
  created_at: string;
  finished_at: string | null;
};

type PipelineLog = {
  sequence: number;
  level: string;
  stage: string;
  message: string;
  created_at: string;
};

async function readApiResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return body;
}

function statusClass(status: string) {
  if (["succeeded", "connected", "enabled"].includes(status)) return "success";
  if (["failed", "cancelled"].includes(status)) return "error";
  if (["running", "queued", "checkout", "building", "scanning", "testing"].includes(status)) return "pending";
  return "neutral";
}

export default function PipelinesPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [configs, setConfigs] = useState<PipelineConfig[]>([]);
  const [registries, setRegistries] = useState<RegistryConnection[]>([]);
  const [runs, setRuns] = useState<PipelineRun[]>([]);
  const [logs, setLogs] = useState<PipelineLog[]>([]);
  const [selectedRepositoryId, setSelectedRepositoryId] = useState("");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [dockerfilePath, setDockerfilePath] = useState("Dockerfile");
  const [contextPath, setContextPath] = useState(".");
  const [testTarget, setTestTarget] = useState("test");
  const [branches, setBranches] = useState("main");
  const [triggerPush, setTriggerPush] = useState(true);
  const [triggerPullRequest, setTriggerPullRequest] = useState(true);
  const [enabled, setEnabled] = useState(true);
  const [registryId, setRegistryId] = useState("");
  const [runBranch, setRunBranch] = useState("main");
  const [registryName, setRegistryName] = useState("Primary registry");
  const [registryHost, setRegistryHost] = useState("");
  const [registryPrefix, setRegistryPrefix] = useState("byoc/apps");
  const [registryUsername, setRegistryUsername] = useState("");
  const [registryPassword, setRegistryPassword] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const apiFetch = useCallback(async (base: string, path: string, init: RequestInit = {}) => {
    const token = await getAccessToken();
    if (!token) throw new Error("Your session expired. Please sign in again.");
    const response = await fetch(`${base}${path}`, {
      ...init,
      headers: {
        ...(init.headers ?? {}),
        Authorization: `Bearer ${token}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      },
      cache: "no-store",
    });
    return readApiResponse(response);
  }, [getAccessToken]);

  const selectedRepository = useMemo(
    () => repositories.find((item) => item.repository_id === selectedRepositoryId) ?? null,
    [repositories, selectedRepositoryId],
  );
  const selectedConfig = useMemo(
    () => configs.find((item) => item.repository_id === selectedRepositoryId) ?? null,
    [configs, selectedRepositoryId],
  );
  const selectedRun = useMemo(
    () => runs.find((item) => item.id === selectedRunId) ?? null,
    [runs, selectedRunId],
  );

  const loadAll = useCallback(async () => {
    if (!activeOrgId) {
      setRepositories([]);
      setConfigs([]);
      setRegistries([]);
      setRuns([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const [repoBody, configBody, registryBody, runBody] = await Promise.all([
        apiFetch(GITHUB_API, `/v1/organizations/${org}/github/repositories`),
        apiFetch(PIPELINES_API, `/v1/organizations/${org}/pipelines/configs`),
        apiFetch(PIPELINES_API, `/v1/organizations/${org}/registries`),
        apiFetch(PIPELINES_API, `/v1/organizations/${org}/pipeline-runs?limit=50`),
      ]);
      const repoItems: Repository[] = repoBody.items ?? [];
      const configItems: PipelineConfig[] = configBody.items ?? [];
      setRepositories(repoItems);
      setConfigs(configItems);
      setRegistries(registryBody.items ?? []);
      setRuns(runBody.items ?? []);
      setSelectedRepositoryId((current) => {
        if (repoItems.some((item) => item.repository_id === current && item.selected && item.available)) return current;
        const configured = configItems.find((item) => repoItems.some((repo) => repo.repository_id === item.repository_id && repo.selected && repo.available));
        const available = repoItems.find((item) => item.selected && item.available);
        return configured?.repository_id ?? available?.repository_id ?? "";
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load pipeline configuration.");
    } finally {
      setLoading(false);
    }
  }, [activeOrgId, apiFetch]);

  useEffect(() => { void loadAll(); }, [loadAll]);

  useEffect(() => {
    if (!selectedRepositoryId) return;
    const config = configs.find((item) => item.repository_id === selectedRepositoryId);
    const repo = repositories.find((item) => item.repository_id === selectedRepositoryId);
    setDockerfilePath(config?.dockerfile_path ?? "Dockerfile");
    setContextPath(config?.context_path ?? ".");
    setTestTarget(config?.test_target ?? "");
    setBranches((config?.branches?.length ? config.branches : [repo?.default_branch ?? "main"]).join(", "));
    setTriggerPush(config?.trigger_push ?? true);
    setTriggerPullRequest(config?.trigger_pull_request ?? true);
    setEnabled(config?.enabled ?? true);
    setRegistryId(config?.registry_id ?? "");
    setRunBranch(repo?.default_branch ?? config?.default_branch ?? "main");
  }, [selectedRepositoryId, configs, repositories]);

  useEffect(() => {
    if (!selectedRunId || !activeOrgId) { setLogs([]); return; }
    let cancelled = false;
    const loadLogs = async () => {
      try {
        const org = encodeURIComponent(activeOrgId);
        const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/pipeline-runs/${encodeURIComponent(selectedRunId)}/logs`);
        if (!cancelled) setLogs(body.items ?? []);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load pipeline logs.");
      }
    };
    void loadLogs();
    return () => { cancelled = true; };
  }, [selectedRunId, activeOrgId, apiFetch]);

  async function saveConfig(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId || !selectedRepository) return;
    setBusy("save-config"); setError(""); setNotice("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const repo = encodeURIComponent(selectedRepository.repository_id);
      const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/repositories/${repo}/pipeline-config`, {
        method: "PUT",
        body: JSON.stringify({
          enabled, dockerfile_path: dockerfilePath, context_path: contextPath,
          test_target: testTarget.trim() || null,
          branches: branches.split(",").map((item) => item.trim()).filter(Boolean),
          trigger_push: triggerPush, trigger_pull_request: triggerPullRequest,
          registry_id: registryId || null,
        }),
      });
      setConfigs((current) => [...current.filter((item) => item.repository_id !== body.repository_id), body]);
      setNotice(`Pipeline configuration saved for ${selectedRepository.full_name}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save pipeline configuration.");
    } finally { setBusy(""); }
  }

  async function createRegistry(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId) return;
    setBusy("registry"); setError(""); setNotice("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/registries`, {
        method: "POST",
        body: JSON.stringify({
          name: registryName, registry_host: registryHost, repository_prefix: registryPrefix,
          username: registryUsername, password: registryPassword,
        }),
      });
      setRegistries((current) => [...current, body]);
      setRegistryId(body.id);
      setRegistryPassword("");
      setNotice("Registry connection saved. The secret is encrypted and cannot be retrieved from the API.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save registry connection.");
    } finally { setBusy(""); }
  }

  async function triggerRun() {
    if (!activeOrgId || !selectedRepository) return;
    setBusy("run"); setError(""); setNotice("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const repo = encodeURIComponent(selectedRepository.repository_id);
      const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/repositories/${repo}/pipeline-runs`, {
        method: "POST", body: JSON.stringify({ branch: runBranch }),
      });
      setRuns((current) => [body, ...current]);
      setSelectedRunId(body.id);
      setNotice("Pipeline run queued. The worker will process the exact commit resolved by GitHub.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not trigger the pipeline.");
    } finally { setBusy(""); }
  }

  async function retryRun(run: PipelineRun) {
    if (!activeOrgId) return;
    setBusy(`retry-${run.id}`); setError(""); setNotice("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/pipeline-runs/${encodeURIComponent(run.id)}/retry`, { method: "POST" });
      setRuns((current) => [body, ...current]);
      setSelectedRunId(body.id);
      setNotice("Retry queued using the original commit SHA.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not retry this run.");
    } finally { setBusy(""); }
  }

  async function refreshRuns() {
    if (!activeOrgId) return;
    try {
      const org = encodeURIComponent(activeOrgId);
      const body = await apiFetch(PIPELINES_API, `/v1/organizations/${org}/pipeline-runs?limit=50`);
      setRuns(body.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not refresh pipeline runs.");
    }
  }

  async function downloadSbom(run: PipelineRun) {
    if (!activeOrgId) return;
    setBusy(`sbom-${run.id}`); setError(""); setNotice("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("Your session expired. Please sign in again.");
      const org = encodeURIComponent(activeOrgId);
      const response = await fetch(`${PIPELINES_API}/v1/organizations/${org}/pipeline-runs/${encodeURIComponent(run.id)}/sbom`, {
        headers: { Authorization: `Bearer ${token}` }, cache: "no-store",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : `SBOM download failed (${response.status})`);
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `${run.id}.cdx.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
      setNotice(`CycloneDX SBOM downloaded for ${run.id}. SHA-256: ${run.sbom_sha256 ?? "not recorded"}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not download the SBOM.");
    } finally { setBusy(""); }
  }

  const selectedRepos = repositories.filter((item) => item.selected && item.available && !item.archived);
  const pipelineCount = configs.filter((item) => item.enabled).length;
  const successCount = runs.filter((item) => item.status === "succeeded").length;

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">SOURCE → BUILD → ARTIFACT</div>
          <h1>Pipelines</h1>
          <p>Configure repository build pipelines, select a Dockerfile and optional test stage, connect an OCI registry, and inspect every run.</p>
        </div>
        <button className="console-button secondary" onClick={() => { void loadAll(); void refreshRuns(); }} disabled={loading}>Refresh</button>
      </div>

      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}

      <div className="console-metric-grid three">
        <div className="console-metric-card"><span className="console-metric-label">Selected repositories</span><strong>{selectedRepos.length}</strong><span className="console-metric-note">Authorized in GitHub</span></div>
        <div className="console-metric-card"><span className="console-metric-label">Enabled pipelines</span><strong>{pipelineCount}</strong><span className="console-metric-note">Repository configurations</span></div>
        <div className="console-metric-card"><span className="console-metric-label">Successful runs</span><strong>{successCount}</strong><span className="console-metric-note">All recorded pipeline runs</span></div>
      </div>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Repository pipeline configuration</h2><p>{activeOrganization?.name ?? "Select a workspace"} · only repositories selected in Integrations can be configured.</p></div>
          <span className="console-status neutral">{selectedRepos.length} available</span>
        </div>
        {loading ? <p className="console-empty-inline">Loading repositories and pipeline settings…</p> : selectedRepos.length === 0 ? (
          <div className="console-empty-state">
            <div className="console-empty-icon">⌘</div>
            <h3>Connect and select a GitHub repository first</h3>
            <p>Open Integrations, connect the GitHub App, select a repository and return here to configure its pipeline.</p>
            <Link className="console-button secondary" href="/console/integrations">Open Integrations</Link>
          </div>
        ) : (
          <>
            <form className="console-form" onSubmit={saveConfig}>
              <label>Repository
                <select value={selectedRepositoryId} onChange={(event) => setSelectedRepositoryId(event.target.value)}>
                  {selectedRepos.map((repo) => <option key={repo.repository_id} value={repo.repository_id}>{repo.full_name}</option>)}
                </select>
              </label>
              <div className="console-settings-layout">
                <label>Dockerfile path<input value={dockerfilePath} onChange={(event) => setDockerfilePath(event.target.value)} required maxLength={512}/></label>
                <label>Build context<input value={contextPath} onChange={(event) => setContextPath(event.target.value)} required maxLength={512}/></label>
                <label>Optional Dockerfile test stage<input value={testTarget} onChange={(event) => setTestTarget(event.target.value)} maxLength={64} placeholder="e.g. test (leave blank to skip)"/></label>
                <label>Branch allowlist<input value={branches} onChange={(event) => setBranches(event.target.value)} required placeholder="main, release/*"/><small className="console-help">Exact branch names only in this version; separate with commas.</small></label>
                <label>OCI registry<select value={registryId} onChange={(event) => setRegistryId(event.target.value)}><option value="">No registry (simulation only)</option>{registries.map((registry) => <option key={registry.id} value={registry.id}>{registry.name} · {registry.registry_host}</option>)}</select></label>
                <label>Pipeline status<select value={enabled ? "enabled" : "disabled"} onChange={(event) => setEnabled(event.target.value === "enabled")}><option value="enabled">Enabled</option><option value="disabled">Disabled</option></select></label>
              </div>
              <div className="console-button-row" style={{ justifyContent: "flex-start", margin: "4px 0" }}>
                <label className="console-github-check"><input type="checkbox" checked={triggerPush} onChange={(event) => setTriggerPush(event.target.checked)}/> Build on push</label>
                <label className="console-github-check"><input type="checkbox" checked={triggerPullRequest} onChange={(event) => setTriggerPullRequest(event.target.checked)}/> Build on same-repository pull request</label>
              </div>
              <div className="console-panel-actions"><button className="console-button primary" type="submit" disabled={busy === "save-config"}>{busy === "save-config" ? "Saving…" : "Save pipeline configuration"}</button></div>
            </form>
            {selectedConfig && <div className="console-note">Saved configuration: {selectedConfig.enabled ? "enabled" : "disabled"} · {selectedConfig.branches.join(", ")} · test stage: {selectedConfig.test_target || "not configured"}.</div>}
          </>
        )}
      </section>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Container registry connections</h2><p>Registry robot credentials are encrypted at rest and are never returned by the API.</p></div>
          <span className="console-count-pill">{registries.length}</span>
        </div>
        {registries.map((registry) => <div className="console-github-installation" key={registry.id}>
          <div><strong>{registry.name}</strong><small>{registry.registry_host}/{registry.repository_prefix} · user {registry.username}</small></div>
          <span className="console-status success">Secret stored</span>
        </div>)}
        <form className="console-form" onSubmit={createRegistry}>
          <div className="console-settings-layout">
            <label>Connection name<input value={registryName} onChange={(event) => setRegistryName(event.target.value)} required minLength={2}/></label>
            <label>Registry hostname<input value={registryHost} onChange={(event) => setRegistryHost(event.target.value)} required placeholder="ghcr.io or account.dkr.ecr.ap-south-1.amazonaws.com"/></label>
            <label>Repository prefix<input value={registryPrefix} onChange={(event) => setRegistryPrefix(event.target.value)} required placeholder="organization/apps"/></label>
            <label>Robot username<input value={registryUsername} onChange={(event) => setRegistryUsername(event.target.value)} required autoComplete="off"/></label>
            <label>Robot password / token<input type="password" value={registryPassword} onChange={(event) => setRegistryPassword(event.target.value)} required autoComplete="new-password"/></label>
          </div>
          <div className="console-panel-actions"><button className="console-button secondary" type="submit" disabled={busy === "registry" || !registryPassword}>{busy === "registry" ? "Saving securely…" : "Add registry connection"}</button></div>
        </form>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Manual pipeline run</h2><p>Resolve a branch to a full commit SHA and queue a reproducible run.</p></div>
        </div>
        <div className="console-inline-form">
          <select value={runBranch} onChange={(event) => setRunBranch(event.target.value)} aria-label="Branch to build">
            {(selectedConfig?.branches?.length ? selectedConfig.branches : [selectedRepository?.default_branch ?? "main"]).map((branch) => <option key={branch} value={branch}>{branch}</option>)}
          </select>
          <button className="console-button primary" onClick={() => void triggerRun()} disabled={!selectedRepository || !selectedConfig?.enabled || busy === "run"}>{busy === "run" ? "Queueing…" : "Run pipeline"}</button>
        </div>
        <p className="console-help">The worker downloads the commit-pinned source snapshot. In local simulation mode the run is marked SIMULATED and no image is built or pushed.</p>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Pipeline run history</h2><p>GitHub push/PR events and manual runs are recorded here.</p></div>
          <button className="console-button secondary" onClick={() => void refreshRuns()}>Refresh runs</button>
        </div>
        {runs.length === 0 ? <div className="console-empty-inline"><strong>No pipeline runs yet</strong><span>Save an enabled pipeline and trigger a manual run or push a commit to a configured branch.</span></div> : (
          <div className="console-run-list">
            {runs.map((run) => <div className="console-github-installation" key={run.id} style={{ alignItems: "flex-start" }}>
              <button className="console-text-link" style={{ margin: 0, border: 0, background: "transparent", textAlign: "left", cursor: "pointer" }} onClick={() => setSelectedRunId(run.id)}>
                <strong>{run.repository_full_name} · {run.branch_name}</strong>
                <small>{run.event_type} · {run.commit_sha.slice(0, 12)} · {new Date(run.created_at).toLocaleString()}</small>
              </button>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                <span className={`console-status ${statusClass(run.status)}`}>{run.status}</span>
                {(run.status === "failed" || run.status === "simulated") && <button className="console-button secondary" onClick={() => void retryRun(run)} disabled={busy === `retry-${run.id}`}>Retry</button>}
              </div>
            </div>)}
          </div>
        )}
      </section>

      {selectedRun && <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Run details · {selectedRun.id}</h2><p>{selectedRun.event_type} · {selectedRun.commit_sha}</p></div>
          <span className={`console-status ${statusClass(selectedRun.status)}`}>{selectedRun.status} / {selectedRun.stage}</span>
        </div>
        {selectedRun.image_ref && <p className="console-body-copy">Image: <code>{selectedRun.image_ref}</code>{selectedRun.image_digest ? ` · ${selectedRun.image_digest}` : ""}</p>}
        {(selectedRun.has_sbom || selectedRun.has_build_provenance) && <div className="console-panel-actions">
          {selectedRun.has_sbom && <button className="console-button secondary" type="button" onClick={() => void downloadSbom(selectedRun)} disabled={busy === `sbom-${selectedRun.id}`}>{busy === `sbom-${selectedRun.id}` ? "Downloading SBOM…" : "Download CycloneDX SBOM"}</button>}
          {selectedRun.has_build_provenance && <span className="console-help">Build provenance metadata recorded · SBOM SHA-256: {selectedRun.sbom_sha256 ?? "unavailable"}</span>}
        </div>}
        {selectedRun.failure_message && <div className="console-alert error">{selectedRun.failure_message}</div>}
        <div style={{ maxHeight: 360, overflow: "auto", background: "#101827", color: "#d7e3f4", borderRadius: 10, padding: 14, fontFamily: "ui-monospace, monospace", fontSize: 11 }}>
          {logs.length === 0 ? <p>No logs recorded yet. Refresh this run shortly.</p> : logs.map((line) => <div key={line.sequence} style={{ padding: "3px 0", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}><span style={{ color: "#92a4bc" }}>{line.stage}</span> [{line.level}] {line.message}</div>)}
        </div>
      </section>}

      <div className="console-note"><strong>Execution safety:</strong> local simulation mode checks the repository archive and configuration, then records a simulated run. Real image builds require a private, isolated BuildKit service with mutual TLS, a registry connection and production KMS-backed secret encryption. Fork pull requests are blocked in this milestone. Do not expose a BuildKit endpoint or mount the host Docker socket into customer build workers.</div>
    </main>
  );
}
