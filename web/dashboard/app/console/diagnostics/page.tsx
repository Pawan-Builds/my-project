"use client";

import Link from "next/link";
import { FormEvent, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

type ServiceCheck = {
  id: string;
  name: string;
  url: string;
};

type ServiceResult = {
  id: string;
  name: string;
  url: string;
  status: "ready" | "failed";
  httpStatus?: number;
  message: string;
  latencyMs: number;
  checkedAt: string;
};

const SERVICE_CHECKS: ServiceCheck[] = [
  { id: "catalog", name: "Catalogue", url: process.env.NEXT_PUBLIC_CATALOG_API ?? "http://localhost:8001" },
  { id: "advisor", name: "Architecture Advisor & FinOps", url: process.env.NEXT_PUBLIC_ADVISOR_API ?? "http://localhost:8002" },
  { id: "entitlements", name: "Entitlements & billing", url: process.env.NEXT_PUBLIC_ENTITLEMENTS_API ?? "http://localhost:8003" },
  { id: "organizations", name: "Organizations & workspaces", url: process.env.NEXT_PUBLIC_ORGANIZATIONS_API ?? "http://localhost:8004" },
  { id: "github", name: "GitHub integration", url: process.env.NEXT_PUBLIC_GITHUB_API ?? "http://localhost:8005" },
  { id: "pipelines", name: "Build pipelines", url: process.env.NEXT_PUBLIC_PIPELINES_API ?? "http://localhost:8006" },
  { id: "deployments", name: "Application deployments", url: process.env.NEXT_PUBLIC_DEPLOYMENTS_API ?? "http://localhost:8007" },
  { id: "infrastructure", name: "Infrastructure discovery", url: process.env.NEXT_PUBLIC_INFRASTRUCTURE_API ?? "http://localhost:8008" },
  { id: "provisioning", name: "Infrastructure provisioning", url: process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009" },
];

async function checkService(service: ServiceCheck): Promise<ServiceResult> {
  const started = performance.now();
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch(`${service.url.replace(/\/$/, "")}/ready`, {
      method: "GET",
      cache: "no-store",
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    const body: unknown = await response.json().catch(() => ({}));
    const detail = body && typeof body === "object" && "status" in body
      ? String((body as { status?: unknown }).status ?? "response received")
      : "Readiness endpoint responded";
    return {
      ...service,
      status: response.ok ? "ready" : "failed",
      httpStatus: response.status,
      message: response.ok ? detail : `HTTP ${response.status}`,
      latencyMs: Math.round(performance.now() - started),
      checkedAt: new Date().toISOString(),
    };
  } catch (error) {
    const message = error instanceof Error && error.name === "AbortError"
      ? "Timed out after 5 seconds"
      : "Could not reach the readiness endpoint (check service, URL and browser CORS settings)";
    return {
      ...service,
      status: "failed",
      message,
      latencyMs: Math.round(performance.now() - started),
      checkedAt: new Date().toISOString(),
    };
  } finally {
    window.clearTimeout(timeout);
  }
}

export default function DiagnosticsPage() {
  const { authenticated, username, email } = useAuth();
  const { activeOrganization, activeOrgId, entitlement } = useConsoleWorkspace();
  const [results, setResults] = useState<ServiceResult[]>([]);
  const [testing, setTesting] = useState(false);
  const [serviceError, setServiceError] = useState("");
  const [workspaceLabel, setWorkspaceLabel] = useState("Demo workspace");
  const [provider, setProvider] = useState("aws");
  const [region, setRegion] = useState("ap-south-1");
  const [notes, setNotes] = useState("Checking that dashboard text fields and dropdowns accept changes.");
  const [approved, setApproved] = useState(false);
  const [controlResult, setControlResult] = useState("");

  const readyCount = useMemo(() => results.filter((item) => item.status === "ready").length, [results]);

  async function runServiceChecks() {
    setTesting(true);
    setServiceError("");
    try {
      const next = await Promise.all(SERVICE_CHECKS.map(checkService));
      setResults(next);
    } catch (error) {
      setServiceError(error instanceof Error ? error.message : "Could not run service checks.");
    } finally {
      setTesting(false);
    }
  }

  function runControlCheck(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors: string[] = [];
    if (workspaceLabel.trim().length < 2) errors.push("Enter at least two characters in the text field.");
    if (!(provider === "aws" || provider === "azure" || provider === "gcp")) errors.push("Choose a supported cloud provider.");
    if (region.trim().length < 2) errors.push("Enter a region.");
    if (!approved) errors.push("Select the checkbox to confirm the local interaction test.");
    if (errors.length) {
      setControlResult(`Controls responded, but validation found: ${errors.join(" ")}`);
      return;
    }
    setControlResult(`Passed: text input, provider dropdown, region input, notes textarea and checkbox all returned their current values. Selected provider: ${provider.toUpperCase()}. No data was sent or saved.`);
  }

  return (
    <main className="console-page diagnostics-page">
      <div className="console-page-heading">
        <div>
          <div className="console-kicker">PLATFORM HEALTH · INTERACTION CHECK</div>
          <h1>Diagnostics & testing</h1>
          <p>Test that the dashboard controls accept input and check the readiness endpoints of the platform APIs.</p>
        </div>
        <span className="console-status neutral">No infrastructure changes</span>
      </div>

      <section className="console-content-grid diagnostics-summary">
        <article className="console-panel">
          <span className="console-metric-label">Signed-in account</span>
          <strong>{authenticated ? (username ?? email ?? "Authenticated") : "Not signed in"}</strong>
          <small>{authenticated ? "OIDC session detected by the dashboard." : "Sign in to test authenticated workspace workflows."}</small>
        </article>
        <article className="console-panel">
          <span className="console-metric-label">Active workspace</span>
          <strong>{activeOrganization?.name ?? "No workspace selected"}</strong>
          <small>{activeOrgId ? `${activeOrgId} · ${activeOrganization?.role ?? "membership"}` : "Create or select a workspace in the header."}</small>
        </article>
        <article className="console-panel">
          <span className="console-metric-label">Entitlement</span>
          <strong>{entitlement?.is_active ? entitlement.plan : "Free / inactive"}</strong>
          <small>Paid actions remain protected by server-side entitlement checks.</small>
        </article>
      </section>

      <section className="console-panel diagnostics-panel">
        <div className="console-panel-heading">
          <div><h2>Dashboard interaction test</h2><p>This local test verifies text entry, dropdown selection, checkbox state and form submission. It does not call a backend or save the sample data.</p></div>
          <span className="console-status success">Local-only test</span>
        </div>
        <form className="console-form diagnostics-form" onSubmit={runControlCheck}>
          <label>Test name<input data-testid="diagnostic-name" value={workspaceLabel} onChange={(event) => setWorkspaceLabel(event.target.value)} minLength={2} maxLength={120} required /></label>
          <label>Cloud provider<select data-testid="diagnostic-provider" value={provider} onChange={(event) => setProvider(event.target.value)}><option value="aws">AWS</option><option value="azure">Microsoft Azure</option><option value="gcp">Google Cloud</option></select></label>
          <label>Region<input data-testid="diagnostic-region" value={region} onChange={(event) => setRegion(event.target.value)} minLength={2} maxLength={64} required /></label>
          <label className="diagnostics-wide">Notes<textarea data-testid="diagnostic-notes" value={notes} onChange={(event) => setNotes(event.target.value)} rows={3} maxLength={1000}/></label>
          <label className="diagnostics-check diagnostics-wide"><input data-testid="diagnostic-confirm" type="checkbox" checked={approved} onChange={(event) => setApproved(event.target.checked)} /> Confirm this is a local UI test</label>
          <div className="diagnostics-wide"><button className="console-button primary" type="submit" data-testid="run-control-check">Run control test</button></div>
        </form>
        {controlResult && <div className={`console-alert ${controlResult.startsWith("Passed:") ? "success" : "error"}`} role="status">{controlResult}</div>}
      </section>

      <section className="console-panel diagnostics-panel">
        <div className="console-panel-heading">
          <div><h2>Backend service readiness</h2><p>Runs a GET request against each service&apos;s public <code>/ready</code> endpoint. This checks reachability and readiness, not authenticated business operations.</p></div>
          <button className="console-button primary" type="button" onClick={() => void runServiceChecks()} disabled={testing} data-testid="run-service-checks">{testing ? "Testing services…" : "Test all 9 services"}</button>
        </div>
        {serviceError && <div className="console-alert error" role="alert">{serviceError}</div>}
        {results.length > 0 && <div className="diagnostics-result-summary" role="status">{readyCount} of {SERVICE_CHECKS.length} services returned a successful readiness response.</div>}
        <div className="diagnostics-service-list">
          {SERVICE_CHECKS.map((service) => {
            const result = results.find((item) => item.id === service.id);
            return <div className="diagnostics-service-row" key={service.id}>
              <div><strong>{service.name}</strong><small>{service.url}/ready</small></div>
              <div className="diagnostics-service-result">
                {result ? <><span className={`console-status ${result.status === "ready" ? "success" : "error"}`}>{result.status === "ready" ? "Ready" : "Unreachable"}</span><small>{result.message}{result.httpStatus ? ` · HTTP ${result.httpStatus}` : ""} · {result.latencyMs} ms</small></> : <span className="console-status neutral">Not tested</span>}
              </div>
            </div>;
          })}
        </div>
        <small className="console-help">Browser CORS policy applies. A failed browser request does not prove the container is down; confirm the service&apos;s readiness URL from the host or Compose network if needed.</small>
      </section>

      <section className="console-note">
        <strong>What these tests do not do:</strong> They do not deploy applications, create cloud resources, run pipelines, change billing or validate payment webhooks. Use the relevant product workflow with an active workspace and provider credentials for those acceptance tests.
      </section>
      <div className="console-inline-actions"><Link className="console-button secondary" href="/console/overview">Back to overview</Link><Link className="console-button secondary" href="/console/infrastructure">Open infrastructure</Link><Link className="console-button secondary" href="/console/pipelines">Open pipelines</Link></div>
    </main>
  );
}
