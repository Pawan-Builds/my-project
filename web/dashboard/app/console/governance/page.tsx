"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009";

type Stack = { id: string; name: string; target_id: string; status: string; template_key: string };
type Assessment = {
  id: string; stack_id: string; target_id: string; provider: string; status: string;
  risk_level: string; drift_count: number; created_at: string; completed_at: string | null;
  summary: { policy_evaluation?: { finding_count: number }; read_only?: boolean };
};
type Finding = {
  id: string; policy_key: string; severity: string; resource_address: string;
  resource_type: string; actions: string[]; summary: string; status: string;
};
type Proposal = { id: string; assessment_id: string; stack_id: string; rationale: string; proposed_action: string; status: string; created_at: string };
type Policy = {
  critical_on_destroy_drift: boolean; critical_on_replace_drift: boolean;
  require_review_for_sensitive_resources: boolean; require_acknowledgement_for_drift: boolean;
};

const DEFAULT_POLICY: Policy = {
  critical_on_destroy_drift: true,
  critical_on_replace_drift: true,
  require_review_for_sensitive_resources: true,
  require_acknowledgement_for_drift: true,
};

function badgeClass(value: string) {
  if (["no_drift", "succeeded", "acknowledged", "accepted", "dismissed"].includes(value)) return "success";
  if (["critical", "failed", "reconciliation_required", "open"].includes(value)) return "error";
  if (["queued", "running", "high", "medium", "proposed"].includes(value)) return "pending";
  return "neutral";
}

function idempotencyKey() {
  return globalThis.crypto?.randomUUID?.() ?? `gov-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function GovernancePage() {
  const { activeOrganization, activeOrgId } = useConsoleWorkspace();
  const canManagePolicy = ["owner", "admin"].includes(activeOrganization?.role ?? "");
  const { getAccessToken } = useAuth();
  const [stacks, setStacks] = useState<Stack[]>([]);
  const [assessments, setAssessments] = useState<Assessment[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [selectedStackId, setSelectedStackId] = useState("");
  const [selectedAssessment, setSelectedAssessment] = useState<Assessment | null>(null);
  const [findings, setFindings] = useState<Finding[]>([]);
  const [policy, setPolicy] = useState<Policy>(DEFAULT_POLICY);
  const [policyVersion, setPolicyVersion] = useState(1);
  const [rationale, setRationale] = useState("Review drift with the resource owner, compare the live cloud configuration with the approved change record, then create a fresh reviewed plan if a corrective change is required.");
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
      const [stackResult, assessmentResult, proposalResult, policyResult] = await Promise.all([
        api<{ items: Stack[] }>(`/v1/organizations/${activeOrgId}/provisioning/stacks`),
        api<{ items: Assessment[] }>(`/v1/organizations/${activeOrgId}/governance/assessments`),
        api<{ items: Proposal[] }>(`/v1/organizations/${activeOrgId}/governance/remediation-proposals`),
        api<{ policy: Policy; version: number }>(`/v1/organizations/${activeOrgId}/governance/policies`),
      ]);
      setStacks(stackResult.items ?? []);
      setAssessments(assessmentResult.items ?? []);
      setProposals(proposalResult.items ?? []);
      setPolicy(policyResult.policy ?? DEFAULT_POLICY);
      setPolicyVersion(policyResult.version ?? 1);
      setSelectedStackId((current) => (stackResult.items ?? []).some((item) => item.id === current) ? current : (stackResult.items?.[0]?.id ?? ""));
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load governance data"); }
    finally { setLoading(false); }
  }, [activeOrgId, api]);

  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (!activeOrgId) return;
    const hasActive = assessments.some((item) => ["queued", "running"].includes(item.status));
    if (!hasActive) return;
    const timer = window.setInterval(() => { void refresh(); }, 4000);
    return () => window.clearInterval(timer);
  }, [activeOrgId, assessments, refresh]);

  const selectedStack = useMemo(() => stacks.find((item) => item.id === selectedStackId) ?? null, [stacks, selectedStackId]);
  const openFindings = findings.filter((item) => item.status === "open");

  async function runScan() {
    if (!selectedStack) return;
    setBusy("scan"); setError(""); setNotice("");
    try {
      const result = await api<{ assessment: Assessment }>(`/v1/organizations/${activeOrgId}/governance/drift-scans`, {
        method: "POST", headers: { "Idempotency-Key": idempotencyKey() },
        body: JSON.stringify({ stack_id: selectedStack.id }),
      });
      setNotice(`Read-only drift assessment ${result.assessment.id} queued.`);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not queue drift assessment"); }
    finally { setBusy(""); }
  }

  async function savePolicy() {
    setBusy("policy"); setError(""); setNotice("");
    try {
      const result = await api<{ version: number }>(`/v1/organizations/${activeOrgId}/governance/policies`, {
        method: "PUT", body: JSON.stringify({ policy }),
      });
      setPolicyVersion(result.version);
      setNotice(`Governance policy saved as version ${result.version}.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save policy"); }
    finally { setBusy(""); }
  }

  async function openAssessment(assessment: Assessment) {
    setSelectedAssessment(assessment); setFindings([]); setError("");
    try {
      const result = await api<{ findings: Finding[] }>(`/v1/organizations/${activeOrgId}/governance/assessments/${assessment.id}`);
      setFindings(result.findings ?? []);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load assessment findings"); }
  }

  async function acknowledge(finding: Finding) {
    setBusy(`finding:${finding.id}`); setError("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/findings/${finding.id}/acknowledge`, { method: "POST" });
      if (selectedAssessment) await openAssessment(selectedAssessment);
      setNotice("Finding acknowledged. This records review; it does not change cloud resources.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not acknowledge finding"); }
    finally { setBusy(""); }
  }

  async function decideProposal(proposalId: string, decision: "accepted" | "dismissed") {
    setBusy(`proposal:${proposalId}`); setError(""); setNotice("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/remediation-proposals/${proposalId}/decision`, {
        method: "POST", body: JSON.stringify({ decision }),
      });
      setNotice(decision === "accepted" ? "Proposal accepted for manual operator follow-up. No cloud changes were executed." : "Proposal dismissed.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not update remediation proposal"); }
    finally { setBusy(""); }
  }

  async function proposeRemediation() {
    if (!selectedAssessment) return;
    setBusy("proposal"); setError(""); setNotice("");
    try {
      await api(`/v1/organizations/${activeOrgId}/governance/remediation-proposals`, {
        method: "POST", headers: { "Idempotency-Key": idempotencyKey() },
        body: JSON.stringify({ assessment_id: selectedAssessment.id, rationale }),
      });
      setNotice("Manual remediation proposal recorded. No cloud changes were executed.");
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create remediation proposal"); }
    finally { setBusy(""); }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">GOVERN · DETECT · REVIEW</div><h1>Governance & drift</h1><p>Assess Terraform-managed infrastructure across AWS, Azure and Google Cloud, evaluate guardrails and track human-reviewed remediation.</p></div>
        <button className="console-button secondary" type="button" disabled={loading} onClick={() => void refresh()}>{loading ? "Refreshing…" : "Refresh"}</button>
      </div>
      <div className="console-page-subheading"><span>Workspace: {activeOrganization?.name ?? "—"}</span><span className="console-status neutral">Read-only assessments · approval required for changes</span></div>
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}
      {!activeOrgId ? <section className="console-panel"><p>Select a workspace to use Governance.</p></section> : <>
        <section className="finops-metric-grid">
          <article className="console-panel finops-metric"><span className="console-metric-label">Stacks available</span><strong>{stacks.length}</strong><small>Provisioned or reconciliation-required stacks</small></article>
          <article className="console-panel finops-metric"><span className="console-metric-label">Drift assessments</span><strong>{assessments.length}</strong><small>Historical assessment records</small></article>
          <article className="console-panel finops-metric"><span className="console-metric-label">Recorded drift observations</span><strong>{assessments.reduce((total, item) => total + (item.status === "drift_detected" ? item.drift_count : 0), 0)}</strong><small>Current and historical drift observations</small></article>
          <article className="console-panel finops-metric"><span className="console-metric-label">Remediation proposals</span><strong>{proposals.filter((item) => item.status === "proposed").length}</strong><small>Awaiting administrator decision</small></article>
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Run drift assessment</h2><p>Uses Terraform refresh-only plans against the selected stack. The assessment does not apply the plan or write refreshed state.</p></div><span className="console-status success">Read-only</span></div>
          <div className="finops-form">
            <label>Managed stack<select value={selectedStackId} onChange={(event) => setSelectedStackId(event.target.value)}><option value="">Select a stack</option>{stacks.map((stack) => <option key={stack.id} value={stack.id}>{stack.name} · {stack.status}</option>)}</select></label>
            <div className="finops-wide console-studio-actions"><button className="console-button primary" type="button" disabled={!selectedStack || busy !== "" || !["deployed", "reconciliation_required", "plan_ready"].includes(selectedStack.status)} onClick={() => void runScan()}>{busy === "scan" ? "Queueing…" : "Run read-only drift scan"}</button><small>Only verified targets with existing managed stack state are eligible.</small></div>
          </div>
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Governance policy</h2><p>Workspace-level guardrails. Changes are versioned and audited; they classify findings and do not auto-remediate resources.</p></div><span className="console-count-pill">Version {policyVersion}</span></div>
          <div className="finops-signals">
            {([
              ["critical_on_destroy_drift", "Flag externally deleted resources as critical"],
              ["critical_on_replace_drift", "Flag resource replacements as critical"],
              ["require_review_for_sensitive_resources", "Require review for IAM, network, key and security-resource drift"],
              ["require_acknowledgement_for_drift", "Require explicit acknowledgement of drift findings"],
            ] as Array<[keyof Policy, string]>).map(([key, label]) => <label className="finops-budget-top" key={key}><span>{label}</span><input type="checkbox" checked={policy[key]} disabled={!canManagePolicy} onChange={(event) => setPolicy((current) => ({ ...current, [key]: event.target.checked }))}/></label>)}
          </div>
          <button className="console-button primary" type="button" disabled={busy !== "" || !canManagePolicy} onClick={() => void savePolicy()}>{busy === "policy" ? "Saving…" : "Save governance policy"}</button>
          {!canManagePolicy && <small>Only workspace owners and admins can change governance policy.</small>}
        </section>
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Assessment history</h2><p>Drift metadata only is retained. Terraform before/after values and saved refresh-only plan files are not stored in this service.</p></div><span className="console-count-pill">{assessments.length}</span></div>
          {assessments.length ? <div className="finops-signals">{assessments.map((assessment) => <div className="finops-signal" key={assessment.id}>
            <div className="finops-budget-top"><strong>{assessment.provider.toUpperCase()} · {stacks.find((item) => item.id === assessment.stack_id)?.name ?? assessment.stack_id}</strong><span className={`console-status ${badgeClass(assessment.risk_level === "none" ? assessment.status : assessment.risk_level)}`}>{assessment.risk_level} · {assessment.status}</span></div>
            <p>{assessment.drift_count} drifted resource(s) · {new Date(assessment.created_at).toLocaleString()}</p>
            <button className="console-button secondary" type="button" onClick={() => void openAssessment(assessment)}>View assessment</button>
          </div>)}</div> : <div className="console-empty-inline"><strong>No drift assessments yet</strong><span>Choose an eligible stack and run your first read-only scan.</span></div>}
        </section>
        {selectedAssessment && <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Assessment findings</h2><p>{selectedAssessment.id} · {selectedAssessment.provider.toUpperCase()} · {selectedAssessment.status}</p></div><button className="console-button secondary" type="button" onClick={() => { setSelectedAssessment(null); setFindings([]); }}>Close</button></div>
          {findings.length ? <div className="finops-signals">{findings.map((finding) => <div className="finops-signal" key={finding.id}>
            <div className="finops-budget-top"><strong>{finding.resource_address}</strong><span className={`console-status ${badgeClass(finding.severity)}`}>{finding.severity}</span></div>
            <p>{finding.summary}</p><small>{finding.resource_type} · actions: {finding.actions.join(", ") || "unknown"} · {finding.policy_key}</small>
            {finding.status === "open" && <button className="console-button secondary" type="button" disabled={busy !== ""} onClick={() => void acknowledge(finding)}>{busy === `finding:${finding.id}` ? "Saving…" : "Acknowledge finding"}</button>}
          </div>)}</div> : <div className="console-empty-inline"><strong>{selectedAssessment.status === "no_drift" ? "No drift detected" : "No findings available"}</strong><span>The refresh-only assessment found no drift or has not completed yet.</span></div>}
          {selectedAssessment.status === "drift_detected" && <div className="finops-form"><label className="finops-wide">Remediation rationale<textarea rows={4} value={rationale} onChange={(event) => setRationale(event.target.value)} minLength={12} maxLength={1000}/></label><button className="console-button primary finops-wide" type="button" disabled={busy !== ""} onClick={() => void proposeRemediation()}>{busy === "proposal" ? "Recording…" : "Create manual remediation proposal"}</button><small className="finops-wide">A proposal records an owner-reviewed next step only. It never changes cloud infrastructure. Any corrective change requires a new Terraform plan and the existing exact-hash approval/apply workflow.</small></div>}
        </section>}
        <section className="console-panel">
          <div className="console-panel-heading"><div><h2>Remediation proposals</h2><p>Manual follow-up records requiring an administrator decision.</p></div></div>
          {proposals.length ? <div className="finops-signals">{proposals.map((proposal) => <div className="finops-signal" key={proposal.id}><div className="finops-budget-top"><strong>{proposal.proposed_action.replaceAll("_", " ")}</strong><span className={`console-status ${badgeClass(proposal.status)}`}>{proposal.status}</span></div><p>{proposal.rationale}</p><small>{proposal.id} · {new Date(proposal.created_at).toLocaleString()}</small>{proposal.status === "proposed" && canManagePolicy && <div className="console-button-row"><button className="console-button primary" type="button" disabled={busy !== ""} onClick={() => void decideProposal(proposal.id, "accepted")}>{busy === `proposal:${proposal.id}` ? "Saving…" : "Accept for manual follow-up"}</button><button className="console-button secondary" type="button" disabled={busy !== ""} onClick={() => void decideProposal(proposal.id, "dismissed")}>Dismiss</button></div>}</div>)}</div> : <div className="console-empty-inline"><strong>No remediation proposals</strong><span>Create one from a drift assessment when an operator follow-up is needed.</span></div>}
        </section>
        <section className="console-note"><strong>Governance safety boundary:</strong> Drift detection is read-only and uses Terraform refresh-only plans. BYOC stores resource addresses, resource types and change actions only—not Terraform before/after values. Policy findings and remediation proposals never trigger cloud writes. Drift correction remains a human-operated task until a future release adds a dedicated remediation execution model with separate policies, exact-plan approval and rollback validation.</section>
      </>}
    </main>
  );
}
