"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009";

type AuditEvent = {
  id: string;
  event_type: string;
  summary: string;
  actor_sub: string | null;
  actor_type: string;
  resource_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
  chain_sequence: number | null;
  event_hash: string | null;
};

type Integrity = {
  status: "verified" | "partial_window_verified" | "failed";
  verified: boolean;
  links_valid: boolean;
  anchor_verified: boolean;
  checked_count: number;
  total_chained_count: number;
  legacy_unchained_events: number;
  errors?: string[];
};

function localDate(daysAgo: number) {
  const value = new Date();
  value.setDate(value.getDate() - daysAgo);
  const offset = value.getTimezoneOffset();
  return new Date(value.getTime() - offset * 60000).toISOString().slice(0, 10);
}

export default function AuditLogsPage() {
  const { activeOrganization, activeOrgId } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const canExport = ["owner", "admin"].includes(activeOrganization?.role ?? "");
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [integrity, setIntegrity] = useState<Integrity | null>(null);
  const [startDate, setStartDate] = useState(localDate(30));
  const [endDate, setEndDate] = useState(localDate(0));
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const api = useCallback(async <T,>(path: string): Promise<T> => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session expired. Sign in again.");
    const send = (accessToken: string) => fetch(`${API}${path}`, {
      headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail ?? `Request failed (${response.status})`);
    return body as T;
  }, [getAccessToken]);

  const refresh = useCallback(async () => {
    if (!activeOrgId) return;
    setLoading(true); setError("");
    try {
      const [audit, chain] = await Promise.all([
        api<{ items: AuditEvent[] }>(`/v1/organizations/${activeOrgId}/provisioning/audit?limit=100`),
        api<Integrity>(`/v1/organizations/${activeOrgId}/provisioning/audit/integrity?limit=10000`),
      ]);
      setEvents(audit.items ?? []); setIntegrity(chain);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load audit history"); }
    finally { setLoading(false); }
  }, [activeOrgId, api]);

  useEffect(() => { void refresh(); }, [refresh]);

  async function exportEvidence() {
    if (!activeOrgId || !canExport) return;
    if (startDate && endDate && endDate < startDate) {
      setError("End date must be on or after the start date."); return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session expired. Sign in again.");
      const params = new URLSearchParams({ limit: "5000" });
      if (startDate) params.set("start_at", new Date(`${startDate}T00:00:00.000Z`).toISOString());
      if (endDate) params.set("end_at", new Date(`${endDate}T23:59:59.999Z`).toISOString());
      const url = `${API}/v1/organizations/${activeOrgId}/provisioning/audit/export?${params.toString()}`;
      const send = (accessToken: string) => fetch(url, { headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store" });
      let response = await send(token);
      if (response.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (token) response = await send(token);
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `Export failed (${response.status})`);
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `byoc-audit-evidence-${activeOrgId}.zip`;
      document.body.appendChild(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 10000);
      setNotice("Evidence bundle exported. Verify SHA256SUMS.txt before using it as an audit artifact.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not export evidence"); }
    finally { setBusy(false); }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">REVIEW · VERIFY · EXPORT</div><h1>Audit logs & evidence</h1><p>Organization-scoped provisioning activity with a per-organization SHA-256 hash chain and bounded evidence exports. Hash chaining is tamper-evident, not immutable storage or an external signature service.</p></div>
        <button className="console-button secondary" type="button" disabled={loading} onClick={() => void refresh()}>{loading ? "Refreshing…" : "Refresh"}</button>
      </div>
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}
      {!activeOrgId ? <div className="console-empty-inline"><strong>Select a workspace</strong><span>Choose a workspace to inspect audit events.</span></div> : <>
        <section className="console-metric-grid three">
          <article className="console-metric-card"><span className="console-metric-label">Recent events loaded</span><strong>{events.length}</strong><small className="console-metric-note">Most recent 100 organization events</small></article>
          <article className="console-metric-card"><span className="console-metric-label">Hash-chain status</span><strong className="metric-word">{integrity?.status ?? "Checking…"}</strong><small className="console-metric-note">{integrity?.checked_count ?? 0} of {integrity?.total_chained_count ?? 0} chained events checked</small></article>
          <article className="console-metric-card"><span className="console-metric-label">Legacy events</span><strong>{integrity?.legacy_unchained_events ?? "—"}</strong><small className="console-metric-note">Pre-v0.19 events without chain metadata</small></article>
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Integrity verification</h2><p>Full verification is reported only when the complete chain from its genesis anchor was checked.</p></div><span className={`console-status ${integrity?.status === "verified" ? "success" : integrity?.status === "failed" ? "error" : "pending"}`}>{integrity?.status ?? "unknown"}</span></div>
          {integrity?.status === "failed" ? <div className="console-alert error">Hash-chain verification failed: {(integrity.errors ?? []).join(", ") || "integrity mismatch"}</div> : integrity?.status === "partial_window_verified" ? <div className="console-alert">The inspected window links correctly, but the complete history was not available within the 10,000-event verification limit. This is not a full-chain pass.</div> : integrity?.verified ? <div className="console-alert success">All chained events from the genesis anchor verified.</div> : <div className="console-empty-inline">No chained events are available yet. New events are chained after migration 0008.</div>}
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Export evidence bundle</h2><p>Downloads a ZIP with JSONL events, a manifest and SHA-256 checksums. Maximum 5,000 events and 25 MiB.</p></div></div>
          <div className="console-inline-form">
            <label>From <input type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} /></label>
            <label>To <input type="date" value={endDate} onChange={(event) => setEndDate(event.target.value)} /></label>
            <button className="console-button primary" type="button" disabled={!canExport || busy} onClick={() => void exportEvidence()}>{busy ? "Preparing…" : "Download evidence ZIP"}</button>
          </div>
          {!canExport && <div className="console-empty-inline">Evidence export is restricted to workspace owners and administrators.</div>}
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Recent activity</h2><p>Newest provisioning and governance events for the selected workspace.</p></div><span className="console-count-pill">{events.length}</span></div>
          {events.length === 0 ? <div className="console-empty-inline">No audit events are available for this workspace.</div> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Time</th><th>Event</th><th>Actor</th><th>Resource</th><th>Chain</th></tr></thead><tbody>{events.map((item) => <tr key={item.id}><td>{new Date(item.created_at).toLocaleString()}</td><td><strong>{item.summary}</strong><br /><small>{item.event_type}</small></td><td>{item.actor_sub ?? item.actor_type}</td><td><code>{item.resource_id ?? "—"}</code></td><td>{item.chain_sequence == null ? "Legacy" : `#${item.chain_sequence}`}<br /><code>{item.event_hash?.slice(0, 12) ?? "—"}</code></td></tr>)}</tbody></table></div>}
        </section>
      </>}
    </main>
  );
}
