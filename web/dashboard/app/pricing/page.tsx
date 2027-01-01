"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../components/auth-provider";

const ENTITLEMENTS_API = process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003";
const ORGANIZATIONS_API = process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004";

type BillingPeriod = "yearly" | "monthly";
type PaymentMethod = "razorpay" | "bank_transfer";
type Plan = {
  name: "Free" | "Base" | "Professional" | "Enterprise";
  description: string;
  quotas: Record<string, string | null>;
  yearly_price_per_month_paise: number;
  monthly_price_per_month_paise: number;
  yearly_annual_total_paise: number;
  yearly_gst_amount_paise: number;
  yearly_annual_total_with_gst_paise: number;
  monthly_gst_amount_paise: number;
  monthly_total_with_gst_paise: number;
  gst_rate_percent: number;
  payment_methods: PaymentMethod[];
  recommended_payment_method: PaymentMethod | null;
  best_value: boolean;
  checkout_available: boolean;
};
type Organization = { id: string; name: string; role: string; plan_name: string };
type BillingAddress = {
  legal_name: string;
  address_line1: string;
  address_line2: string;
  city: string;
  state: string;
  state_code: string;
  postal_code: string;
  gstin: string;
};
type BankCheckout = {
  order_id: string;
  status: string;
  summary: { taxable_amount_paise: number; gst_amount_paise: number; total_amount_paise: number; plan_name: string; billing_period: string };
  bank_transfer: { account_name: string; account_number: string; ifsc: string; bank_name: string; branch?: string; reference: string; amount_paise: number; instructions: string };
};
type RazorpayCheckout = {
  order_id: string;
  summary: { taxable_amount_paise: number; gst_amount_paise: number; total_amount_paise: number; plan_name: string; billing_period: string };
  razorpay: { key_id: string; order_id: string; amount: number; currency: "INR"; name: string; description: string };
};
type RazorpayResult = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
type RazorpayFailure = { error?: { description?: string; reason?: string } };
type RazorpayInstance = { open: () => void; on: (event: string, callback: (response: RazorpayFailure) => void) => void };
declare global { interface Window { Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance } }

const meterLabels: Record<string, string> = {
  api_requests: "API requests", deployments: "Deployments", resource_scans: "Resource scans",
  compute_minutes: "Compute minutes", storage_gb_hours: "Storage GB-hours",
};
const planOrder = ["Free", "Base", "Professional", "Enterprise"];
const emptyAddress: BillingAddress = {
  legal_name: "", address_line1: "", address_line2: "", city: "", state: "", state_code: "",
  postal_code: "", gstin: "",
};

function formatRupees(paise: number) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(paise / 100);
}

function loadRazorpay(): Promise<void> {
  if (typeof window === "undefined") return Promise.reject(new Error("Checkout is only available in a browser."));
  if (window.Razorpay) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>('script[data-byoc-razorpay="true"]');
    if (existing) {
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener("error", () => reject(new Error("Razorpay Checkout could not be loaded.")), { once: true });
      return;
    }
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.async = true;
    script.dataset.byocRazorpay = "true";
    script.onload = () => resolve();
    script.onerror = () => reject(new Error("Razorpay Checkout could not be loaded."));
    document.body.appendChild(script);
  });
}

export default function PricingPage() {
  const { ready, authenticated, getAccessToken, login, register } = useAuth();
  const [plans, setPlans] = useState<Plan[]>([]);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [activeOrgId, setActiveOrgId] = useState("");
  const [period, setPeriod] = useState<BillingPeriod>("yearly");
  const [selectedPlan, setSelectedPlan] = useState<Plan | null>(null);
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("razorpay");
  const [checkoutIdempotencyKey, setCheckoutIdempotencyKey] = useState("");
  const [address, setAddress] = useState<BillingAddress>(emptyAddress);
  const [bankCheckout, setBankCheckout] = useState<BankCheckout | null>(null);
  const [utr, setUtr] = useState("");
  const [transferDate, setTransferDate] = useState(new Date().toISOString().slice(0, 16));
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const getToken = useCallback(async () => {
    const token = await getAccessToken({ forceRefresh: true }) ?? await getAccessToken();
    if (!token) throw new Error("Your sign-in session expired. Please sign in again.");
    return token;
  }, [getAccessToken]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const response = await fetch(`${ENTITLEMENTS_API}/v1/plans`, { cache: "no-store" });
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.detail ?? "Pricing information could not be loaded.");
        if (!cancelled) setPlans(Array.isArray(body.items) ? body.items : []);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Pricing information could not be loaded.");
      } finally { if (!cancelled) setLoading(false); }
    })();
    return () => { cancelled = true; };
  }, []);

  const refreshOrganizations = useCallback(async () => {
    if (!ready || !authenticated) { setOrganizations([]); setActiveOrgId(""); return; }
    try {
      const token = await getToken();
      const response = await fetch(`${ORGANIZATIONS_API}/v1/organizations`, { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? "Workspace list could not be loaded.");
      const rows: Organization[] = Array.isArray(body.items) ? body.items : [];
      setOrganizations(rows);
      const saved = typeof body.default_organization_id === "string" ? body.default_organization_id : "";
      setActiveOrgId(saved && rows.some((row) => row.id === saved) ? saved : rows[0]?.id ?? "");
    } catch (err) { setError(err instanceof Error ? err.message : "Workspace list could not be loaded."); }
  }, [ready, authenticated, getToken]);

  useEffect(() => { void refreshOrganizations(); }, [refreshOrganizations]);

  const orderedPlans = useMemo(() => [...plans].sort((a, b) => planOrder.indexOf(a.name) - planOrder.indexOf(b.name)), [plans]);
  const activeOrganization = organizations.find((org) => org.id === activeOrgId) ?? null;
  const canManageBilling = activeOrganization?.role === "owner" || activeOrganization?.role === "admin";

  function choosePlan(plan: Plan) {
    setError(""); setMessage(""); setBankCheckout(null); setUtr(""); setCheckoutIdempotencyKey(crypto.randomUUID());
    if (plan.name === "Free") {
      if (authenticated) window.location.assign("/console/overview");
      else register();
      return;
    }
    if (!authenticated) { login(); return; }
    if (!activeOrgId || !activeOrganization) { setError("Create a Free workspace first, then select it here to purchase a plan."); return; }
    if (!canManageBilling) { setError("Only the workspace owner or an admin can purchase a subscription."); return; }
    const recommended = plan.recommended_payment_method;
    const initialMethod = recommended && plan.payment_methods.includes(recommended)
      ? recommended
      : plan.payment_methods[0] ?? "razorpay";
    setPaymentMethod(initialMethod);
    setSelectedPlan(plan);
  }

  async function startCheckout() {
    if (!selectedPlan || !activeOrgId) return;
    setError(""); setMessage(""); setBusy(true);
    try {
      const token = await getToken();
      const body = {
        plan_name: selectedPlan.name,
        billing_period: period,
        payment_method: paymentMethod,
        billing_address: {
          ...address,
          address_line2: address.address_line2 || undefined,
          gstin: address.gstin.trim() ? address.gstin.trim().toUpperCase() : undefined,
        },
      };
      const response = await fetch(`${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing/checkout`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, "Idempotency-Key": `byoc-${activeOrgId}-${checkoutIdempotencyKey || crypto.randomUUID()}` },
        body: JSON.stringify(body),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail ?? `Checkout could not be started (${response.status}).`);

      if (result.payment_method === "bank_transfer") {
        setBankCheckout(result as BankCheckout);
        setMessage("Your bank-transfer order is ready. Use the exact amount and unique reference below.");
        return;
      }

      const checkout = result as RazorpayCheckout;
      await loadRazorpay();
      if (!window.Razorpay) throw new Error("Razorpay Checkout did not initialize.");
      const instance = new window.Razorpay({
        key: checkout.razorpay.key_id,
        amount: checkout.razorpay.amount,
        currency: checkout.razorpay.currency,
        name: checkout.razorpay.name,
        description: checkout.razorpay.description,
        order_id: checkout.razorpay.order_id,
        notes: { byoc_order_id: checkout.order_id },
        theme: { color: "#4f28d7" },
        handler: async (payment: RazorpayResult) => {
          try {
            const verifyToken = await getToken();
            const verifyResponse = await fetch(`${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing/razorpay/verify`, {
              method: "POST",
              headers: { "Content-Type": "application/json", Authorization: `Bearer ${verifyToken}` },
              body: JSON.stringify(payment),
            });
            const verifyBody = await verifyResponse.json().catch(() => ({}));
            if (!verifyResponse.ok) throw new Error(verifyBody.detail ?? "Payment verification is pending.");
            setMessage(`Payment verified. Your ${selectedPlan.name} subscription is active. Invoice ${verifyBody.invoice_number} is available in Usage & billing.`);
            setSelectedPlan(null);
            window.location.assign("/console/billing?payment=success");
          } catch (err) {
            setError(err instanceof Error ? err.message : "Payment was received but verification is pending. Refresh billing shortly.");
          }
        },
        modal: { ondismiss: () => setMessage("Checkout was closed. No subscription was activated unless payment is subsequently confirmed by Razorpay.") },
      });
      instance.on("payment.failed", (failure: RazorpayFailure) => setError(failure.error?.description ?? "Razorpay reported that the payment failed."));
      instance.open();
    } catch (err) { setError(err instanceof Error ? err.message : "Checkout could not be started."); }
    finally { setBusy(false); }
  }

  async function cancelBankTransferOrder() {
    if (!bankCheckout || !activeOrgId) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const token = await getToken();
      const response = await fetch(`${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing/orders/${encodeURIComponent(bankCheckout.order_id)}/cancel`, {
        method: "POST", headers: { Authorization: `Bearer ${token}` },
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? "The bank-transfer order could not be cancelled.");
      setBankCheckout(null); setSelectedPlan(null); setUtr(""); setCheckoutIdempotencyKey("");
      setMessage("The unpaid bank-transfer order was cancelled. You can safely start a new checkout.");
    } catch (err) { setError(err instanceof Error ? err.message : "The bank-transfer order could not be cancelled."); }
    finally { setBusy(false); }
  }

  async function submitUtr() {
    if (!bankCheckout || !activeOrgId) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const token = await getToken();
      const response = await fetch(`${ENTITLEMENTS_API}/v1/organizations/${encodeURIComponent(activeOrgId)}/billing/orders/${encodeURIComponent(bankCheckout.order_id)}/bank-transfer`, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ utr: utr.trim().toUpperCase(), transfer_date: new Date(transferDate).toISOString() }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? "UTR could not be submitted.");
      setMessage("UTR submitted. Your payment is awaiting bank-credit reconciliation; paid features remain locked until confirmation.");
      setBankCheckout(null); setSelectedPlan(null);
    } catch (err) { setError(err instanceof Error ? err.message : "UTR could not be submitted."); }
    finally { setBusy(false); }
  }

  function closeCheckout() { setSelectedPlan(null); setBankCheckout(null); setCheckoutIdempotencyKey(""); setError(""); setMessage(""); }

  return (
    <main className="pricing-page">
      <header className="pricing-header">
        <Link href="/" className="pricing-brand"><span className="pricing-brand-mark">B</span><span>BYOC <small>PLATFORM</small></span></Link>
        <nav aria-label="Pricing navigation"><Link href="/#catalogue">Architecture catalogue</Link><Link href="/capabilities">Capabilities</Link><Link href="/console/overview">Console</Link></nav>
        <div className="pricing-auth">{authenticated ? <span>Signed in</span> : <><button type="button" onClick={login}>Sign in</button><button type="button" onClick={register}>Create account</button></>}</div>
      </header>

      <section className="pricing-hero">
        <span className="pricing-eyebrow">FOUR SIMPLE PLANS · CUSTOMER-OWNED CLOUD</span>
        <h1>Infrastructure deserves<br /><em>enterprise-grade engineering.</em></h1>
        <p>Explore BYOC for free. Choose yearly billing for the best rate, or monthly billing with no annual commitment. Prices exclude GST; checkout calculates the applicable 18% GST.</p>
        <div className="pricing-trust"><span>✓ Browse before buying</span><span>✓ No card for Free</span><span>✓ Razorpay and NEFT/RTGS</span></div>
      </section>

      <section className="pricing-period-area" aria-label="Billing period selection">
        <div className="pricing-period-toggle" role="group" aria-label="Choose billing period">
          <button type="button" className={period === "yearly" ? "active" : ""} aria-pressed={period === "yearly"} onClick={() => setPeriod("yearly")}>Billed yearly</button>
          <span className="pricing-save-note">Monthly is 30% higher · save 23.08% yearly</span>
          <button type="button" className={period === "monthly" ? "active" : ""} aria-pressed={period === "monthly"} onClick={() => setPeriod("monthly")}>Billed monthly</button>
        </div>
        <p>{period === "yearly" ? "Annual term · 12 months charged upfront · GST added at checkout" : "One-month term · 30% higher monthly rate · GST added at checkout"}</p>
      </section>

      {error && <div className="pricing-error" role="alert">{error}</div>}
      {message && <div className="pricing-message" role="status">{message}</div>}
      {authenticated && organizations.length > 0 && <section className="pricing-workspace"><label htmlFor="pricing-workspace-select">Workspace for checkout</label><select id="pricing-workspace-select" value={activeOrgId} onChange={(event) => setActiveOrgId(event.target.value)}>{organizations.map((org) => <option key={org.id} value={org.id}>{org.name} · {org.role}</option>)}</select><span>{canManageBilling ? "You can manage billing for this workspace." : "Ask a workspace owner or admin to manage billing."}</span></section>}
      {authenticated && organizations.length === 0 && <section className="pricing-workspace"><strong>No workspace yet</strong><span>Create a Free workspace before purchasing.</span><Link href="/console/overview">Create a Free workspace →</Link></section>}

      <section className="pricing-grid pricing-grid-four" aria-label="BYOC subscription plans">
        {loading && <p>Loading plans…</p>}
        {!loading && orderedPlans.length !== 4 && <div className="pricing-error">The four-plan pricing catalogue is unavailable. Please refresh or contact support.</div>}
        {orderedPlans.map((plan) => {
          const free = plan.name === "Free";
          const perMonth = period === "yearly" ? plan.yearly_price_per_month_paise : plan.monthly_price_per_month_paise;
          const total = period === "yearly" ? plan.yearly_annual_total_paise : plan.monthly_price_per_month_paise;
          const gstAmount = period === "yearly" ? plan.yearly_gst_amount_paise : plan.monthly_gst_amount_paise;
          const gstTotal = period === "yearly" ? plan.yearly_annual_total_with_gst_paise : plan.monthly_total_with_gst_paise;
          const annualTermText = period === "yearly" ? `Billed annually: ${formatRupees(total)} + GST` : `Billed monthly: ${formatRupees(total)} + GST`;
          return <article className={`pricing-card${plan.best_value ? " pricing-card-professional" : ""}${free ? " pricing-card-free" : ""}`} key={plan.name}>
            {plan.best_value && <div className="pricing-best-banner">Best value · Recommended</div>}
            <div className="pricing-card-top"><span className="pricing-plan-name">{plan.name}</span>{free ? <span className="pricing-pill">Forever free</span> : plan.recommended_payment_method === "razorpay" ? <span className="pricing-pill">Razorpay recommended</span> : <span className="pricing-pill">Bank transfer recommended</span>}</div>
            <p className="pricing-plan-description">{plan.description}</p>
            <div className="pricing-price-block">
              {free ? <><strong>₹0</strong><span>forever</span></> : <><strong>{formatRupees(perMonth)}</strong><span>per month · {period === "yearly" ? "yearly plan" : "monthly plan"}</span></>}
            </div>
            {!free && <div className="pricing-term-note">{annualTermText}<br /><small>Checkout total with 18% GST: {formatRupees(gstTotal)}</small></div>}
            {free && <div className="pricing-term-note">No payment, card or time limit.</div>}
            <div className="pricing-rule" />
            <h3>{free ? "Explore BYOC" : "Platform capabilities"}</h3>
            {free ? <ul><li>Public architecture catalogue</li><li>Product pages and previews</li><li>Free workspace and usage view</li><li>Explore before upgrading</li></ul> : <ul>
              <li>Multi-cloud architecture and cost workflows</li><li>Customer-owned cloud provisioning workflows</li><li>Delivery, infrastructure and governance capabilities</li><li>Usage, compliance and audit capabilities</li>
            </ul>}
            {free ? (authenticated ? <Link className="pricing-action secondary" href="/console/overview">Open Free workspace</Link> : <button className="pricing-action secondary" type="button" onClick={register}>Start for free</button>) : <button className="pricing-action" type="button" disabled={!plan.checkout_available || !plan.payment_methods.length} onClick={() => choosePlan(plan)}>{plan.checkout_available && plan.payment_methods.length ? `Choose ${plan.name}` : "Payment setup pending"}</button>}
            {!free && <small className="pricing-payment-availability">Razorpay and NEFT/RTGS are offered when configured. Both options remain available for every paid plan.</small>}
          </article>;
        })}
      </section>

      <section className="pricing-footnote"><h2>Transparent billing</h2><p>Prices shown above are BYOC platform fees before GST. Checkout displays the taxable value, 18% GST and final payable amount. Yearly billing is charged upfront for 12 months; monthly billing is charged for one month at a 30% higher rate. Subscriptions are prepaid for the selected term and do not auto-renew or debit automatically. Razorpay processing charges, if any, are borne by BYOC and are not added as an undisclosed checkout surcharge.</p><p>Razorpay payments are verified with the server and a captured payment confirmation. NEFT/RTGS transfers remain pending until the actual bank credit is reconciled by an authorized BYOC billing operator. UTR submission or a screenshot alone does not activate paid access. Cloud-provider charges remain payable by customers directly to their cloud providers.</p></section>
      <footer className="pricing-footer"><Link href="/">BYOC Platform</Link><Link href="/capabilities">Capabilities</Link><Link href="/console/billing">Usage & billing</Link><span>Customer-owned cloud · Approval before execution</span></footer>

      {selectedPlan && <div className="checkout-overlay" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) closeCheckout(); }}>
        <section className="checkout-dialog" role="dialog" aria-modal="true" aria-labelledby="checkout-title">
          <button className="checkout-close" type="button" onClick={closeCheckout} aria-label="Close checkout">×</button>
          <span className="pricing-eyebrow">SECURE CHECKOUT</span>
          <h2 id="checkout-title">{bankCheckout ? "NEFT / RTGS payment" : `Purchase ${selectedPlan.name}`}</h2>
          {bankCheckout ? <>
            <p>Transfer the exact total to the beneficiary below. Use the unique reference in the bank narration.</p>
            <div className="checkout-amount-box"><span>Amount including 18% GST</span><strong>{formatRupees(bankCheckout.summary.total_amount_paise)}</strong><small>Taxable value {formatRupees(bankCheckout.summary.taxable_amount_paise)} + GST {formatRupees(bankCheckout.summary.gst_amount_paise)}</small></div>
            <dl className="bank-details"><div><dt>Beneficiary</dt><dd>{bankCheckout.bank_transfer.account_name}</dd></div><div><dt>Bank</dt><dd>{bankCheckout.bank_transfer.bank_name} {bankCheckout.bank_transfer.branch ?? ""}</dd></div><div><dt>Account number</dt><dd>{bankCheckout.bank_transfer.account_number}</dd></div><div><dt>IFSC</dt><dd>{bankCheckout.bank_transfer.ifsc}</dd></div><div><dt>Transfer reference</dt><dd>{bankCheckout.bank_transfer.reference}</dd></div></dl>
            <label>UTR / bank transaction reference<input value={utr} onChange={(event) => setUtr(event.target.value)} placeholder="Enter UTR after the transfer" maxLength={32} /></label>
            <label>Transfer date and time<input type="datetime-local" value={transferDate} onChange={(event) => setTransferDate(event.target.value)} /></label>
            <p className="checkout-caution">{bankCheckout.bank_transfer.instructions}</p>
            <button className="pricing-action" type="button" disabled={busy || utr.trim().length < 8} onClick={() => void submitUtr()}>{busy ? "Submitting…" : "Submit transfer reference"}</button>
            <button className="pricing-action secondary" type="button" disabled={busy || utr.trim().length > 0} onClick={() => void cancelBankTransferOrder()}>Cancel unpaid transfer order</button>
            <small className="checkout-caution">Cancellation is available only before a UTR is submitted. If you have already transferred funds, contact billing support instead.</small>
          </> : <>
            <p>Review the invoice details and choose either payment method. Professional is our recommended plan for teams operating production infrastructure.</p>
            <div className="checkout-amount-box">
              <span>{selectedPlan.name} · {period === "yearly" ? "12 months prepaid" : "1 month prepaid"}</span>
              <dl className="checkout-tax-breakdown">
                <div><dt>Platform fee (before GST)</dt><dd>{formatRupees(period === "yearly" ? selectedPlan.yearly_annual_total_paise : selectedPlan.monthly_price_per_month_paise)}</dd></div>
                <div><dt>GST (18%)</dt><dd>{formatRupees(period === "yearly" ? selectedPlan.yearly_gst_amount_paise : selectedPlan.monthly_gst_amount_paise)}</dd></div>
                <div className="checkout-tax-total"><dt>Amount payable</dt><dd>{formatRupees(period === "yearly" ? selectedPlan.yearly_annual_total_with_gst_paise : selectedPlan.monthly_total_with_gst_paise)}</dd></div>
              </dl>
              <small>Final CGST/SGST or IGST split is determined using the verified supplier and billing state details.</small>
            </div>
            <div className="checkout-methods" role="radiogroup" aria-label="Payment method">
              <label className={`checkout-method${paymentMethod === "razorpay" ? " selected" : ""}${selectedPlan.payment_methods.includes("razorpay") ? "" : " unavailable"}`}><input type="radio" name="payment-method" value="razorpay" checked={paymentMethod === "razorpay"} disabled={!selectedPlan.payment_methods.includes("razorpay")} onChange={() => setPaymentMethod("razorpay")} /><span><strong>Razorpay</strong><small>{selectedPlan.recommended_payment_method === "razorpay" ? "Recommended for Base · online checkout" : "Online checkout · cards, UPI and supported methods"}</small></span><em>{selectedPlan.payment_methods.includes("razorpay") ? "Available" : "Not configured"}</em></label>
              <label className={`checkout-method${paymentMethod === "bank_transfer" ? " selected" : ""}${selectedPlan.payment_methods.includes("bank_transfer") ? "" : " unavailable"}`}><input type="radio" name="payment-method" value="bank_transfer" checked={paymentMethod === "bank_transfer"} disabled={!selectedPlan.payment_methods.includes("bank_transfer")} onChange={() => setPaymentMethod("bank_transfer")} /><span><strong>NEFT / RTGS bank transfer</strong><small>{selectedPlan.recommended_payment_method === "bank_transfer" ? "Recommended for Professional and Enterprise" : "Direct transfer with operator reconciliation"}</small></span><em>{selectedPlan.payment_methods.includes("bank_transfer") ? "Available" : "Not configured"}</em></label>
            </div>
            <div className="checkout-form-grid">
              <label>Legal / billing name<input required value={address.legal_name} onChange={(event) => setAddress({ ...address, legal_name: event.target.value })} /></label>
              <label>Address line 1<input required value={address.address_line1} onChange={(event) => setAddress({ ...address, address_line1: event.target.value })} /></label>
              <label>Address line 2<input value={address.address_line2} onChange={(event) => setAddress({ ...address, address_line2: event.target.value })} /></label>
              <label>City<input required value={address.city} onChange={(event) => setAddress({ ...address, city: event.target.value })} /></label>
              <label>State<input required value={address.state} onChange={(event) => setAddress({ ...address, state: event.target.value })} /></label>
              <label>GST state code (2 digits)<input required inputMode="numeric" pattern="[0-9]{2}" maxLength={2} value={address.state_code} onChange={(event) => setAddress({ ...address, state_code: event.target.value.replace(/\D/g, "").slice(0, 2) })} /></label>
              <label>PIN code<input required value={address.postal_code} onChange={(event) => setAddress({ ...address, postal_code: event.target.value })} /></label>
              <label>GSTIN (optional)<input value={address.gstin} maxLength={15} onChange={(event) => setAddress({ ...address, gstin: event.target.value.toUpperCase() })} /></label>
            </div>
            <p className="checkout-caution">The customer is responsible for providing accurate billing and GST details. A valid supplier GST configuration is required before checkout can be enabled.</p>
            <button className="pricing-action" type="button" disabled={busy || !address.legal_name || !address.address_line1 || !address.city || !address.state || address.state_code.length !== 2 || !address.postal_code} onClick={() => void startCheckout()}>{busy ? "Preparing secure checkout…" : paymentMethod === "razorpay" ? "Continue to Razorpay" : "Create bank transfer instructions"}</button>
          </>}
        </section>
      </div>}
    </main>
  );
}
