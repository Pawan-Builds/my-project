"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const FINOPS_API = process.env.NEXT_PUBLIC_ADVISOR_API ?? "http://localhost:8002";

type Budget = {
  id: string; name: string; provider: string; account_id: string | null; region: string | null;
  currency: string; monthly_limit: number; thresholds_pct: number[]; active: boolean;
  actual_month_to_date: number; percent_used: number; forecast_month_end: number | null;
  forecast_over_limit: boolean; observed_days: number; forecast_minimum_days: number;
};
type Signal = { id: string; type: string; severity: string; title: string; summary: string; status: string; created_at: string };
type Recommendation = { id: string; type: string; priority: string; title: string; basis: string; action: string; estimated_savings: number | null };
type AllocationGroupBy = "service" | "account" | "region" | "tag";
type AllocationReport = {
  group_by: AllocationGroupBy;
  tag_key: string | null;
  provider_filter: string | null;
  period: { start: string; end: string };
  observation_count: number;
  line_item_count: number;
  observed_days: number;
  groups: Array<{ provider: string; currency: string; dimension_value: string; amount: number }>;
  currency_reconciliation: Array<{ currency: string; actual_spend: number; line_item_allocated: number; reconciliation_delta: number }>;
  methodology: string;
};
type Overview = {
  period: { start: string; observed_through: string; month_end: string };
  actual_spend_by_currency: Array<{ currency: string; actual_month_to_date: number }>;
  actual_spend_by_provider: Array<{ provider: string; currency: string; actual_month_to_date: number }>;
  daily_trend: Array<{ provider: string; currency: string; date: string; amount: number }>;
  service_breakdown: Array<{ provider: string; currency: string; service_code: string; amount: number }>;
  budgets: Budget[]; signals: Signal[]; recommendations: Recommendation[];
  data_coverage: { observed_days: number; observation_count: number; forecast_minimum_days: number; last_imported_at: string | null; message: string };
};

type ApiResult<T> = T;

export default function FinOpsPage() {
  const { activeOrganization, activeOrgId } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [budgetName, setBudgetName] = useState("Production monthly budget");
  const [provider, setProvider] = useState("aws");
  const [accountId, setAccountId] = useState("");
  const [region, setRegion] = useState("all");
  const [currency, setCurrency] = useState("USD");
  const [monthlyLimit, setMonthlyLimit] = useState("500");
  const [thresholds, setThresholds] = useState("50,80,100");
  const [importJson, setImportJson] = useState("");
  const [allocationGroupBy, setAllocationGroupBy] = useState<AllocationGroupBy>("service");
  const [allocationTagKey, setAllocationTagKey] = useState("team");
  const [allocationReport, setAllocationReport] = useState<AllocationReport | null>(null);

  const loadOverview = useCallback(async () => {
    if (!activeOrgId) { setOverview(null); return; }
    setLoading(true); setError("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your session expired. Sign in again.");
      const request = (accessToken: string) => fetch(`${FINOPS_API}/v1/finops/overview?org_id=${encodeURIComponent(activeOrgId)}`, {
        headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
      });
      let response = await request(token);
      if (response.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (token) response = await request(token);
      }
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? `FinOps could not be loaded (${response.status})`);
      setOverview(body as Overview);
      setAllocationReport(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load FinOps data");
    } finally { setLoading(false); }
  }, [activeOrgId, getAccessToken]);

  useEffect(() => { void loadOverview(); }, [loadOverview]);
  useEffect(() => {
    if (!activeOrgId) return;
    const today = new Date().toISOString().slice(0, 10);
    setImportJson(JSON.stringify({
      org_id: activeOrgId, provider: "aws", account_id: "123456789012", region: "all",
      observed_on: today, currency: "USD", total_amount: "0.00",
      source_name: "Customer Cost and Usage export",
      line_items: [{ service_code: "AmazonEC2", amount: "0.00", usage_quantity: "0", usage_unit: "unit", tags: {} }],
    }, null, 2));
  }, [activeOrgId]);

  async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
    let token = await getAccessToken();
    if (!token) throw new Error("Your session expired. Sign in again.");
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${token}`);
    if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
    const request = (accessToken: string) => {
      const requestHeaders = new Headers(headers);
      requestHeaders.set("Authorization", `Bearer ${accessToken}`);
      return fetch(`${FINOPS_API}${path}`, { ...init, headers: requestHeaders });
    };
    let response = await request(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await request(token);
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail ?? `Request failed (${response.status})`);
    return body as T;
  }

  async function createBudget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy("budget"); setError(""); setNotice("");
    try {
      const thresholdsPct = thresholds.split(",").map((part) => Number(part.trim())).filter((value) => Number.isFinite(value));
      await apiFetch<Budget>("/v1/finops/budgets", { method: "POST", body: JSON.stringify({
        org_id: activeOrgId, name: budgetName, provider, account_id: accountId.trim() || null,
        region: region.trim() || null, currency, monthly_limit: monthlyLimit, thresholds_pct: thresholdsPct,
      }) });
      setNotice("Budget created. Budget signals will be generated when imported spend reaches the configured thresholds.");
      await loadOverview();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create budget"); }
    finally { setBusy(""); }
  }

  async function importSpend(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy("import"); setError(""); setNotice("");
    try {
      const parsed: unknown = JSON.parse(importJson);
      if (!parsed || typeof parsed !== "object") throw new Error("Import must be a JSON object or array of daily observations.");
      let observations: Array<Record<string, unknown>>;
      if (Array.isArray(parsed)) observations = parsed as Array<Record<string, unknown>>;
      else if ("observations" in parsed && Array.isArray((parsed as { observations?: unknown }).observations)) observations = (parsed as { observations: Array<Record<string, unknown>> }).observations;
      else observations = [parsed as Record<string, unknown>];
      if (observations.length < 1 || observations.length > 400) throw new Error("Import must contain between 1 and 400 daily observations.");
      let imported = 0;
      let unchanged = 0;
      for (const observation of observations) {
        const body = { ...observation, org_id: activeOrgId };
        const result = await apiFetch<{ status: string }>("/v1/finops/spend/daily", {
          method: "POST", body: JSON.stringify(body),
        });
        if (result.status === "already_imported") unchanged += 1;
        else imported += 1;
      }
      setNotice(`Spend import completed: ${imported} imported or corrected, ${unchanged} unchanged.`);
      await loadOverview();
    } catch (err) { setError(err instanceof Error ? err.message : "Import failed. Check the JSON format and spend reconciliation."); }
    finally { setBusy(""); }
  }

  async function exportSpendCsv() {
    if (!activeOrgId || !overview) return;
    setBusy("export"); setError(""); setNotice("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your session expired. Sign in again.");
      const query = new URLSearchParams({
        org_id: activeOrgId,
        start_date: overview.period.start,
        end_date: overview.period.observed_through,
      });
      const request = (accessToken: string) => fetch(`${FINOPS_API}/v1/finops/spend/export.csv?${query.toString()}`, {
        headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
      });
      let response = await request(token);
      if (response.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (token) response = await request(token);
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `CSV export failed (${response.status})`);
      }
      const blob = await response.blob();
      if (!blob.type.includes("text/csv")) throw new Error("The FinOps service returned an unexpected export format.");
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = `byoc-finops-spend-${overview.period.start}-to-${overview.period.observed_through}.csv`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
      setNotice("CSV export downloaded. The export event was recorded in the workspace audit log.");
    } catch (err) { setError(err instanceof Error ? err.message : "Could not export FinOps spend"); }
    finally { setBusy(""); }
  }

  async function loadAllocationReport() {
    if (!activeOrgId || !overview) return;
    setBusy("allocation"); setError(""); setNotice("");
    try {
      const query = new URLSearchParams({
        org_id: activeOrgId,
        start_date: overview.period.start,
        end_date: overview.period.observed_through,
        group_by: allocationGroupBy,
      });
      if (allocationGroupBy === "tag") query.set("tag_key", allocationTagKey.trim());
      const report = await apiFetch<AllocationReport>(`/v1/finops/allocations?${query.toString()}`, { cache: "no-store" });
      setAllocationReport(report);
      setNotice("Cost allocation report refreshed. Access was recorded in the workspace audit log.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the cost allocation report");
    } finally { setBusy(""); }
  }

  async function acknowledgeSignal(signalId: string) {
    setBusy(`signal:${signalId}`); setError("");
    try {
      await apiFetch(`/v1/finops/signals/${encodeURIComponent(signalId)}/acknowledge?org_id=${encodeURIComponent(activeOrgId)}`, { method: "POST" });
      setNotice("Signal acknowledged.");
      await loadOverview();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not acknowledge signal"); }
    finally { setBusy(""); }
  }

  const trendMax = useMemo(() => Math.max(1, ...(overview?.daily_trend.map((row) => row.amount) ?? [1])), [overview]);
  const openSignals = overview?.signals.filter((signal) => signal.status === "open") ?? [];

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">MEASURE · CONTROL · OPTIMIZE</div><h1>FinOps & budgets</h1><p>Understand actual cloud spend, protect monthly budgets and review evidence-based optimization signals.</p></div>
        <div className="console-studio-actions">
          <button className="console-button secondary" type="button" onClick={() => void exportSpendCsv()} disabled={!overview || busy !== ""}>{busy === "export" ? "Exporting…" : "Export current period CSV"}</button>
          <button className="console-button secondary" type="button" onClick={() => void loadOverview()} disabled={loading}>{loading ? "Refreshing…" : "Refresh data"}</button>
        </div>
      </div>
      <div className="console-page-subheading"><span>Workspace: {activeOrganization?.name ?? "—"}</span><span className="console-status neutral">Imported spend · read-only insights</span></div>
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {notice && <div className="console-alert success" role="status">{notice}</div>}
      {!activeOrgId ? <section className="console-panel"><p>Select or create a workspace before using FinOps.</p></section> : <>
        <section className="finops-metric-grid">
          {(overview?.actual_spend_by_currency ?? []).length === 0 ? <article className="console-panel finops-metric"><span className="console-metric-label">Actual spend this month</span><strong>Not imported</strong><small>Import daily provider cost observations to begin reporting.</small></article> : overview?.actual_spend_by_currency.map((item) => <article className="console-panel finops-metric" key={item.currency}><span className="console-metric-label">Month-to-date · {item.currency}</span><strong>{item.currency} {item.actual_month_to_date.toLocaleString(undefined, { maximumFractionDigits: 2 })}</strong><small>Actual imported spend · not a forecast</small></article>)}
          <article className="console-panel finops-metric"><span className="console-metric-label">Active budgets</span><strong>{overview?.budgets.filter((budget) => budget.active).length ?? "—"}</strong><small>Across the selected workspace</small></article>
          <article className="console-panel finops-metric"><span className="console-metric-label">Open signals</span><strong>{openSignals.length}</strong><small>Budget thresholds and observed anomalies</small></article>
        </section>

        <section className="finops-main-grid">
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Monthly budgets</h2><p>Budgets are scoped by provider, account and optionally region.</p></div><span className="console-count-pill">{overview?.budgets.length ?? 0}</span></div>
            {overview?.budgets.length ? <div className="finops-budget-list">{overview.budgets.map((budget) => <div className="finops-budget-row" key={budget.id}>
              <div className="finops-budget-top"><div><strong>{budget.name}</strong><small>{budget.provider.toUpperCase()} · {budget.account_id ?? "All accounts"} · {budget.region ?? "All regions"}</small></div><span className={`console-status ${budget.forecast_over_limit ? "error" : budget.active ? "success" : "neutral"}`}>{budget.active ? budget.forecast_over_limit ? "Forecast over budget" : "Active" : "Paused"}</span></div>
              <div className="finops-budget-amount"><strong>{budget.currency} {budget.actual_month_to_date.toLocaleString(undefined, { maximumFractionDigits: 2 })}</strong><span>of {budget.currency} {budget.monthly_limit.toLocaleString(undefined, { maximumFractionDigits: 2 })}</span></div>
              <div className="finops-progress"><span style={{ width: `${Math.min(100, Math.max(0, budget.percent_used))}%` }}/></div>
              <div className="finops-budget-meta"><span>{budget.percent_used.toFixed(1)}% used · alerts at {budget.thresholds_pct.join(" / ")}%</span><span>{budget.forecast_month_end == null ? `Forecast needs ${budget.forecast_minimum_days} observed days (${budget.observed_days} available)` : `Month-end forecast: ${budget.currency} ${budget.forecast_month_end.toFixed(2)}`}</span></div>
            </div>)}</div> : <div className="console-empty-inline"><strong>No budgets created yet</strong><span>Create a monthly cap to generate threshold alerts as spend data arrives.</span></div>}
          </article>
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Daily spend trend</h2><p>Only reported observations are plotted. Missing dates are not treated as zero.</p></div></div>
            {overview?.daily_trend.length ? <div className="finops-trend-list">{overview.daily_trend.slice(-14).map((row) => <div className="finops-trend-row" key={`${row.provider}:${row.currency}:${row.date}`}><span>{row.date.slice(5)}</span><div className="finops-trend-track"><i style={{ width: `${Math.max(2, row.amount / trendMax * 100)}%` }}/></div><strong>{row.currency} {row.amount.toFixed(2)}</strong></div>)}</div> : <div className="console-empty-inline"><strong>No spend history</strong><span>Import daily cost observations to populate this trend.</span></div>}
            <p className="finops-coverage">{overview?.data_coverage.message ?? "Spend coverage information will appear after the first import."}</p>
          </article>
        </section>

        <section className="console-panel finops-allocation-panel">
          <div className="console-panel-heading">
            <div><h2>Cost allocation & showback</h2><p>Attribute imported line-item spend to services, accounts, regions or provider-supplied resource tags.</p></div>
            <span className="console-status neutral">Read-only report</span>
          </div>
          <div className="finops-form">
            <label>Group costs by
              <select value={allocationGroupBy} onChange={(event) => { setAllocationGroupBy(event.target.value as AllocationGroupBy); setAllocationReport(null); }}>
                <option value="service">Cloud service</option>
                <option value="account">Cloud account / subscription / project</option>
                <option value="region">Region</option>
                <option value="tag">Resource tag</option>
              </select>
            </label>
            {allocationGroupBy === "tag" && <label>Resource tag key
              <input value={allocationTagKey} onChange={(event) => { setAllocationTagKey(event.target.value); setAllocationReport(null); }} minLength={1} maxLength={64} required placeholder="team or cost-center"/>
            </label>}
            <div className="console-studio-actions">
              <button className="console-button primary" type="button" onClick={() => void loadAllocationReport()} disabled={!overview || busy !== "" || (allocationGroupBy === "tag" && !allocationTagKey.trim())}>
                {busy === "allocation" ? "Building report…" : "Generate showback report"}
              </button>
            </div>
          </div>
          {allocationReport ? <>
            <p className="finops-coverage">{allocationReport.period.start} to {allocationReport.period.end} · {allocationReport.observation_count} daily observations · {allocationReport.line_item_count} line items · {allocationReport.observed_days} observed days</p>
            {allocationReport.currency_reconciliation.length > 0 && <div className="finops-metric-grid">
              {allocationReport.currency_reconciliation.map((item) => <article className="console-panel finops-metric" key={item.currency}>
                <span className="console-metric-label">Actual · {item.currency}</span>
                <strong>{item.actual_spend.toLocaleString(undefined, { maximumFractionDigits: 4 })}</strong>
                <small>Allocated {item.line_item_allocated.toLocaleString(undefined, { maximumFractionDigits: 4 })} · delta {item.reconciliation_delta.toLocaleString(undefined, { maximumFractionDigits: 4 })}</small>
              </article>)}
            </div>}
            {allocationReport.groups.length ? <div className="finops-signals">
              {allocationReport.groups.map((item) => <div className="finops-recommendation" key={`${item.provider}:${item.currency}:${item.dimension_value}`}>
                <div className="finops-budget-top"><strong>{item.dimension_value}</strong><span className="console-status neutral">{item.provider.toUpperCase()} · {item.currency}</span></div>
                <strong>{item.currency} {item.amount.toLocaleString(undefined, { maximumFractionDigits: 4 })}</strong>
              </div>)}
            </div> : <div className="console-empty-inline"><strong>No allocation rows in this period</strong><span>Import reconciled spend line items to generate a showback report.</span></div>}
            <p className="finops-coverage">{allocationReport.methodology}</p>
          </> : <div className="console-empty-inline"><strong>No showback report generated</strong><span>Choose a grouping dimension and generate a report for the current reporting period. Resource tag grouping places missing tag values in an explicit “(untagged)” group.</span></div>}
        </section>

        <section className="finops-main-grid">
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Create a budget</h2><p>Only workspace owners and admins can create or change budget policies.</p></div></div>
            <form className="finops-form" onSubmit={(event) => void createBudget(event)}>
              <label>Budget name<input value={budgetName} onChange={(event) => setBudgetName(event.target.value)} minLength={2} maxLength={120} required/></label>
              <label>Provider<select value={provider} onChange={(event) => setProvider(event.target.value)}><option value="aws">AWS</option><option value="azure">Azure</option><option value="gcp">Google Cloud</option></select></label>
              <label>Account / subscription / project ID<input value={accountId} onChange={(event) => setAccountId(event.target.value)} placeholder={provider === "aws" ? "12-digit account ID" : provider === "azure" ? "Subscription UUID" : "Google Cloud project ID"}/></label>
              <label>Region<input value={region} onChange={(event) => setRegion(event.target.value)} placeholder="all"/></label>
              <label>Currency<select value={currency} onChange={(event) => setCurrency(event.target.value)}><option>USD</option><option>INR</option><option>EUR</option><option>GBP</option><option>AUD</option><option>CAD</option></select></label>
              <label>Monthly limit<input type="number" value={monthlyLimit} onChange={(event) => setMonthlyLimit(event.target.value)} min="0.01" max="1000000000000" step="0.01" required/></label>
              <label className="finops-wide">Alert thresholds (%)<input value={thresholds} onChange={(event) => setThresholds(event.target.value)} placeholder="50,80,100" required/><small>Comma-separated values from 1 to 100, for example 50,80,100.</small></label>
              <button className="console-button primary finops-wide" type="submit" disabled={busy !== ""}>{busy === "budget" ? "Creating…" : "Create monthly budget"}</button>
            </form>
          </article>
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Import daily actual spend</h2><p>Import customer-authorized AWS, Azure or Google Cloud billing data. Provider credentials stay in your own cloud CLI session.</p></div><span className="console-status pending">Customer-supplied data</span></div>
            <form onSubmit={(event) => void importSpend(event)}>
              <label className="finops-import-label">Daily observation JSON<textarea className="finops-json" value={importJson} onChange={(event) => setImportJson(event.target.value)} rows={15} spellCheck={false}/></label>
              <div className="console-studio-actions"><button className="console-button primary" type="submit" disabled={busy !== ""}>{busy === "import" ? "Importing…" : "Import spend observation"}</button></div>
            </form>
            <p className="finops-coverage">Paste one daily JSON object or an array of up to 400 observations. Export helpers are available for AWS Cost Explorer, Azure Cost Management and Google Cloud Billing BigQuery; the authenticated CLI importer can also send these files directly over HTTPS. The active workspace ID is applied by the dashboard. Line items must reconcile to each day's total. Corrected dates replace prior observations; identical imports are idempotent. See docs/operations/finops-provider-import-v038.md for provider access and safe import commands.</p>
          </article>
        </section>

        <section className="finops-main-grid">
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Optimization recommendations</h2><p>Prioritized investigation steps based on imported cost evidence.</p></div><span className="console-count-pill">{overview?.recommendations.length ?? 0}</span></div>
            {overview?.recommendations.length ? <div className="finops-signals">{overview.recommendations.map((item) => <div className="finops-recommendation" key={item.id}><div className="finops-budget-top"><strong>{item.title}</strong><span className={`console-status ${item.priority === "high" ? "error" : "pending"}`}>{item.priority}</span></div><p>{item.basis}</p><small>{item.action}</small><span className="finops-no-savings">Savings are not estimated without verified utilization and pricing evidence.</span></div>)}</div> : <div className="console-empty-inline"><strong>No recommendations yet</strong><span>Recommendations appear when there is enough imported cost evidence.</span></div>}
          </article>
          <article className="console-panel">
            <div className="console-panel-heading"><div><h2>Budget alerts & cost signals</h2><p>Signals refresh with corrected spend, resolve when conditions clear and reopen if triggered again.</p></div><span className="console-count-pill">{openSignals.length}</span></div>
            {overview?.signals.length ? <div className="finops-signals">{overview.signals.slice(0, 30).map((signal) => <div className="finops-signal" key={signal.id}><div className="finops-budget-top"><strong>{signal.title}</strong><span className={`console-status ${signal.status === "resolved" || signal.status === "acknowledged" ? "neutral" : signal.severity === "critical" ? "error" : "pending"}`}>{signal.status === "resolved" ? "Resolved" : signal.status === "acknowledged" ? "Acknowledged" : signal.severity}</span></div><p>{signal.summary}</p>{signal.status === "open" && <button className="console-button secondary" type="button" onClick={() => void acknowledgeSignal(signal.id)} disabled={busy !== ""}>{busy === `signal:${signal.id}` ? "Saving…" : "Acknowledge"}</button>}</div>)}</div> : <div className="console-empty-inline"><strong>No alerts</strong><span>Threshold and anomaly signals will appear here when conditions are met.</span></div>}
          </article>
        </section>

        <section className="console-note"><strong>FinOps safety boundary:</strong> BYOC does not change resources based on a budget alert or optimization recommendation. Recommendations are investigation prompts, not guaranteed savings. Any infrastructure change must go through the existing reviewed plan, approval and apply workflow. Costs are grouped by currency; the system does not silently convert currencies.</section>
      </>}
    </main>
  );
}
