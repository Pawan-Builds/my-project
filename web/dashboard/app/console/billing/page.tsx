"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003";

type Meter = {
  meter_name: string; unit: string; used: string; limit: string | null; remaining: string | null;
  utilization_percent: number | null; exceeded: boolean; event_count: number;
};
type UsageResponse = {
  org_id: string; period: string; plan: string; meters: Meter[]; event_count: number;
  entitlement: { status: string; is_active: boolean; trial_ends_at: string | null; paid_until: string | null };
  billing_status: string;
  billing?: {
    plan_name: string; subscription_status: string; current_period_start: string | null;
    current_period_end: string | null; billing_period: string | null; payment_provider: string | null;
    payment_method: string | null; auto_renew: boolean; checkout_available: boolean;
  };
  quota_enforcement: string;
};
type BillingOrder = {
  id: string; plan_name: string; billing_period: string; payment_method: string; status: string;
  taxable_amount_paise: number; gst_amount_paise: number; total_amount_paise: number;
  bank_transfer_reference: string | null; invoice_number: string | null; created_at: string; paid_at: string | null;
};
type Invoice = { id: string; invoice_number: string; issued_at: string };
type BillingDetails = {
  payment_processing: string; payment_methods: string[]; orders: BillingOrder[]; invoices: Invoice[];
};

const labels: Record<string, string> = {
  api_requests: "API requests", deployments: "Deployments", resource_scans: "Resource scans",
  compute_minutes: "Compute minutes", storage_gb_hours: "Storage GB-hours",
};
const planDescriptions: Record<string, string> = {
  Base: "Production delivery for teams starting on their own cloud infrastructure.",
  Professional: "Multi-cloud delivery, monitoring, governance and cost controls.",
  Enterprise: "Broad multi-cloud operations and enterprise governance workflows.",
};

function number(value: string | null) {
  if (value === null) return "Unlimited";
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : value;
}
function rupees(paise: number) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(paise / 100);
}
function readable(value: string) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export default function BillingPage() {
  const { activeOrganization, activeOrgId } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [usage, setUsage] = useState<UsageResponse | null>(null);
  const [billing, setBilling] = useState<BillingDetails | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const canManageBilling = activeOrganization?.role === "owner" || activeOrganization?.role === "admin";

  const refresh = useCallback(async () => {
    if (!activeOrgId) { setUsage(null); setBilling(null); return; }
    setLoading(true); setError("");
    try {
      let token = await getAccessToken();
      if (!token) throw new Error("Your sign-in session expired. Sign in again.");
      const headers = { Authorization: `Bearer ${token}` };
      const period = new Date().toISOString().slice(0, 7);
      const [usageResponse, billingResponse] = await Promise.all([
        fetch(`${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/usage?period=${encodeURIComponent(period)}`, { headers, cache: "no-store" }),
        fetch(`${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing`, { headers, cache: "no-store" }),
      ]);
      if (usageResponse.status === 401 || billingResponse.status === 401) {
        token = await getAccessToken({ forceRefresh: true }) ?? "";
        if (!token) throw new Error("Your sign-in session expired. Sign in again.");
        const retryHeaders = { Authorization: `Bearer ${token}` };
        const retry = await Promise.all([
          fetch(`${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/usage?period=${encodeURIComponent(period)}`, { headers: retryHeaders, cache: "no-store" }),
          fetch(`${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing`, { headers: retryHeaders, cache: "no-store" }),
        ]);
        const [usageBody, billingBody] = await Promise.all(retry.map((item) => item.json().catch(() => ({}))));
        if (!retry[0].ok) throw new Error(usageBody.detail ?? `Usage could not be loaded (${retry[0].status})`);
        if (!retry[1].ok) throw new Error(billingBody.detail ?? `Billing could not be loaded (${retry[1].status})`);
        setUsage(usageBody as UsageResponse); setBilling(billingBody as BillingDetails); return;
      }
      const [usageBody, billingBody] = await Promise.all([usageResponse.json().catch(() => ({})), billingResponse.json().catch(() => ({}))]);
      if (!usageResponse.ok) throw new Error(usageBody.detail ?? `Usage could not be loaded (${usageResponse.status})`);
      if (!billingResponse.ok) throw new Error(billingBody.detail ?? `Billing could not be loaded (${billingResponse.status})`);
      setUsage(usageBody as UsageResponse); setBilling(billingBody as BillingDetails);
    } catch (err) { setError(err instanceof Error ? err.message : "Billing information could not be loaded."); }
    finally { setLoading(false); }
  }, [activeOrgId, getAccessToken]);

  useEffect(() => { void refresh(); }, [refresh]);

  async function openInvoice(invoiceId: string) {
    setError("");
    try {
      const token = await getAccessToken({ forceRefresh: true }) ?? await getAccessToken();
      if (!token) throw new Error("Your sign-in session expired. Sign in again.");
      const response = await fetch(`${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing/invoices/${encodeURIComponent(invoiceId)}/print`, {
        headers: { Authorization: `Bearer ${token}` }, cache: "no-store",
      });
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail ?? "Payment receipt could not be opened."); }
      const html = await response.text();
      const blob = new Blob([html], { type: "text/html;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) { setError(err instanceof Error ? err.message : "Payment receipt could not be opened."); }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">USAGE · PLANS · PAYMENTS · INVOICES</div><h1>Usage & billing</h1><p>Review usage, prepaid subscription terms, payment orders and tax invoices. Subscriptions do not auto-renew; renewal requires a new checkout.</p></div>
        <button className="console-button secondary" type="button" onClick={() => void refresh()} disabled={loading}>{loading ? "Refreshing…" : "Refresh billing"}</button>
      </div>
      <div className="console-page-subheading"><span>Workspace: {activeOrganization?.name ?? "—"}</span>{usage && <span className="console-status neutral">Period: {usage.period} UTC</span>}</div>
      {error && <div className="console-alert error" role="alert">{error}</div>}
      {!activeOrgId ? <section className="console-panel"><p>Select or create a workspace to view usage and manage a subscription.</p><Link className="console-button primary" href="/console/overview">Open workspace setup</Link></section> : loading && !usage ? <section className="console-panel"><p>Loading usage and billing…</p></section> : usage ? <>
        <section className="console-metric-grid three">
          <article className="console-metric-card"><span className="console-metric-label">Current plan</span><strong className="metric-word">{usage.billing?.plan_name ?? usage.plan}</strong><small className="console-metric-note">Workspace entitlement plan</small></article>
          <article className="console-metric-card"><span className="console-metric-label">Payment status</span><strong className="metric-word">{readable(usage.billing?.subscription_status ?? usage.billing_status)}</strong><small className="console-metric-note">{usage.entitlement.is_active ? "Paid entitlement currently active" : "Free or no active paid term"}</small></article>
          <article className="console-metric-card"><span className="console-metric-label">Usage events</span><strong>{usage.event_count.toLocaleString("en-IN")}</strong><small className="console-metric-note">Events recorded this UTC month</small></article>
        </section>
        <section className="console-panel"><div className="console-panel-heading"><div><h2>Current prepaid term</h2><p>Payment is required again when the selected term ends. There is no automatic debit.</p></div><span className={`console-status ${usage.entitlement.is_active ? "success" : "pending"}`}>{usage.entitlement.is_active ? "Paid access active" : "Free / inactive"}</span></div>
          <div className="console-metric-grid three">
            <article className="console-metric-card"><span className="console-metric-label">Billing period</span><strong className="metric-word">{usage.billing?.billing_period ? readable(usage.billing.billing_period) : "—"}</strong></article>
            <article className="console-metric-card"><span className="console-metric-label">Payment method</span><strong className="metric-word">{usage.billing?.payment_method ? readable(usage.billing.payment_method) : "—"}</strong></article>
            <article className="console-metric-card"><span className="console-metric-label">Term ends</span><strong className="metric-word">{usage.billing?.current_period_end ? new Date(usage.billing.current_period_end).toLocaleDateString("en-IN") : usage.entitlement.paid_until ? new Date(usage.entitlement.paid_until).toLocaleDateString("en-IN") : "—"}</strong></article>
          </div>
          <div className="console-panel-actions"><Link className="console-button primary" href="/pricing">Compare plans / renew</Link>{!canManageBilling && <span className="console-help">Only workspace owners and admins can purchase or renew a plan.</span>}</div>
          {billing?.payment_processing !== "enabled" && <p className="console-help">Checkout is not yet configured by BYOC billing operations. You can still browse the public pricing page.</p>}
        </section>
        <section className="console-panel"><div className="console-panel-heading"><div><h2>Monthly usage</h2><p>Recorded usage for the selected UTC month. Quota enforcement is only active where each workload service calls the preflight API.</p></div><span className="console-count-pill">{usage.meters.length} meters</span></div>
          <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Meter</th><th>Used</th><th>Quota</th><th>Remaining</th><th>Utilization</th><th>Events</th></tr></thead><tbody>{usage.meters.map((meter) => <tr key={meter.meter_name}><td><strong>{labels[meter.meter_name] ?? meter.meter_name}</strong><br /><small>{meter.unit}</small></td><td>{number(meter.used)}</td><td>{number(meter.limit)}</td><td>{number(meter.remaining)}</td><td>{meter.utilization_percent === null ? "—" : `${meter.utilization_percent.toFixed(1)}%`}{meter.exceeded && <span className="console-status error">Over quota</span>}</td><td>{meter.event_count.toLocaleString("en-IN")}</td></tr>)}</tbody></table></div>
          <p className="console-help">{usage.quota_enforcement}. Customer cloud-provider charges are paid directly to AWS, Azure or Google Cloud under customer-owned accounts.</p>
        </section>
      </> : null}

      <section className="console-panel"><div className="console-panel-heading"><div><h2>Payment history</h2><p>Razorpay captures and reconciled NEFT/RTGS transfers appear here.</p></div><span className="console-count-pill">{billing?.orders.length ?? 0} orders</span></div>
        {!billing?.orders.length ? <p className="console-help">No payment orders for this workspace yet.</p> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Plan / term</th><th>Method</th><th>Taxable</th><th>GST</th><th>Total</th><th>Status</th><th>Payment receipt</th></tr></thead><tbody>{billing.orders.map((order) => <tr key={order.id}><td><strong>{order.plan_name}</strong><br /><small>{readable(order.billing_period)}</small></td><td>{readable(order.payment_method)}</td><td>{rupees(order.taxable_amount_paise)}</td><td>{rupees(order.gst_amount_paise)}</td><td><strong>{rupees(order.total_amount_paise)}</strong></td><td><span className={`console-status ${order.status === "paid" ? "success" : "pending"}`}>{readable(order.status)}</span>{order.bank_transfer_reference && <small>Ref: {order.bank_transfer_reference}</small>}</td><td>{order.invoice_number ?? "—"}</td></tr>)}</tbody></table></div>}
      </section>
      <section className="console-panel"><div className="console-panel-heading"><div><h2>Billing documents</h2><p>Payment documents are generated after a captured Razorpay payment or reconciled bank credit. Confirm statutory invoice treatment with your tax adviser.</p></div><span className="console-count-pill">{billing?.invoices.length ?? 0} invoices</span></div>
        {!billing?.invoices.length ? <p className="console-help">No payment receipts have been issued yet.</p> : <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Receipt / voucher number</th><th>Issued</th><th>Action</th></tr></thead><tbody>{billing.invoices.map((invoice) => <tr key={invoice.id}><td><strong>{invoice.invoice_number}</strong></td><td>{new Date(invoice.issued_at).toLocaleString("en-IN")}</td><td><button className="console-button secondary" type="button" onClick={() => void openInvoice(invoice.id)}>Open / print</button></td></tr>)}</tbody></table></div>}
      </section>
    </main>
  );
}
