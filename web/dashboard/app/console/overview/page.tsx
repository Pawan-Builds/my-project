"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const ORGANIZATIONS_API = process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004";

type Project = { id: string; name: string; slug: string; created_at: string };

export default function OverviewPage() {
  const { activeOrganization, activeOrgId, entitlement } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [projectName, setProjectName] = useState("");
  const [creatingProject, setCreatingProject] = useState(false);
  const [projectMessage, setProjectMessage] = useState("");
  const [projectError, setProjectError] = useState("");

  const loadProjects = useCallback(async () => {
    if (!activeOrgId) {
      setProjects([]);
      setLoadingProjects(false);
      return;
    }
    setLoadingProjects(true);
    setProjectError("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("Your session expired. Sign in again.");
      const response = await fetch(`${ORGANIZATIONS_API}/v1/organizations/${activeOrgId}/projects`, {
        headers: { Authorization: `Bearer ${token}` }, cache: "no-store",
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Could not load projects (${response.status})`);
      setProjects(body.items ?? []);
    } catch (error) {
      setProjectError(error instanceof Error ? error.message : "Could not load projects");
    } finally {
      setLoadingProjects(false);
    }
  }, [activeOrgId, getAccessToken]);

  useEffect(() => { void loadProjects(); }, [loadProjects]);

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId) {
      setProjectError("Create or select a workspace before creating a project.");
      return;
    }
    setCreatingProject(true);
    setProjectError("");
    setProjectMessage("");
    try {
      const token = await getAccessToken();
      if (!token) throw new Error("Your session expired. Sign in again.");
      const response = await fetch(`${ORGANIZATIONS_API}/v1/organizations/${activeOrgId}/projects`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ name: projectName }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Project creation failed (${response.status})`);
      setProjectName("");
      setProjectMessage(`Project “${body.name}” was created.`);
      await loadProjects();
    } catch (error) {
      setProjectError(error instanceof Error ? error.message : "Could not create project");
    } finally {
      setCreatingProject(false);
    }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">WORKSPACE OVERVIEW</div><h1>Overview</h1><p>Your workspace activity, projects and next steps in one place.</p></div>
        <div className="console-inline-actions">
          <Link className="console-button primary" href="/console/architectures">Open Architecture Studio</Link>
          <Link className="console-button secondary" href="/#catalogue">Explore public catalogue</Link>
        </div>
      </div>

      <section className="console-metric-grid" aria-label="Workspace summary">
        <article className="console-metric-card"><span className="console-metric-label">Projects</span><strong>{loadingProjects ? "—" : projects.length}</strong><span className="console-metric-note">In this organization</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Plan</span><strong className="metric-word">{activeOrganization?.plan_name ?? "—"}</strong><span className="console-metric-note">Current entitlement tier</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Access status</span><strong className="metric-word">{entitlement?.is_active ? "Active" : activeOrganization ? "Free" : "—"}</strong><span className="console-metric-note">{entitlement?.is_active ? "Eligible trial or paid access" : "Browse freely; premium actions require an active entitlement"}</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Cloud connections</span><strong className="metric-word">Check setup</strong><span className="console-metric-note">Review connected providers in Infrastructure</span></article>
      </section>

      <section className="console-content-grid">
        <article className="console-panel project-panel">
          <div className="console-panel-heading"><div><h2>Projects</h2><p>Projects belong to this workspace.</p></div><span className="console-count-pill">{projects.length}</span></div>
          <form className="console-inline-form" onSubmit={createProject}>
            <label className="sr-only" htmlFor="new-project-name">New project name</label>
            <input data-testid="new-project-name" id="new-project-name" value={projectName} onChange={(event) => setProjectName(event.target.value)} placeholder="New project name" minLength={2} maxLength={120} required />
            <button data-testid="create-project" className="console-button primary" type="submit" disabled={creatingProject}>{creatingProject ? "Creating…" : "Create project"}</button>
          </form>
          {projectMessage && <div className="console-alert success" role="status">{projectMessage}</div>}
          {projectError && <div className="console-alert error" role="alert">{projectError}</div>}
          {!activeOrgId ? <div className="console-empty-inline"><strong>Select or create a workspace</strong><span>Your projects will appear here after a workspace is available.</span></div> : loadingProjects ? <p className="console-empty-inline">Loading projects…</p> : projects.length === 0 ? (
            <div className="console-empty-inline"><strong>No projects yet</strong><span>Create a project to group architecture designs and future deployments.</span></div>
          ) : (
            <div className="console-project-list">{projects.map((project) => <div className="console-project-row" key={project.id}><div className="console-project-icon">P</div><div className="console-project-name"><strong>{project.name}</strong><span>{project.slug}</span></div><span className="console-status neutral">Created</span></div>)}</div>
          )}
        </article>

        <article className="console-panel">
          <div className="console-panel-heading"><div><h2>Next steps</h2><p>Continue setting up your platform.</p></div></div>
          <div className="console-checklist">
            <div className="console-check-item done"><span>✓</span><div><strong>Account and workspace</strong><small>Your organization is ready.</small></div></div>
            <div className="console-check-item"><span>2</span><div><strong>Connect a cloud account</strong><small>Manage supported provider connections and read-only discovery.</small><Link href="/console/infrastructure">Open Infrastructure Center →</Link></div></div>
            <div className="console-check-item"><span>3</span><div><strong>Create an architecture</strong><small>Describe your application and compare architecture options.</small><Link href="/console/architectures">Open Architecture Studio →</Link><Link href="/#catalogue">Browse public catalogue →</Link></div></div>
            <div className="console-check-item"><span>4</span><div><strong>Track cloud costs</strong><small>Import daily spend, set budgets and review cost signals.</small><Link href="/console/finops">Open FinOps →</Link></div></div>
            <div className="console-check-item"><span>5</span><div><strong>Review and deploy</strong><small>Use governed provisioning and application delivery workflows.</small><Link href="/console/provisioning">Open Provisioning →</Link></div></div>
          </div>
        </article>
      </section>

      <section className="console-panel console-integration-panel">
        <div className="console-panel-heading"><div><h2>Platform services</h2><p>What is available in this local development version.</p></div><span className="console-status success">Local foundation</span></div>
        <div className="console-service-grid">
          <div><span className="service-dot ready"/><strong>Identity</strong><small>Keycloak OIDC connected</small></div>
          <div><span className="service-dot ready"/><strong>Organizations</strong><small>Workspace and project APIs</small></div>
          <div><span className="service-dot ready"/><strong>Architecture Advisor</strong><small>Rules-based recommendations</small></div>
          <div><span className="service-dot ready"/><strong>Provisioning & delivery</strong><small>Governed AWS sandbox and customer delivery workflows</small></div>
          <div><span className="service-dot ready"/><strong>FinOps & budgets</strong><small>Actual spend imports, budget controls and cost signals</small></div>
        </div>
      </section>
    </main>
  );
}
