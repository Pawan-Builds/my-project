"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { FormEvent, ReactNode, createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { useAuth } from "./auth-provider";
import { consoleNavigationGroups, isConsolePathActive } from "../lib/console-navigation";

const ORGANIZATIONS_API = process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004";
const ENTITLEMENTS_API = process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003";

type Organization = {
  id: string; name: string; slug: string; role: string; plan_name: string; trial_status: string; created_at?: string;
};
type Entitlement = { org_id: string; plan: string; status: string; is_active: boolean; features: Record<string, boolean> };
type ConsoleContextValue = {
  organizations: Organization[];
  activeOrganization: Organization | null;
  activeOrgId: string;
  setActiveOrgId: (id: string) => void;
  refreshOrganizations: () => Promise<void>;
  entitlement: Entitlement | null;
  entitlementLoading: boolean;
  hasFeature: (feature: string) => boolean;
  isPublicPreview: boolean;
};
const ConsoleContext = createContext<ConsoleContextValue | null>(null);

export function useConsoleWorkspace(): ConsoleContextValue {
  const value = useContext(ConsoleContext);
  if (!value) throw new Error("useConsoleWorkspace must be used inside ConsoleShell");
  return value;
}

const ROUTE_FEATURES: Array<[string, string]> = [
  ["/console/architectures", "architecture_advisor"], ["/console/architecture", "architecture_advisor"],
  ["/console/integrations", "github_integration"], ["/console/pipelines", "build_pipelines"], ["/console/pipeline", "build_pipelines"],
  ["/console/deployments", "managed_execution"], ["/console/deploy", "managed_execution"],
  ["/console/provisioning", "infrastructure_provisioning"], ["/console/infrastructure", "infrastructure_discovery"],
  ["/console/clusters", "infrastructure_discovery"], ["/console/governance", "governance"], ["/console/drift", "governance"],
  ["/console/compliance", "compliance_monitoring"], ["/console/audit-logs", "audit_logs"],
  ["/console/finops", "finops_dashboard"], ["/console/costs", "finops_dashboard"],
  ["/console/agents", "infrastructure_discovery"],
];
function featureForPath(pathname: string): string | null {
  const match = ROUTE_FEATURES.find(([prefix]) => pathname === prefix || pathname.startsWith(`${prefix}/`));
  return match?.[1] ?? null;
}

export function ConsoleShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { ready, authenticated, subject, username, email, error: authError, login, register, logout, getAccessToken } = useAuth();
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [activeOrgId, setActiveOrgIdState] = useState("");
  const [loadingOrganizations, setLoadingOrganizations] = useState(true);
  const [organizationError, setOrganizationError] = useState("");
  const [organizationName, setOrganizationName] = useState("");
  const [creatingOrganization, setCreatingOrganization] = useState(false);
  const [workspaceNotice, setWorkspaceNotice] = useState("");
  const [openNavGroup, setOpenNavGroup] = useState<string | null>(null);
  const [entitlement, setEntitlement] = useState<Entitlement | null>(null);
  const [entitlementLoading, setEntitlementLoading] = useState(false);

  const refreshOrganizations = useCallback(async () => {
    if (!authenticated || !subject) {
      setOrganizations([]); setActiveOrgIdState(""); setLoadingOrganizations(false); setOrganizationError(""); return;
    }
    setLoadingOrganizations(true); setOrganizationError("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session could not be refreshed. Please sign in again.");
      const url = `${ORGANIZATIONS_API}/v1/organizations`;
      const request = (accessToken: string) => fetch(url, { headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store" });
      let response = await request(token);
      if (response.status === 401) { token = await getAccessToken({ forceRefresh: true }) ?? ""; if (token) response = await request(token); }
      const body = await response.json().catch(() => ({}));
      if (response.status === 401) throw new Error("The Organizations API rejected the sign-in token. Sign out and sign in again.");
      if (!response.ok) throw new Error(body.detail ?? `Could not load workspaces (${response.status})`);
      const items: Organization[] = Array.isArray(body.items) ? body.items : [];
      setOrganizations(items);
      const storageKey = `byoc.active-workspace:${subject}`;
      const savedId = window.localStorage.getItem(storageKey);
      if (savedId && items.length === 0) {
        setActiveOrgIdState("");
        setOrganizationError("This account previously selected a workspace, but the Organizations API returned no memberships. To avoid creating duplicate workspaces, creation is paused. Retry the lookup, confirm you signed in with the same identity-provider account, and run 'make diagnose-workspace-persistence' from the project root.");
        return;
      }
      const preferredId = typeof body.default_organization_id === "string" ? body.default_organization_id : "";
      const nextId = (savedId && items.some((item) => item.id === savedId) ? savedId : "")
        || (preferredId && items.some((item) => item.id === preferredId) ? preferredId : "")
        || items[0]?.id || "";
      setActiveOrgIdState(nextId);
    } catch (error) {
      setOrganizationError(error instanceof Error ? error.message : "Could not load workspaces");
    } finally { setLoadingOrganizations(false); }
  }, [authenticated, subject, getAccessToken]);

  useEffect(() => { if (ready) void refreshOrganizations(); }, [ready, refreshOrganizations]);

  const setActiveOrgId = useCallback((id: string) => {
    if (id && !organizations.some((item) => item.id === id)) return;
    setActiveOrgIdState(id);
  }, [organizations]);

  useEffect(() => {
    if (!authenticated || !subject || !activeOrgId || !organizations.some((item) => item.id === activeOrgId)) return;
    window.localStorage.setItem(`byoc.active-workspace:${subject}`, activeOrgId);
    let cancelled = false;
    void (async () => {
      try {
        const token = await getAccessToken();
        if (!token || cancelled) return;
        await fetch(`${ORGANIZATIONS_API}/v1/me/workspace`, {
          method: "PUT", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ organization_id: activeOrgId }), cache: "no-store",
        });
      } catch { /* local preference remains a fallback; API membership is authoritative */ }
    })();
    return () => { cancelled = true; };
  }, [authenticated, subject, activeOrgId, organizations, getAccessToken]);

  useEffect(() => {
    if (!authenticated || !activeOrgId) { setEntitlement(null); setEntitlementLoading(false); return; }
    let cancelled = false;
    void (async () => {
      setEntitlementLoading(true);
      try {
        let token = await getAccessToken();
        if (!token) return;
        const url = `${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/usage`;
        let response = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
        if (response.status === 401) { token = await getAccessToken({ forceRefresh: true }) ?? ""; if (token) response = await fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" }); }
        if (!response.ok) throw new Error("Workspace entitlement could not be verified");
        const body = await response.json();
        if (!cancelled) setEntitlement(body.entitlement ?? null);
      } catch { if (!cancelled) setEntitlement(null); }
      finally { if (!cancelled) setEntitlementLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [authenticated, activeOrgId, getAccessToken]);

  useEffect(() => {
    const activeGroup = consoleNavigationGroups.find((group) => isConsolePathActive(pathname, group.href) || group.items.some((item) => item.href.startsWith("/console/") && isConsolePathActive(pathname, item.href)));
    setOpenNavGroup(activeGroup?.id ?? null);
  }, [pathname]);

  async function createOrganization(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setCreatingOrganization(true); setOrganizationError(""); setWorkspaceNotice("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session could not be refreshed. Please sign in again.");
      const send = (accessToken: string) => fetch(`${ORGANIZATIONS_API}/v1/organizations`, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${accessToken}` },
        body: JSON.stringify({ name: organizationName, plan_name: "Free" }),
      });
      let response = await send(token);
      if (response.status === 401) { token = await getAccessToken({ forceRefresh: true }) ?? ""; if (token) response = await send(token); }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? `Workspace creation failed (${response.status})`);
      await refreshOrganizations();
      setActiveOrgIdState(body.id);
      if (subject) window.localStorage.setItem(`byoc.active-workspace:${subject}`, body.id);
      setOrganizationName("");
      setWorkspaceNotice("Free workspace created. You can explore the platform; paid features unlock after a verified subscription.");
    } catch (error) { setOrganizationError(error instanceof Error ? error.message : "Could not create workspace"); }
    finally { setCreatingOrganization(false); }
  }

  const activeOrganization = useMemo(() => organizations.find((item) => item.id === activeOrgId) ?? null, [organizations, activeOrgId]);
  const hasFeature = useCallback((feature: string) => entitlement?.is_active === true && entitlement.features?.[feature] === true, [entitlement]);
  const isPublicPreview = !authenticated || !activeOrganization;
  const contextValue = useMemo<ConsoleContextValue>(() => ({
    organizations, activeOrganization, activeOrgId, setActiveOrgId, refreshOrganizations,
    entitlement, entitlementLoading, hasFeature, isPublicPreview,
  }), [organizations, activeOrganization, activeOrgId, setActiveOrgId, refreshOrganizations, entitlement, entitlementLoading, hasFeature, isPublicPreview]);
  const requiredFeature = featureForPath(pathname);
  const featurePreview = Boolean(requiredFeature && !hasFeature(requiredFeature));

  if (!ready) return <main className="console-auth-state"><div className="console-state-card"><div className="console-spinner"/><h1>Checking your session</h1><p>Connecting to your workspace identity provider…</p></div></main>;

  return (
    <ConsoleContext.Provider value={contextValue}>
      <div className="console-root">
        <header className="console-topbar">
          <Link href="/console/overview" className="console-brand" aria-label="BYOC Platform overview"><span className="console-brand-mark">B</span><span>BYOC <small>PLATFORM</small></span></Link>
          <nav className="console-nav" aria-label="Main navigation">
            {consoleNavigationGroups.map((group) => {
              const active = isConsolePathActive(pathname, group.href) || group.items.some((item) => item.href.startsWith("/console/") && isConsolePathActive(pathname, item.href));
              const expanded = openNavGroup === group.id;
              return <div className={`console-nav-group${active ? " active" : ""}${expanded ? " expanded" : ""}`} key={group.id}>
                <Link href={group.href} className="console-nav-trigger" aria-label={`${group.label} overview`} aria-current={pathname === group.href ? "page" : undefined}><span className="console-nav-icon" aria-hidden="true">{group.icon}</span>{group.label}</Link>
                <button type="button" className="console-nav-disclosure" data-testid={`nav-disclosure-${group.id}`} aria-label={`${expanded ? "Close" : "Open"} ${group.label} menu`} aria-expanded={expanded} aria-controls={`console-nav-menu-${group.id}`} onClick={() => setOpenNavGroup((current) => current === group.id ? null : group.id)}><span className="console-nav-chevron" aria-hidden="true">⌄</span></button>
                <div className="console-nav-menu" id={`console-nav-menu-${group.id}`} hidden={!expanded}>
                  {group.items.map((item) => { const itemActive = item.href.startsWith("/console/") && isConsolePathActive(pathname, item.href); return <Link key={item.href} href={item.href} className={`console-nav-menu-link${itemActive ? " active" : ""}`} aria-current={itemActive ? "page" : undefined} onClick={() => setOpenNavGroup(null)}>{item.label}<span aria-hidden="true">↗</span></Link>; })}
                  <Link href={group.href} className="console-nav-menu-overview" onClick={() => setOpenNavGroup(null)}>View {group.label} overview →</Link>
                </div>
              </div>;
            })}
          </nav>
          <div className="console-user-actions">
            <Link href="/#catalogue" className="console-catalogue-cta">Architecture catalogue <span aria-hidden="true">↗</span></Link><Link href="/pricing" className="console-catalogue-cta">Pricing</Link>
            {authenticated ? <><span className="console-user-label" title={email ?? username ?? "Signed in"}>{username ?? email ?? "Signed in"}</span><button className="console-icon-button" onClick={logout} title="Sign out" aria-label="Sign out">↗</button></> : <><button className="console-button secondary" onClick={login}>Sign in</button><button className="console-button primary" onClick={register}>Create account</button></>}
          </div>
        </header>

        <div className="console-workspace-row">
          <div><span className="console-overline">{authenticated ? "WORKSPACE" : "PUBLIC PREVIEW"}</span><strong>{activeOrganization?.name ?? (loadingOrganizations ? "Loading workspaces…" : authenticated ? "No workspace selected" : "Explore BYOC Platform")}</strong></div>
          {organizations.length > 0 && <label className="console-workspace-select"><span className="sr-only">Active workspace</span><select data-testid="active-workspace-select" value={activeOrgId} onChange={(event) => setActiveOrgId(event.target.value)} aria-label="Active workspace">{organizations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
          {activeOrganization && <div className="console-workspace-meta"><span className="console-plan-pill">{entitlement?.plan ?? activeOrganization.plan_name}</span><span className="console-trial-pill">{entitlement?.status?.toUpperCase() ?? activeOrganization.trial_status.toUpperCase()}</span></div>}
        </div>

        {authenticated && !loadingOrganizations && !activeOrganization && !organizationError && <section className="console-workspace-onboarding" aria-label="Create a free workspace"><div><span className="console-kicker">FREE WORKSPACE</span><h2>Create a workspace to save your projects</h2><p>You can browse the complete website without a workspace. A free workspace saves your organization context; paid execution features remain locked until payment is verified.</p></div><form className="console-workspace-create-form" onSubmit={createOrganization}><label className="sr-only" htmlFor="console-workspace-name">Organization name</label><input data-testid="workspace-create-name" id="console-workspace-name" value={organizationName} onChange={(event) => setOrganizationName(event.target.value)} minLength={2} maxLength={120} placeholder="Organization name" required/><button data-testid="create-workspace" className="console-button primary" type="submit" disabled={creatingOrganization}>{creatingOrganization ? "Creating…" : "Create free workspace"}</button></form></section>}
        {organizationError && <div className="console-global-alert error console-workspace-error" role="alert"><span>{organizationError}</span><div className="console-global-alert-actions"><button className="console-button secondary" onClick={() => void refreshOrganizations()}>Retry workspace lookup</button>{authenticated && <button className="console-button secondary" onClick={logout}>Sign out</button>}</div></div>}
        {workspaceNotice && <div className="console-global-alert success" role="status">{workspaceNotice}</div>}
        {authError && <div className="console-global-alert error" role="alert">{authError}</div>}
        {featurePreview && <div className="console-feature-gate" role="status" data-testid="feature-preview-notice">
          <div>
            <strong>Interactive preview — {requiredFeature?.replace(/_/g, " ")}</strong>
            <span>You can edit fields, use dropdowns, choose options and test local form validation. Saving protected records, connecting paid integrations, starting builds, provisioning or deploying still requires the relevant active entitlement. The API checks access when an action is submitted; this page does not silently disable its controls.</span>
          </div>
          <Link className="console-button primary" href="/pricing">View plans</Link>
        </div>}
        {entitlementLoading && activeOrgId && <div className="console-preview-note">Checking workspace feature access…</div>}
        <div className="console-page-content" data-feature-preview={featurePreview ? requiredFeature ?? "" : undefined}>{children}</div>
        <footer className="console-footer"><span>BYOC Platform · Customer-owned cloud</span><span>Approval before execution · Public catalogue available to everyone</span></footer>
      </div>
    </ConsoleContext.Provider>
  );
}
