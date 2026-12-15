"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const ORGANIZATIONS_API = process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004";

function SettingRow({ label, value, note }: { label: string; value: string; note: string }) {
  return <div className="console-setting-row"><div><strong>{label}</strong><small>{note}</small></div><span>{value}</span></div>;
}

function ControlCard({ title, status, detail, href, action }: { title: string; status: string; detail: string; href?: string; action?: string }) {
  return <article className="console-agent-card"><div className="console-agent-top"><strong>{title}</strong><span className="console-status neutral">{status}</span></div><p>{detail}</p>{href && <Link className="console-text-link" href={href}>{action ?? "Open →"}</Link>}</article>;
}

export default function SettingsPage() {
  const { username, email, logout, subject, getAccessToken } = useAuth();
  const { activeOrgId, activeOrganization, refreshOrganizations } = useConsoleWorkspace();
  const [workspaceName, setWorkspaceName] = useState("");
  const [workspaceSlug, setWorkspaceSlug] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [profileNotice, setProfileNotice] = useState("");
  const oidcUrl = process.env.NEXT_PUBLIC_OIDC_URL ?? "Identity provider configured by operator";
  const oidcRealm = process.env.NEXT_PUBLIC_OIDC_REALM ?? "—";
  const canManageWorkspace = ["owner", "admin"].includes(activeOrganization?.role ?? "");

  useEffect(() => {
    setWorkspaceName(activeOrganization?.name ?? "");
    setWorkspaceSlug(activeOrganization?.slug ?? "");
    setProfileError("");
  }, [activeOrganization?.id, activeOrganization?.name, activeOrganization?.slug]);

  async function updateWorkspaceProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeOrgId || !canManageWorkspace) return;
    setSavingProfile(true); setProfileError(""); setProfileNotice("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
      const send = (accessToken: string) => fetch(`${ORGANIZATIONS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}`, {
        method: "PATCH",
        headers: { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" },
        body: JSON.stringify({ name: workspaceName.trim(), slug: workspaceSlug.trim() }),
        cache: "no-store",
      });
      let response = await send(token);
      if (response.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (token) response = await send(token);
      }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Workspace update failed (${response.status})`);
      await refreshOrganizations();
      setProfileNotice("Workspace profile saved.");
    } catch (cause) {
      setProfileError(cause instanceof Error ? cause.message : "Could not save workspace profile.");
    } finally { setSavingProfile(false); }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading"><div><div className="console-kicker">ACCOUNT & WORKSPACE</div><h1>Settings</h1><p>Manage your workspace profile and review the identity and security controls configured for this BYOC deployment.</p></div><span className="console-status success">Workspace settings</span></div>
      <div className="console-settings-layout">
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Account</h2><p>Identity claims returned by the configured OpenID Connect provider.</p></div></div>
          <SettingRow label="Username" value={username ?? "Not provided"} note="Authenticated identity" />
          <SettingRow label="Email" value={email ?? "Not provided"} note="From the identity provider" />
          <SettingRow label="OIDC provider" value={oidcUrl} note={`Realm / tenant: ${oidcRealm}`} />
          <SettingRow label="Identity subject" value={subject ? `${subject.slice(0, 12)}…` : "Unavailable"} note="Stable identity key used for workspace membership" />
          <div className="console-panel-actions"><button className="console-button secondary" type="button" onClick={logout}>Sign out</button></div>
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Active workspace</h2><p>Edit the display name and URL slug. Plan changes are controlled by verified billing events.</p></div></div>
          {activeOrganization ? <>
            <form className="console-form" onSubmit={updateWorkspaceProfile}>
              <label>Workspace name<input value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} minLength={2} maxLength={120} required disabled={!canManageWorkspace || savingProfile}/></label>
              <label>Workspace URL slug<input value={workspaceSlug} onChange={(event) => setWorkspaceSlug(event.target.value)} minLength={2} maxLength={100} pattern="[A-Za-z0-9][A-Za-z0-9-]*" required disabled={!canManageWorkspace || savingProfile}/><span className="console-help">Use letters, numbers and hyphens. Slugs must be unique.</span></label>
              <div className="console-panel-actions"><button className="console-button primary" type="submit" disabled={!canManageWorkspace || savingProfile || !workspaceName.trim() || !workspaceSlug.trim()}>{savingProfile ? "Saving…" : "Save workspace profile"}</button>{!canManageWorkspace && <span className="console-help">Only workspace owners and admins can edit profile settings.</span>}</div>
            </form>
            {profileError && <div className="console-note console-error-note" role="alert">{profileError}</div>}
            {profileNotice && <div className="console-note" role="status">{profileNotice}</div>}
            <SettingRow label="Your role" value={activeOrganization.role} note="Controls workspace administration permissions" />
            <SettingRow label="Plan" value={activeOrganization.plan_name} note="Paid access is granted only by verified billing events" />
            <SettingRow label="Trial / access status" value={activeOrganization.trial_status} note="A Free workspace does not imply paid feature access" />
            <div className="console-panel-actions"><Link className="console-button secondary" href="/console/billing">Usage & billing</Link></div>
          </> : <div className="console-empty-inline"><strong>No workspace selected</strong><span>Create or select a workspace before editing organization settings.</span></div>}
        </section>
      </div>

      <section className="console-panel">
        <div className="console-panel-heading"><div><h2>Security & deployment controls</h2><p>Current product boundaries and operator-managed policies for this installation.</p></div><Link className="console-button secondary" href="/console/audit-logs">Open audit logs</Link></div>
        <div className="console-settings-layout">
          <ControlCard title="OpenID Connect sign-in" status="Configured provider" detail="User authentication is delegated to the configured OIDC provider. Redirect URIs, issuer validation, signing keys and client policy must be configured for the deployment." />
          <ControlCard title="Multi-factor authentication" status="Identity-provider policy" detail="MFA requirements are enforced by the identity provider. Verify that privileged accounts require MFA before production access." />
          <ControlCard title="SAML federation" status="Not exposed" detail="SAML federation is not a BYOC self-service feature in this release. Use the configured OIDC provider until a separately tested federation integration is shipped." />
          <ControlCard title="SCIM provisioning" status="Not exposed" detail="User lifecycle is currently managed through identity-provider accounts and organization membership workflows. No SCIM endpoint is exposed in this release." />
          <ControlCard title="Personal API tokens" status="Disabled by design" detail="The dashboard uses OIDC access tokens. Long-lived personal API tokens are not issued. Internal service credentials remain server-side." />
          <ControlCard title="Audit history & evidence" status="Available" detail="Workspace-scoped audit events, hash-chain verification and bounded evidence export are available. Configure backup and retention at the database/storage layer." href="/console/audit-logs" action="Review audit evidence →" />
          <ControlCard title="Self-hosted control plane" status="Docker Compose" detail="The repository includes an operator-managed Docker Compose deployment. A supported Helm/OCI installer and air-gapped update channel are not included." />
          <ControlCard title="Build execution" status="Operator configured" detail="Local simulation mode does not build or publish images. Real builds require a private isolated BuildKit endpoint with mutual TLS, registry credentials and production KMS-backed secret encryption." href="/console/pipelines" action="Review pipeline configuration →" />
        </div>
      </section>

      <section className="console-panel">
        <div className="console-panel-heading"><div><h2>Workspace operations</h2><p>Open the live configuration areas for this organization.</p></div></div>
        <div className="console-button-row"><Link className="console-button secondary" href="/console/infrastructure">Cloud connections</Link><Link className="console-button secondary" href="/console/agents">Discovery agents</Link><Link className="console-button secondary" href="/console/governance">Governance</Link><Link className="console-button secondary" href="/console/compliance">Compliance</Link><Link className="console-button secondary" href="/capabilities">Capability matrix</Link></div>
      </section>
      <div className="console-note"><strong>Security responsibility:</strong> BYOC validates OIDC sessions and organization roles, but identity-provider MFA policy, TLS, key rotation, backups, disaster recovery and production network controls must be configured and verified by the operator.</div>
    </main>
  );
}
