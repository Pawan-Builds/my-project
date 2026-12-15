"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009";

type Stack = { id: string; name: string; status: string; template_key: string; target_id: string };
type Monitor = { id: string; stack_id: string; interval_minutes: number; enabled: boolean; next_run_at: string | null; last_run_at: string | null; last_assessment_id: string | null };
type Assessment = { id: string; stack_id: string; status: string; posture_score: number; risk_level: string; passed_count: number; warned_count: number; failed_count: number; created_at: string; completed_at: string | null; summary: { check_count?: number; drift_assessment_id?: string | null } };
type Finding = { id: string; rule_id: string; category: string; severity: string; summary: string; evidence: Record<string, unknown>; status: string };
type Posture = { assessed_stack_count: number; average_posture_score: number | null; compliant_count: number; attention_required_count: number; non_compliant_count: number; failed_assessment_count: number };
type Rule = { rule_id: string; title: string; category: string; severity: string; description: string };

function requestKey() {
  return globalThis.crypto?.randomUUID?.() ?? `compliance-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
function statusClass(value: string) {
  if (["compliant", "pass", "resolved", "acknowledged"].includes(value)) return "success";
  if (["non_compliant", "critical", "high", "fail", "failed", "open"].includes(value)) return "error";
  if (["attention_required", "warn", "medium", "queued", "running"].includes(value)) return "pending";
  return "neutral";
}

export default function CompliancePage() {
  const { activeOrganization, activeOrgId } = useConsoleWorkspace();
  const canManage = ["owner", "admin"].includes(activeOrganization?.role ?? "");
  const { getAccessToken } = useAuth();
  const [stacks, setStacks] = useState<Stack[]>([]);
  const [monitors, setMonitors] = useState<Monitor[]>([]);
  const [assessments, setAssessments] = useState<Assessment[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [posture, setPosture] = useState<Posture | null>(null);
  const [selectedStackId, setSelectedStackId] = useState("");
  const [intervalMinutes, setIntervalMinutes] = useState(60);
  const [selectedAssessment, setSelectedAssessment] = useState<Assessment | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const api = useCallback(async <T,>(path: string, init: RequestInit = {}): Promise<T> => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session expired. Sign in again.");
    const send = (accessToken: string) => {
      const headers = new Headers(init.headers);
      headers.set("Authorization", `Bearer ${accessToken}`);
      if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      return fetch(`${API}${path}`, { ...init, headers, cache: "no-store" });
    };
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
      const [stackData, monitorData, assessmentData, postureData, ruleData] = await Promise.all([
        api<{ items: Stack[] }>(`/v1/organizations/${activeOrgId}/provisioning/stacks`),
        api<{ items: Monitor[] }>(`/v1/organizations/${activeOrgId}/governance/compliance/monitors`),
        api<{ items: Assessment[] }>(`/v1/organizations/${activeOrgId}/governance/compliance/assessments?limit=100`),
        api<Posture>(`/v1/organizations/${activeOrgId}/governance/compliance/posture`),
        api<{ items: Rule[] }>(`/v1/organizations/${activeOrgId}/governance/compliance/rules`),
      ]);
      setStacks(stackData.items ?? []); setMonitors(monitorData.items ?? []);
      setAssessments(assessmentData.items ?? []); setPosture(postureData); setRules(ruleData.items ?? []);
      setSelectedStackId((current) => (stackData.items ?? []).some((item) => item.id === current) ? current : (stackData.items?.[0]?.id ?? ""));
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load compliance data"); }
    finally { setLoading(false); }
  }, [activeOrgId, api]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (!assessments.some((item) => ["queued", "running"].includes(item.status))) return;
    const timer = window.setInterval(() => { void refresh(); }, 4000);
    return () => window.clearInterval(timer);
  }, [assessments, refresh]);

  const selectedStack = useMemo(() => stacks.find((item) => item.id === selectedStackId) ?? null, [stacks, selectedStackId]);

  async function runNow() {
    if (!selectedStack) return;
    setBusy("run"); setError(""); setNotice("");
    try {
      const response = await api<{ assessment: Assessment }>(`/v1/organizations/${activeOrgId}/governance/compliance/assessments`, {
        method: "POST", headers: { "Idempotency-Key": requestKey() }, body: JSON.stringify({ stack_id: selectedStack.id }),
      });
      setNotice(`Compliance assessment ${response.assessment.id} queued.`); await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not queue assessment"); }
    finally { setBusy(""); }
  }

  async function saveMonitor(enabled: boolean) {
    if (!selectedStack) return;
    setBusy("monitor"); setError(""); setNotice("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/compliance/monitors`, {
        method: "POST", body: JSON.stringify({ stack_id: selectedStack.id, interval_minutes: intervalMinutes, enabled }),
      });
      setNotice(enabled ? "Continuous monitoring enabled. The first assessment is scheduled immediately." : "Continuous monitoring disabled.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save monitor"); }
    finally { setBusy(""); }
  }

  async function toggleMonitor(monitor: Monitor) {
    setBusy(`monitor:${monitor.id}`); setError(""); setNotice("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/compliance/monitors/${monitor.id}`, {
        method: "PUT", body: JSON.stringify({ enabled: !monitor.enabled }),
      });
      setNotice(monitor.enabled ? "Monitor paused." : "Monitor resumed; next assessment is scheduled immediately."); await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not update monitor"); }
    finally { setBusy(""); }
  }

  async function openAssessment(item: Assessment) {
    setSelectedAssessment(item); setFindings([]); setError("");
    try {
      const response = await api<{ findings: Finding[] }>(`/v1/organizations/${activeOrgId}/governance/compliance/assessments/${item.id}`);
      setFindings(response.findings ?? []);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load findings"); }
  }

  async function acknowledge(finding: Finding) {
    setBusy(finding.id); setError("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/compliance/findings/${finding.id}/acknowledge`, { method: "POST" });
      if (selectedAssessment) await openAssessment(selectedAssessment);
      setNotice("Finding acknowledged for follow-up; no cloud changes were performed.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not acknowledge finding"); }
    finally { setBusy(""); }
  }

  const selectedMonitor = monitors.find((item) => item.stack_id === selectedStackId) ?? null;

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">MONITOR · ASSESS · REVIEW</div><h1>Compliance posture</h1><p>Schedule read-only assessments for managed AWS, Azure and Google Cloud stacks. Findings describe BYOC-managed scope; they are not a compliance certification or a complete cloud security posture scan.</p></div>
        <button className="console-button secondary" type="button" disabled={loading} onClick={() => void refresh()}>{loading ? "Refreshing…" : "Refresh"}</button>
      </div>
      <div className="console-page-subheading"><span>Workspace: {activeOrganization?.name ?? "—"}</span><span className="console-status neutral">Read-only · no automatic remediation</span></div>
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}
      {!activeOrgId ? <div className="console-empty-inline"><strong>Select a workspace</strong><span>Choose a workspace to view compliance posture.</span></div> : <>
        <section className="finops-kpi-grid">
          <article className="finops-kpi"><span>Average posture</span><strong>{posture?.average_posture_score == null ? "—" : `${posture.average_posture_score}/100`}</strong><small>{posture?.assessed_stack_count ?? 0} assessed stack(s)</small></article>
          <article className="finops-kpi"><span>Compliant</span><strong>{posture?.compliant_count ?? 0}</strong><small>Latest assessment per stack</small></article>
          <article className="finops-kpi"><span>Attention required</span><strong>{posture?.attention_required_count ?? 0}</strong><small>Warnings requiring review</small></article>
          <article className="finops-kpi"><span>Non-compliant</span><strong>{posture?.non_compliant_count ?? 0}</strong><small>One or more failed checks</small></article>
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Continuous monitoring</h2><p>One monitor per stack. Interval bounds are 15 minutes to 7 days. Due assessments are queued durably by the provisioning worker.</p></div></div>
          <div className="finops-form">
            <label className="finops-wide">Managed stack<select value={selectedStackId} onChange={(event) => setSelectedStackId(event.target.value)}><option value="">Select a stack</option>{stacks.map((stack) => <option value={stack.id} key={stack.id}>{stack.name} · {stack.status}</option>)}</select></label>
            <label>Interval (minutes)<input type="number" min={15} max={10080} step={15} value={intervalMinutes} onChange={(event) => setIntervalMinutes(Math.max(15, Math.min(10080, Number(event.target.value) || 15)))}/></label>
            <div className="console-button-row finops-wide">
              <button className="console-button primary" type="button" disabled={!selectedStack || busy !== ""} onClick={() => void runNow()}>{busy === "run" ? "Queueing…" : "Run assessment now"}</button>
              {canManage && <button className="console-button secondary" type="button" disabled={!selectedStack || busy !== ""} onClick={() => void saveMonitor(true)}>{busy === "monitor" ? "Saving…" : selectedMonitor?.enabled ? "Update monitor" : "Enable continuous monitoring"}</button>}
              {canManage && selectedMonitor?.enabled && <button className="console-button secondary" type="button" disabled={busy !== ""} onClick={() => void toggleMonitor(selectedMonitor)}>Pause monitor</button>}
              {canManage && selectedMonitor && !selectedMonitor.enabled && <button className="console-button secondary" type="button" disabled={busy !== ""} onClick={() => void toggleMonitor(selectedMonitor)}>Resume monitor</button>}
            </div>
            {selectedMonitor && <small className="finops-wide">Monitor {selectedMonitor.enabled ? "enabled" : "paused"} · every {selectedMonitor.interval_minutes} minutes · next run: {selectedMonitor.next_run_at ? new Date(selectedMonitor.next_run_at).toLocaleString() : "not scheduled"}</small>}
            {!canManage && <small className="finops-wide">Only workspace owners and admins can create, change or pause monitoring schedules. Developers can run one-time assessments.</small>}
          </div>
          {monitors.length > 0 && <div className="finops-signals">{monitors.map((monitor) => <div className="finops-signal" key={monitor.id}><div className="finops-budget-top"><strong>{stacks.find((item) => item.id === monitor.stack_id)?.name ?? monitor.stack_id}</strong><span className={`console-status ${statusClass(monitor.enabled ? "compliant" : "paused")}`}>{monitor.enabled ? "enabled" : "paused"}</span></div><p>Every {monitor.interval_minutes} minutes · next run {monitor.next_run_at ? new Date(monitor.next_run_at).toLocaleString() : "not scheduled"}</p></div>)}</div>}
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Assessment history</h2><p>Only bounded rule evidence and metadata are stored. Sensitive input values and Terraform before/after values are never returned by this API.</p></div><span className="console-count-pill">{assessments.length}</span></div>
          {assessments.length ? <div className="finops-signals">{assessments.map((item) => <div className="finops-signal" key={item.id}><div className="finops-budget-top"><strong>{stacks.find((stack) => stack.id === item.stack_id)?.name ?? item.stack_id}</strong><span className={`console-status ${statusClass(item.status)}`}>{item.status.replaceAll("_", " ")} · {item.posture_score}/100</span></div><p>{item.passed_count} passed · {item.warned_count} warnings · {item.failed_count} failed · {new Date(item.created_at).toLocaleString()}</p><button className="console-button secondary" type="button" onClick={() => void openAssessment(item)}>View assessment</button></div>)}</div> : <div className="console-empty-inline"><strong>No compliance assessments yet</strong><span>Run an assessment or enable a scheduled monitor for a managed stack.</span></div>}
        </section>
        {selectedAssessment && <section className="console-panel"><div className="console-panel-heading"><div><h2>Assessment findings</h2><p>{selectedAssessment.id} · {selectedAssessment.status} · score {selectedAssessment.posture_score}/100</p></div><button className="console-button secondary" type="button" onClick={() => { setSelectedAssessment(null); setFindings([]); }}>Close</button></div>
          {findings.length ? <div className="finops-signals">{findings.map((finding) => <div className="finops-signal" key={finding.id}><div className="finops-budget-top"><strong>{finding.rule_id} · {finding.category}</strong><span className={`console-status ${statusClass(finding.severity)}`}>{finding.severity} · {finding.status}</span></div><p>{finding.summary}</p><small>Evidence: {JSON.stringify(finding.evidence)}</small>{finding.status === "open" && <button className="console-button secondary" type="button" disabled={busy !== ""} onClick={() => void acknowledge(finding)}>{busy === finding.id ? "Saving…" : "Acknowledge"}</button>}</div>)}</div> : <div className="console-empty-inline"><strong>No open findings</strong><span>The completed assessment passed all recorded rules, or findings have not yet been generated.</span></div>}
        </section>}
        <section className="console-panel"><div className="console-panel-heading"><div><h2>Built-in control catalogue</h2><p>v0.18.0 deterministic checks for registered BYOC-managed stacks.</p></div><span className="console-count-pill">{rules.length}</span></div>
          <div className="finops-signals">{rules.map((rule) => <div className="finops-signal" key={rule.rule_id}><div className="finops-budget-top"><strong>{rule.title}</strong><span className={`console-status ${statusClass(rule.severity)}`}>{rule.severity}</span></div><p>{rule.description}</p><small>{rule.rule_id} · {rule.category}</small></div>)}</div>
        </section>
        <section className="console-note"><strong>Scope boundary:</strong> These controls assess BYOC target metadata, stack lifecycle, curated template usage, secret-shaped input key names and Terraform refresh-only drift. They do not inspect every cloud-native resource or establish CIS, SOC 2, ISO 27001, PCI DSS or other certification. Scheduled scans do not mutate resources, write Terraform state or run apply. Any corrective change remains subject to a separate reviewed plan and explicit approval.</section>
      </>}
    </main>
  );
}
