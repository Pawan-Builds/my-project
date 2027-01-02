"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = {
  entitlements: process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003",
  github: process.env.NEXT_PUBLIC_GITHUB_API ?? "http://localhost:8005",
  pipelines: process.env.NEXT_PUBLIC_PIPELINES_API ?? "http://localhost:8006",
  infrastructure: process.env.NEXT_PUBLIC_INFRASTRUCTURE_API ?? "http://localhost:8008",
  provisioning: process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009",
  finops: process.env.NEXT_PUBLIC_ADVISOR_API ?? "http://localhost:8002",
};

type JsonObject = Record<string, unknown>;
type Probe = { data: JsonObject | null; error: string | null; status: number | null };
type CheckStatus = "ready" | "attention" | "blocked" | "not_configured" | "unknown";
type ReadinessCheck = {
  id: string;
  title: string;
  description: string;
  status: CheckStatus;
  evidence: string;
  actionLabel: string;
  actionHref: string;
};

type Report = {
  organization_id: string;
  generated_at: string;
  mode: "read_only_live_api_checks";
  checks: ReadinessCheck[];
};

function records(data: JsonObject | null, key = "items"): JsonObject[] {
  const value = data?.[key];
  return Array.isArray(value) ? value.filter((item): item is JsonObject => !!item && typeof item === "object") : [];
}

function textValue(value: unknown, fallback = "") {
  return typeof value === "string" ? value : fallback;
}

function countLabel(value: unknown) {
  return typeof value === "number" ? String(value) : "0";
}

function statusLabel(status: CheckStatus) {
  switch (status) {
    case "ready": return "Ready";
    case "attention": return "Needs attention";
    case "blocked": return "Plan / access required";
    case "not_configured": return "Not configured";
    default: return "Unable to verify";
  }
}

function statusClass(status: CheckStatus) {
  if (status === "ready") return "success";
  if (status === "attention" || status === "not_configured") return "pending";
  if (status === "blocked") return "error";
  return "neutral";
}

export default function OnboardingPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [checks, setChecks] = useState<ReadinessCheck[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [generatedAt, setGeneratedAt] = useState<string | null>(null);
  const requestGeneration = useRef(0);

  const request = useCallback(async (base: string, path: string): Promise<JsonObject> => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Sign in again.");
    const send = (accessToken: string) => fetch(`${base}${path}`, {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    const body = await response.json().catch(() => ({})) as JsonObject;
    if (!response.ok) {
      const detail = textValue(body.detail, `Service request failed (${response.status})`);
      const failure = new Error(detail) as Error & { status?: number };
      failure.status = response.status;
      throw failure;
    }
    return body;
  }, [getAccessToken]);

  const probe = useCallback(async (base: string, path: string): Promise<Probe> => {
    try {
      return { data: await request(base, path), error: null, status: 200 };
    } catch (caught) {
      const failure = caught as Error & { status?: number };
      return { data: null, error: failure.message, status: failure.status ?? null };
    }
  }, [request]);

  const refresh = useCallback(async () => {
    const generation = ++requestGeneration.current;
    if (!activeOrgId) {
      setChecks([]);
      setGeneratedAt(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    const org = encodeURIComponent(activeOrgId);
    try {
      const [usage, targets, stacks, installations, repositories, pipelineConfigs, pipelineRuns,
        inventory, finopsOverview, finopsBudgets, compliance, audit] = await Promise.all([
        probe(API.entitlements, `/v1/organizations/${org}/usage`),
        probe(API.provisioning, `/v1/organizations/${org}/provisioning/targets`),
        probe(API.provisioning, `/v1/organizations/${org}/provisioning/stacks`),
        probe(API.github, `/v1/organizations/${org}/github/installations`),
        probe(API.github, `/v1/organizations/${org}/github/repositories`),
        probe(API.pipelines, `/v1/organizations/${org}/pipelines/configs`),
        probe(API.pipelines, `/v1/organizations/${org}/pipeline-runs?limit=10`),
        probe(API.infrastructure, `/v1/organizations/${org}/infrastructure/inventory?limit=100`),
        probe(API.finops, `/v1/finops/overview?org_id=${org}`),
        probe(API.finops, `/v1/finops/budgets?org_id=${org}`),
        probe(API.provisioning, `/v1/organizations/${org}/governance/compliance/posture`),
        probe(API.provisioning, `/v1/organizations/${org}/provisioning/audit/integrity?limit=10000`),
      ]);

      if (generation !== requestGeneration.current) return;

      const next: ReadinessCheck[] = [];
      const failureState = (result: Probe): CheckStatus => result.status === 402 || result.status === 403 ? "blocked" : "unknown";
      const failureEvidence = (result: Probe) => result.status === 402 || result.status === 403
        ? "The live API denied access for the current plan or role. Review entitlements and workspace permissions."
        : result.error ?? "The service did not return a verifiable response.";

      if (!usage.data) {
        next.push({ id: "subscription", title: "Paid workspace entitlement", description: "A verified paid subscription unlocks premium cloud operations.", status: failureState(usage), evidence: failureEvidence(usage), actionLabel: "Review billing", actionHref: "/console/billing" });
      } else {
        const entitlement = (usage.data.entitlement ?? {}) as JsonObject;
        const billing = (usage.data.billing ?? {}) as JsonObject;
        const active = entitlement.is_active === true && billing.subscription_status === "active";
        const plan = textValue(entitlement.plan, textValue(usage.data.plan, "Unknown plan"));
        next.push({
          id: "subscription", title: "Paid workspace entitlement", description: "A verified paid subscription unlocks premium cloud operations.",
          status: active ? "ready" : "blocked",
          evidence: active ? `${plan} subscription is active; premium access is reported by the entitlement API.` : `${plan} is not currently reported as an active paid subscription. Public catalogue and free workspace access remain available.`,
          actionLabel: active ? "View billing" : "Choose a plan", actionHref: active ? "/console/billing" : "/pricing",
        });
      }

      const targetItems = records(targets.data);
      const verifiedTargets = targetItems.filter((item) => item.status === "verified");
      next.push({ id: "cloud_target", title: "Customer cloud account", description: "Connect and verify at least one customer-owned AWS, Azure or GCP target.", status: !targets.data ? failureState(targets) : verifiedTargets.length ? "ready" : targetItems.length ? "attention" : "not_configured", evidence: !targets.data ? failureEvidence(targets) : `${countLabel(verifiedTargets.length)} verified target(s) out of ${countLabel(targetItems.length)} registered. BYOC does not own or pay for these cloud resources.`, actionLabel: "Manage cloud targets", actionHref: "/console/provisioning" });

      const stackItems = records(stacks.data);
      const deployedStacks = stackItems.filter((item) => item.status === "deployed");
      const failedStacks = stackItems.filter((item) => ["failed", "reconciliation_required"].includes(textValue(item.status)));
      next.push({ id: "first_workload", title: "First infrastructure deployment", description: "Complete a reviewed Terraform plan and verify the resulting resources.", status: !stacks.data ? failureState(stacks) : deployedStacks.length ? "ready" : failedStacks.length ? "attention" : "not_configured", evidence: !stacks.data ? failureEvidence(stacks) : `${countLabel(deployedStacks.length)} deployed stack(s), ${countLabel(failedStacks.length)} failed or reconciliation-required stack(s), ${countLabel(stackItems.length)} total.`, actionLabel: "Open provisioning", actionHref: "/console/provisioning" });

      const repoItems = records(repositories.data);
      const selectedRepos = repoItems.filter((item) => item.available === true && item.selected === true && item.archived !== true);
      const installItems = records(installations.data);
      next.push({ id: "source_control", title: "Source control integration", description: "Install the GitHub App and select at least one repository for the workspace.", status: !repositories.data || !installations.data ? failureState(!repositories.data ? repositories : installations) : selectedRepos.length ? "ready" : "not_configured", evidence: !repositories.data || !installations.data ? failureEvidence(!repositories.data ? repositories : installations) : `${countLabel(installItems.length)} installation(s), ${countLabel(selectedRepos.length)} active selected repository(ies).`, actionLabel: "Connect GitHub", actionHref: "/console/integrations" });

      const configItems = records(pipelineConfigs.data);
      const enabledConfigs = configItems.filter((item) => item.enabled === true);
      const runItems = records(pipelineRuns.data);
      const successfulRuns = runItems.filter((item) => ["succeeded", "success"].includes(textValue(item.status).toLowerCase()));
      next.push({ id: "delivery_pipeline", title: "Application delivery pipeline", description: "Enable a real delivery configuration and complete a successful pipeline run.", status: !pipelineConfigs.data || !pipelineRuns.data ? failureState(!pipelineConfigs.data ? pipelineConfigs : pipelineRuns) : successfulRuns.length ? "ready" : enabledConfigs.length ? "attention" : "not_configured", evidence: !pipelineConfigs.data || !pipelineRuns.data ? failureEvidence(!pipelineConfigs.data ? pipelineConfigs : pipelineRuns) : `${countLabel(enabledConfigs.length)} enabled configuration(s), ${countLabel(successfulRuns.length)} successful run(s) in the latest ${countLabel(runItems.length)} returned run(s).`, actionLabel: "Configure pipelines", actionHref: "/console/pipelines" });

      const finopsData = (finopsOverview.data?.data_coverage ?? {}) as JsonObject;
      const budgetItems = records(finopsBudgets.data);
      const activeBudgets = budgetItems.filter((item) => item.active === true);
      const currencies = records(finopsOverview.data, "actual_spend_by_currency");
      const observedCount = Number(finopsData.observation_count ?? 0);
      const finopsReady = observedCount > 0 && activeBudgets.length > 0;
      next.push({ id: "finops", title: "FinOps spend and budgets", description: "Import source-labelled cloud spend and configure matching budgets for cost-aware approvals.", status: !finopsOverview.data || !finopsBudgets.data ? failureState(!finopsOverview.data ? finopsOverview : finopsBudgets) : finopsReady ? "ready" : "attention", evidence: !finopsOverview.data || !finopsBudgets.data ? failureEvidence(!finopsOverview.data ? finopsOverview : finopsBudgets) : `${countLabel(observedCount)} daily observations across ${countLabel(currencies.length)} currency group(s); ${countLabel(activeBudgets.length)} active budget(s). Currency totals are not converted or combined.`, actionLabel: "Open FinOps", actionHref: "/console/finops" });

      const complianceCount = Number(compliance.data?.assessed_stack_count ?? 0);
      const nonCompliantCount = Number(compliance.data?.non_compliant_count ?? 0) + Number(compliance.data?.attention_required_count ?? 0) + Number(compliance.data?.failed_assessment_count ?? 0);
      next.push({ id: "compliance", title: "Governance and compliance posture", description: "Run assessments for deployed stacks and resolve findings before production rollout.", status: !compliance.data ? failureState(compliance) : complianceCount === 0 ? "not_configured" : nonCompliantCount === 0 ? "ready" : "attention", evidence: !compliance.data ? failureEvidence(compliance) : `${countLabel(complianceCount)} assessed stack(s); ${countLabel(nonCompliantCount)} stack assessment(s) require attention or have failed. This is a live posture snapshot, not a certification.`, actionLabel: "Review compliance", actionHref: "/console/compliance" });

      next.push({ id: "audit", title: "Audit-chain integrity", description: "Verify the provisioning audit history before inviting a production customer.", status: !audit.data ? failureState(audit) : audit.data.verified === true ? "ready" : "attention", evidence: !audit.data ? failureEvidence(audit) : `Integrity status: ${textValue(audit.data.status, "unknown")}; ${countLabel(audit.data.checked_count)} events checked; ${countLabel(audit.data.total_chained_count)} chained events.`, actionLabel: "Open audit logs", actionHref: "/console/audit-logs" });

      const inventoryItems = records(inventory.data);
      next.push({ id: "discovery", title: "Existing infrastructure inventory", description: "For existing environments, complete read-only discovery before assessing adoption or migration.", status: !inventory.data ? failureState(inventory) : inventoryItems.length ? "ready" : "not_configured", evidence: !inventory.data ? failureEvidence(inventory) : `${countLabel(inventoryItems.length)} resource(s) returned by the live inventory API. Zero resources may simply mean discovery has not been run yet.`, actionLabel: "Open infrastructure inventory", actionHref: "/console/infrastructure" });

      setChecks(next);
      setGeneratedAt(new Date().toISOString());
    } catch (caught) {
      if (generation === requestGeneration.current) {
        setError(caught instanceof Error ? caught.message : "Could not evaluate customer launch readiness");
      }
    } finally {
      if (generation === requestGeneration.current) setLoading(false);
    }
  }, [activeOrgId, probe]);

  useEffect(() => {
    void refresh();
    return () => { requestGeneration.current += 1; };
  }, [refresh]);

  const summary = useMemo(() => ({
    ready: checks.filter((item) => item.status === "ready").length,
    attention: checks.filter((item) => ["attention", "not_configured"].includes(item.status)).length,
    blocked: checks.filter((item) => ["blocked", "unknown"].includes(item.status)).length,
  }), [checks]);

  const report: Report | null = activeOrgId && generatedAt ? {
    organization_id: activeOrgId,
    generated_at: generatedAt,
    mode: "read_only_live_api_checks",
    checks,
  } : null;

  function downloadReport() {
    if (!report) return;
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const url = window.URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `byoc-launch-readiness-${activeOrgId}.json`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
  }

  const finalReadiness = checks.length > 0 && checks.every((item) => item.status === "ready");

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">CUSTOMER ONBOARDING · PRODUCTION READINESS</div>
          <h1>Launch readiness</h1>
          <p>Live, read-only checks across this workspace's billing, cloud, delivery, FinOps, governance and audit services.</p>
        </div>
        <div className="console-inline-actions">
          <button className="console-button secondary" disabled={loading || !activeOrgId} onClick={() => void refresh()}>{loading ? "Checking…" : "Refresh checks"}</button>
          <button className="console-button primary" disabled={!report || loading} onClick={downloadReport}>Download readiness report</button>
        </div>
      </div>

      {!activeOrgId && <div className="console-global-alert error">Select a workspace to check its readiness.</div>}
      {error && <div className="console-global-alert error">{error}</div>}
      {report && <div className="console-notice-card">
        <div className="console-kicker">ACTIVE WORKSPACE</div>
        <strong>{activeOrganization?.name ?? activeOrgId}</strong>
        <p className="console-help">Generated {new Date(generatedAt ?? "").toLocaleString()}. Results are derived from live APIs and are not stored as a readiness certification.</p>
      </div>}

      <section className="console-metric-grid" aria-label="Launch readiness summary">
        <article className="console-metric-card"><span className="console-metric-label">Ready</span><strong>{loading ? "—" : summary.ready}</strong><span className="console-metric-note">Checks verified live</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Attention</span><strong>{loading ? "—" : summary.attention}</strong><span className="console-metric-note">Setup or remediation needed</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Blocked / unknown</span><strong>{loading ? "—" : summary.blocked}</strong><span className="console-metric-note">Access or service response unavailable</span></article>
        <article className="console-metric-card"><span className="console-metric-label">Overall</span><strong className="metric-word">{loading ? "Checking" : finalReadiness ? "Ready to pilot" : "In progress"}</strong><span className="console-metric-note">A checklist, not a guarantee of production safety</span></article>
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">LIVE CUSTOMER CHECKLIST</div><h2>Workspace launch gates</h2></div><span className="console-count-pill">{checks.length} checks</span></div>
        <p className="console-help">Every status below comes from a real authenticated service response. An empty result is treated as setup work, not a successful check. Some checks may be unavailable until the selected plan includes the feature.</p>
        {loading && <p className="console-empty-state">Checking workspace services…</p>}
        {!loading && checks.map((item) => <article className="console-notice-card" key={item.id}>
          <div className="console-section-heading"><div><strong>{item.title}</strong><p className="console-help">{item.description}</p></div><span className={`console-status ${statusClass(item.status)}`}>{statusLabel(item.status)}</span></div>
          <p>{item.evidence}</p>
          <Link href={item.actionHref}>{item.actionLabel} →</Link>
        </article>)}
        {!loading && !checks.length && activeOrgId && <p className="console-empty-state">No checks completed. Refresh to query the live services.</p>}
      </section>

      <section className="console-section-card">
        <div className="console-kicker">HOW TO USE THIS REPORT</div>
        <h2>Run a controlled customer pilot</h2>
        <p>Use this checklist to agree on scope with the customer: verify their cloud account, connect source control, run a reviewed deployment, import actual spend, set budgets and examine audit evidence. Keep cloud ownership and provider billing with the customer.</p>
        <p className="console-help">A green checklist does not mean the platform is SOC 2 certified, that a cloud bill is guaranteed, or that every customer's application is secure. Complete your own security review, customer acceptance, backup/restore rehearsal and operational runbook before production.</p>
        <div className="console-inline-actions">
          <Link className="console-button secondary" href="/console/provisioning">Provisioning</Link>
          <Link className="console-button secondary" href="/console/finops">FinOps</Link>
          <Link className="console-button secondary" href="/console/compliance">Compliance posture</Link>
          <Link className="console-button secondary" href="/console/audit-logs">Audit logs</Link>
        </div>
      </section>
    </main>
  );
}
