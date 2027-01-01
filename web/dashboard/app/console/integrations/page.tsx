"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const GITHUB_API = process.env.NEXT_PUBLIC_GITHUB_API ?? "http://localhost:8005";

type Installation = {
  installation_id: string;
  account_login: string;
  account_type: string;
  repository_selection: string;
  status: string;
  repository_count: number;
};

type Repository = {
  repository_id: string;
  installation_id: string;
  owner: string;
  name: string;
  full_name: string;
  html_url: string;
  private: boolean;
  archived: boolean;
  default_branch: string;
  language: string | null;
  selected: boolean;
  available: boolean;
  scan_status: string;
  detected_files: string[];
  detected_technologies: string[];
};

async function readApiResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  }
  return body;
}

export default function IntegrationsPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [installations, setInstallations] = useState<Installation[]>([]);
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const apiFetch = useCallback(async (path: string, init: RequestInit = {}) => {
    const token = await getAccessToken();
    if (!token) throw new Error("Your session expired. Please sign in again.");
    const response = await fetch(`${GITHUB_API}${path}`, {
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

  const loadConnections = useCallback(async () => {
    if (!activeOrgId) {
      setInstallations([]);
      setRepositories([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      const org = encodeURIComponent(activeOrgId);
      const [installationBody, repositoryBody] = await Promise.all([
        apiFetch(`/v1/organizations/${org}/github/installations`),
        apiFetch(`/v1/organizations/${org}/github/repositories`),
      ]);
      setInstallations(installationBody.items ?? []);
      setRepositories(repositoryBody.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load GitHub connections.");
    } finally {
      setLoading(false);
    }
  }, [activeOrgId, apiFetch]);

  useEffect(() => {
    void loadConnections();
  }, [loadConnections]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const result = params.get("github");
    if (result === "connected") {
      setNotice("GitHub was connected. Repository access has been synchronized.");
      window.history.replaceState({}, "", window.location.pathname);
      void loadConnections();
    } else if (result) {
      const messages: Record<string, string> = {
        cancelled: "GitHub installation was cancelled.",
        invalid_state: "The GitHub connection state was invalid or already used. Start again.",
        expired_state: "The GitHub connection request expired. Start again.",
        installation_not_accessible: "The GitHub account that completed installation does not have access to that installation.",
        installation_already_linked: "This GitHub installation is already linked to another BYOC organization.",
        github_permission_missing: "GitHub did not grant the permissions required by this integration.",
        wrong_github_app: "The returned installation does not belong to this BYOC GitHub App.",
        not_configured: "The platform GitHub App is not configured yet.",
        installation_setup_replayed: "This installation setup link was already used. Start a new connection.",
        installation_suspended: "This GitHub App installation is suspended. Unsuspend it in GitHub and reconnect.",
        github_authorization_failed: "GitHub did not authorize the connection. Start again and approve the request.",
        github_api_unavailable: "GitHub is temporarily unavailable. Please try again.",
        authorization_expired: "Your organization access or subscription changed during setup. Start again.",
        connection_failed: "The GitHub connection could not be completed. Check the setup and try again.",
      };
      setError(messages[result] ?? "GitHub connection could not be completed.");
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, [loadConnections]);

  async function connectGitHub() {
    if (!activeOrgId) {
      setError("Create or select a workspace before connecting GitHub.");
      return;
    }
    setBusy("connect");
    setError("");
    setNotice("");
    try {
      const body = await apiFetch(`/v1/organizations/${encodeURIComponent(activeOrgId)}/github/install-url`, { method: "POST" });
      window.location.assign(body.install_url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start GitHub connection.");
      setBusy("");
    }
  }

  async function changeSelection(repository: Repository, selected: boolean) {
    setBusy(`repo-${repository.repository_id}`);
    setError("");
    try {
      await apiFetch(`/v1/organizations/${encodeURIComponent(activeOrgId)}/github/repositories/${repository.repository_id}/selection`, {
        method: "POST", body: JSON.stringify({ selected }),
      });
      await loadConnections();
      setNotice(`${repository.full_name} ${selected ? "selected for future pipelines" : "removed from future pipelines"}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update repository selection.");
    } finally {
      setBusy("");
    }
  }

  async function scanRepository(repository: Repository) {
    setBusy(`scan-${repository.repository_id}`);
    setError("");
    try {
      const result = await apiFetch(`/v1/organizations/${encodeURIComponent(activeOrgId)}/github/repositories/${repository.repository_id}/scan`, { method: "POST" });
      await loadConnections();
      setNotice(`Scanned ${repository.full_name}. Detected: ${(result.detected_technologies ?? []).join(", ") || "no known build manifests"}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Repository scan failed.");
    } finally {
      setBusy("");
    }
  }

  async function disconnect(installation: Installation) {
    if (!window.confirm(`Disconnect ${installation.account_login} from this BYOC workspace? This does not uninstall the GitHub App from GitHub.`)) return;
    setBusy(`disconnect-${installation.installation_id}`);
    setError("");
    try {
      await apiFetch(`/v1/organizations/${encodeURIComponent(activeOrgId)}/github/installations/${installation.installation_id}/disconnect`, { method: "POST" });
      await loadConnections();
      setNotice(`${installation.account_login} was disconnected from this workspace.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not disconnect GitHub.");
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">SOURCE CONTROL & DELIVERY</div>
          <h1>Integrations</h1>
          <p>Connect source repositories, select which repositories may run pipelines, and inspect detected application manifests. Configure builds and inspect pipeline runs in the Pipelines workspace.</p>
        </div>
        <span className="console-status neutral">Workspace: {activeOrganization?.name ?? "—"}</span>
      </div>

      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>GitHub App</h2><p>Authorize selected repositories through a GitHub App installation. We do not request a personal access token.</p></div>
          <span className={`console-status ${installations.some((item) => item.status === "connected") ? "success" : "pending"}`}>
            {installations.some((item) => item.status === "connected") ? "Connected" : "Not connected"}
          </span>
        </div>
        <div className="console-github-actions">
          <button className="console-button primary" onClick={connectGitHub} disabled={busy === "connect"}>
            {busy === "connect" ? "Opening GitHub…" : installations.length ? "Add GitHub installation" : "Connect GitHub"}
          </button>
          <button className="console-button secondary" onClick={() => void loadConnections()} disabled={loading}>Refresh connections</button>
        </div>
        {loading ? <p className="console-empty-inline">Loading GitHub connections…</p> : installations.length === 0 ? (
          <div className="console-empty-state">
            <div className="console-empty-icon">⌘</div>
            <h3>No GitHub installation connected</h3>
            <p>Connect the BYOC GitHub App to an individual account or organization. You choose which repositories the App can access on GitHub.</p>
          </div>
        ) : installations.map((installation) => (
          <div className="console-github-installation" key={installation.installation_id}>
            <div><strong>{installation.account_login}</strong><small>{installation.account_type} · {installation.repository_selection} repositories · {installation.repository_count} discovered</small></div>
            <div className="console-github-actions">
              <span className={`console-status ${installation.status === "connected" ? "success" : "pending"}`}>{installation.status}</span>
              <button className="console-button secondary" onClick={() => void disconnect(installation)} disabled={busy === `disconnect-${installation.installation_id}`}>Disconnect</button>
            </div>
          </div>
        ))}
      </section>

      <section className="console-panel">
        <div className="console-panel-heading">
          <div><h2>Authorized repositories</h2><p>Select repositories that may be used by future build and deployment workflows.</p></div>
          <span className="console-count-pill">{repositories.filter((item) => item.available).length}</span>
        </div>
        {loading ? <p className="console-empty-inline">Loading repositories…</p> : repositories.filter((item) => item.available).length === 0 ? (
          <div className="console-empty-inline"><strong>No repositories available</strong><span>Install the GitHub App and choose repositories in GitHub to populate this list.</span></div>
        ) : repositories.filter((item) => item.available).map((repository) => (
          <div className="console-github-repo" key={`${repository.installation_id}-${repository.repository_id}`}>
            <div className="console-github-repo-main">
              <strong><a href={repository.html_url} target="_blank" rel="noreferrer">{repository.full_name}</a></strong>
              <small>{repository.private ? "Private" : "Public"} · {repository.language ?? "Language unknown"} · default branch: {repository.default_branch}{repository.archived ? " · Archived" : ""}</small>
              {repository.detected_technologies.length > 0 && <div className="console-github-tech">{repository.detected_technologies.map((technology) => <span key={technology}>{technology}</span>)}</div>}
            </div>
            <div className="console-github-repo-actions">
              <label className="console-github-check"><input type="checkbox" checked={repository.selected} onChange={(event) => void changeSelection(repository, event.target.checked)} disabled={busy === `repo-${repository.repository_id}`} /> Use in platform</label>
              <button className="console-button secondary" onClick={() => void scanRepository(repository)} disabled={!repository.selected || busy === `scan-${repository.repository_id}`}>{busy === `scan-${repository.repository_id}` ? "Scanning…" : "Scan"}</button>
            </div>
          </div>
        ))}
      </section>

      <div className="console-note"><strong>Next step:</strong> select a repository above, then configure its Dockerfile, optional Dockerfile test stage, branch filters and registry in <Link href="/console/pipelines">Pipelines</Link>. Pull requests from forks are intentionally not built in this initial execution milestone.</div>
    </main>
  );
}
