"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../../../components/auth-provider";
import { useConsoleWorkspace } from "../../../components/console-shell";

const API = process.env.NEXT_PUBLIC_PROVISIONING_API ?? "http://localhost:8009";
const GITHUB_API = process.env.NEXT_PUBLIC_GITHUB_API ?? "http://localhost:8005";

type Target = {
  id: string; name: string; provider: "aws" | "azure" | "gcp"; account_id: string; region: string;
  role_arn: string | null; tenant_id?: string | null; resource_group_name?: string | null;
  state_bucket: string; state_key_prefix: string; state_resource_group?: string | null;
  state_container?: string | null; state_subscription_id?: string | null;
  gcp_service_account_email?: string | null; gcp_state_project_id?: string | null; gcp_state_service_account_email?: string | null;
  status: string; verified_at: string | null;
};
type Stack = {
  id: string; name: string; target_id: string; template_key: string; template_version: string;
  inputs: Record<string, string>; state_key: string; status: string; created_at: string;
};
type PlanCostReview = {
  id: string; currency: string; monthly_cost_delta: string; rationale: string;
  impact_status: "within_budget" | "over_budget" | "no_budget_configured";
  budget_snapshot: { message?: string; budgets?: Array<{ budget_id?: string; name?: string; monthly_limit?: number; projected_month_end_with_change?: number; currency?: string; status?: string }> };
  review_sha256: string; created_at: string;
};
type Plan = {
  id: string; stack_id: string; plan_sha256: string; status: string; expires_at: string;
  approved_by_sub: string | null; cost_review?: PlanCostReview | null;
  summary: { create_count?: number; no_op_count?: number; resource_changes?: Array<{ address: string; actions: string[] }>; blocked_addresses?: string[]; applyable?: boolean };
};
type Job = { id: string; kind: string; status: string; error_code: string | null; error_summary: string | null };
type Delivery = {
  id: string; stack_id: string; mode: "source_export" | "github_pr"; package_sha256: string;
  status: string; status_detail: string | null; repository_full_name: string | null;
  pull_request_url: string | null; branch_name: string | null; latest_run_url: string | null;
  created_at: string; updated_at: string;
};
type GitHubRepository = {
  repository_id: string; full_name: string; default_branch: string;
  selected: boolean; available: boolean; archived: boolean;
};
type DeliveryCallback = { delivery_id: string; token: string; secret_name: string; mode: string };

function stateClass(value: string) {
  if (["verified", "deployed", "applied", "succeeded", "source_exported", "github_pr_opened", "ci_succeeded"].includes(value)) return "success";
  if (["failed", "ci_failed", "reconciliation_required", "verification_failed"].includes(value)) return "error";
  if (["queued", "running", "planning", "applying", "pending_authorization", "verification_pending", "planned", "approved", "github_pr_pending", "ci_running"].includes(value)) return "pending";
  return "neutral";
}

async function parseResponse(response: Response) {
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`);
  return body;
}

function newIdempotencyKey() {
  return globalThis.crypto?.randomUUID?.() ?? `byoc-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

export default function ProvisioningPage() {
  const { activeOrgId, activeOrganization } = useConsoleWorkspace();
  const { getAccessToken } = useAuth();
  const [targets, setTargets] = useState<Target[]>([]);
  const [azureProvisioningEnabled, setAzureProvisioningEnabled] = useState(false);
  const [gcpProvisioningEnabled, setGcpProvisioningEnabled] = useState(false);
  const [stacks, setStacks] = useState<Stack[]>([]);
  const [selectedStackId, setSelectedStackId] = useState("");
  const [plans, setPlans] = useState<Plan[]>([]);
  const [latestJob, setLatestJob] = useState<Job | null>(null);
  const [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const [repositories, setRepositories] = useState<GitHubRepository[]>([]);
  const [selectedRepositoryId, setSelectedRepositoryId] = useState("");
  const [deliveryCallback, setDeliveryCallback] = useState<DeliveryCallback | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [externalId, setExternalId] = useState("");

  const [providerType, setProviderType] = useState<"aws" | "azure" | "gcp">("aws");
  const [targetName, setTargetName] = useState("AWS sandbox");
  const [accountId, setAccountId] = useState("");
  const [region, setRegion] = useState("ap-south-1");
  const [roleArn, setRoleArn] = useState("");
  const [stateBucket, setStateBucket] = useState("");
  const [statePrefix, setStatePrefix] = useState("byoc/provisioning");
  const [azureTenantId, setAzureTenantId] = useState("");
  const [azureResourceGroup, setAzureResourceGroup] = useState("byoc-managed");
  const [azureStateResourceGroup, setAzureStateResourceGroup] = useState("byoc-state");
  const [azureStateContainer, setAzureStateContainer] = useState("byoc-tfstate");
  const [azureStateTenantId, setAzureStateTenantId] = useState("");
  const [azureStateSubscriptionId, setAzureStateSubscriptionId] = useState("");
  const [azureStateClientId, setAzureStateClientId] = useState("");
  const [gcpTargetServiceAccount, setGcpTargetServiceAccount] = useState("");
  const [gcpStateProjectId, setGcpStateProjectId] = useState("");
  const [gcpStateServiceAccount, setGcpStateServiceAccount] = useState("");

  const [stackName, setStackName] = useState("Sandbox storage");
  const [targetId, setTargetId] = useState("");
  const [templateKey, setTemplateKey] = useState<"private_s3_bucket" | "private_ecr_repository" | "secure_azure_storage_account" | "azure_container_registry" | "secure_gcp_storage_bucket" | "gcp_artifact_registry">("private_s3_bucket");
  const [resourceName, setResourceName] = useState("");
  const [costEstimate, setCostEstimate] = useState("50.00");
  const [costCurrency, setCostCurrency] = useState("INR");
  const [costRationale, setCostRationale] = useState("Customer estimate for the expected monthly infrastructure cost increase");

  const role = activeOrganization?.role ?? "viewer";
  const canCreate = ["owner", "admin", "developer"].includes(role);
  const canApprove = ["owner", "admin"].includes(role);
  const selectedStack = useMemo(() => stacks.find((item) => item.id === selectedStackId) ?? null, [stacks, selectedStackId]);
  const selectedStackTarget = useMemo(() => targets.find((item) => item.id === selectedStack?.target_id) ?? null, [targets, selectedStack]);
  const selectedStackSupportsCustomerDelivery = selectedStackTarget?.provider === "aws";
  const selectedTarget = useMemo(() => targets.find((item) => item.id === targetId) ?? null, [targets, targetId]);

  const api = useCallback(async (path: string, init: RequestInit = {}) => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
    const send = (accessToken: string) => fetch(`${API}${path}`, {
      ...init,
      headers: {
        ...(init.headers ?? {}), Authorization: `Bearer ${accessToken}`,
        ...(init.body ? { "Content-Type": "application/json" } : {}),
      }, cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    return parseResponse(response);
  }, [getAccessToken]);

  const githubApi = useCallback(async (path: string) => {
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
    const send = (accessToken: string) => fetch(`${GITHUB_API}${path}`, {
      headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store",
    });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    return parseResponse(response);
  }, [getAccessToken]);

  const load = useCallback(async () => {
    if (!activeOrgId) { setTargets([]); setStacks([]); setPlans([]); setDeliveries([]); setRepositories([]); setLoading(false); return; }
    setLoading(true); setError("");
    try {
      const [targetResult, stackResult, deliveryResult, templateResult] = await Promise.all([
        api(`/v1/organizations/${activeOrgId}/provisioning/targets`),
        api(`/v1/organizations/${activeOrgId}/provisioning/stacks`),
        api(`/v1/organizations/${activeOrgId}/provisioning/deliveries`),
        api("/v1/templates"),
      ]);
      setAzureProvisioningEnabled((templateResult.items ?? []).some((item: { provider: string }) => item.provider === "azure"));
      setGcpProvisioningEnabled((templateResult.items ?? []).some((item: { provider: string }) => item.provider === "gcp"));
      const nextTargets: Target[] = targetResult.items ?? [];
      const nextStacks: Stack[] = stackResult.items ?? [];
      setTargets(nextTargets); setStacks(nextStacks); setDeliveries(deliveryResult.items ?? []);
      setTargetId((current) => nextTargets.some((item) => item.id === current) ? current : (nextTargets[0]?.id ?? ""));
      setSelectedStackId((current) => nextStacks.some((item) => item.id === current) ? current : (nextStacks[0]?.id ?? ""));
      try {
        const repoResult = await githubApi(`/v1/organizations/${activeOrgId}/github/repositories`);
        const available = (repoResult.items ?? []).filter((item: GitHubRepository) => item.available && item.selected && !item.archived);
        setRepositories(available);
        setSelectedRepositoryId((current) => available.some((item: GitHubRepository) => item.repository_id === current) ? current : (available[0]?.repository_id ?? ""));
      } catch {
        setRepositories([]); setSelectedRepositoryId("");
      }
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load provisioning resources"); }
    finally { setLoading(false); }
  }, [activeOrgId, api, githubApi]);

  const loadStack = useCallback(async (id: string) => {
    if (!activeOrgId || !id) { setPlans([]); return; }
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/stacks/${id}`);
      setPlans(result.plans ?? []);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not load stack plans"); }
  }, [activeOrgId, api]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadStack(selectedStackId); }, [loadStack, selectedStackId]);

  useEffect(() => {
    if (!activeOrgId || !latestJob || !["queued", "running"].includes(latestJob.status)) return;
    const timer = window.setInterval(async () => {
      try {
        const result = await api(`/v1/organizations/${activeOrgId}/provisioning/jobs/${latestJob.id}`) as Job;
        setLatestJob(result);
        if (!["queued", "running"].includes(result.status)) {
          await load();
          if (selectedStackId) await loadStack(selectedStackId);
          if (result.status === "succeeded") setNotice("Provisioning job completed.");
          else setError(result.error_summary ?? `Provisioning job ${result.status}.`);
        }
      } catch (err) { setError(err instanceof Error ? err.message : "Could not refresh provisioning job"); }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [activeOrgId, api, latestJob, load, loadStack, selectedStackId]);

  async function createTarget(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!activeOrgId) return;
    setBusy("target"); setError(""); setNotice(""); setExternalId("");
    try {
      const common = { name: targetName, provider: providerType, account_id: accountId.trim(), region, state_bucket: stateBucket.trim(), state_key_prefix: statePrefix.trim() };
      const body = providerType === "aws" ? {
        ...common, role_arn: roleArn.trim(),
      } : providerType === "azure" ? {
        ...common, tenant_id: azureTenantId.trim(), resource_group_name: azureResourceGroup.trim(),
        state_resource_group: azureStateResourceGroup.trim(), state_container: azureStateContainer.trim(),
        state_tenant_id: (azureStateTenantId || azureTenantId).trim(), state_subscription_id: (azureStateSubscriptionId || accountId).trim(), state_client_id: azureStateClientId.trim(),
      } : {
        ...common, gcp_service_account_email: gcpTargetServiceAccount.trim(),
        gcp_state_project_id: (gcpStateProjectId || accountId).trim(),
        gcp_state_service_account_email: gcpStateServiceAccount.trim(),
      };
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/targets`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() }, body: JSON.stringify(body),
      });
      setExternalId(result.external_id ?? "");
      setNotice(providerType === "aws"
        ? "AWS target registered. Configure the customer IAM role trust policy with this ExternalId, then verify the connection."
        : providerType === "azure"
          ? "Azure target registered. Confirm Azure Lighthouse delegation and direct Blob state-container access, then verify the connection."
          : "GCP target registered. Confirm the WIF principal can impersonate the separate target and state service accounts, then verify the project and GCS state bucket.");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not register cloud target"); }
    finally { setBusy(""); }
  }

  async function verifyTarget(id: string) {
    if (!activeOrgId) return;
    setBusy(`verify:${id}`); setError(""); setNotice("");
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/targets/${id}/verify`, { method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() }, body: JSON.stringify({}) });
      setLatestJob(result.job ?? null);
      setNotice(result.job ? `${targets.find((item) => item.id === id)?.provider?.toUpperCase() ?? "Cloud"} target verification job ${result.job.id} queued.` : "Target is already verified.");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not verify AWS target"); }
    finally { setBusy(""); }
  }

  async function createStack(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!activeOrgId) return;
    setBusy("stack"); setError(""); setNotice("");
    try {
      const inputs = templateKey === "private_s3_bucket" || templateKey === "secure_gcp_storage_bucket" ? { bucket_name: resourceName.trim() }
        : templateKey === "private_ecr_repository" ? { repository_name: resourceName.trim() }
        : templateKey === "secure_azure_storage_account" ? { storage_account_name: resourceName.trim() }
        : templateKey === "gcp_artifact_registry" ? { repository_id: resourceName.trim() }
        : { registry_name: resourceName.trim() };
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/stacks`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() },
        body: JSON.stringify({ target_id: targetId, name: stackName, template_key: templateKey, inputs }),
      });
      setSelectedStackId(result.id); setNotice(`Stack ${result.name} created from the approved template. No cloud resources have been changed.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create stack"); }
    finally { setBusy(""); }
  }

  async function requestPlan(id: string) {
    if (!activeOrgId) return;
    setBusy("plan"); setError(""); setNotice(""); setLatestJob(null);
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/stacks/${id}/plan`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() }, body: JSON.stringify({}),
      });
      setLatestJob(result.job); setNotice(`Terraform plan job ${result.job.id} queued. A plan does not change cloud resources.`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not request Terraform plan"); }
    finally { setBusy(""); }
  }

  async function approvePlan(plan: Plan) {
    if (!activeOrgId || !canApprove) return;
    setBusy(`approve:${plan.id}`); setError(""); setNotice("");
    try {
      let costReview = plan.cost_review;
      if (!costReview) {
        const estimate = Number(costEstimate);
        if (!Number.isFinite(estimate) || estimate <= 0 || !costRationale.trim() || costRationale.trim().length < 12) {
          throw new Error("Enter a positive monthly cost estimate and at least 12 characters of rationale.");
        }
        const reviewed = await api(`/v1/organizations/${activeOrgId}/provisioning/plans/${plan.id}/cost-review`, {
          method: "POST", body: JSON.stringify({
            plan_sha256: plan.plan_sha256, monthly_cost_delta: costEstimate,
            currency: costCurrency, rationale: costRationale.trim(), confirm_customer_estimate: true,
          }),
        });
        costReview = reviewed.review as PlanCostReview;
        if (!reviewed.can_approve) {
          setNotice("Cost review saved. Approval is blocked because the declared change would exceed an active FinOps budget. Adjust the design or budget and generate a fresh Terraform plan.");
          await loadStack(selectedStackId);
          return;
        }
      }
      if (costReview?.impact_status === "over_budget") {
        throw new Error("This immutable cost review is over budget. Generate a fresh Terraform plan after resolving the budget impact.");
      }
      await api(`/v1/organizations/${activeOrgId}/provisioning/plans/${plan.id}/approve`, {
        method: "POST", body: JSON.stringify({ plan_sha256: plan.plan_sha256, confirm_resource_actions: true }),
      });
      setNotice("FinOps cost review completed and exact plan hash approved by your owner/admin account. Apply remains a separate action.");
      await loadStack(selectedStackId);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not review or approve plan"); }
    finally { setBusy(""); }
  }

  async function applyPlan(plan: Plan) {
    if (!activeOrgId || !canApprove) return;
    const changes = plan.summary.resource_changes ?? [];
    const description = changes.map((item) => `${item.address}: ${item.actions.join(", ")}`).join("\n");
    const providerName = targets.find((item) => item.id === selectedStack?.target_id)?.provider?.toUpperCase() ?? "cloud";
    if (!window.confirm(`Apply this exact approved plan?\n\n${description}\n\nThis will create resources in the customer ${providerName} account and may incur cloud charges.`)) return;
    setBusy(`apply:${plan.id}`); setError(""); setNotice(""); setLatestJob(null);
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/plans/${plan.id}/apply`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() }, body: JSON.stringify({}),
      });
      setLatestJob(result.job); setNotice(`Approved plan apply job ${result.job.id} queued.`);
      await load(); await loadStack(selectedStackId);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not queue apply"); }
    finally { setBusy(""); }
  }

  async function downloadSourceExport(delivery: Delivery) {
    if (!activeOrgId) return;
    let token = await getAccessToken();
    if (!token) throw new Error("Your sign-in session is unavailable. Please sign in again.");
    const url = `${API}/v1/organizations/${encodeURIComponent(activeOrgId)}/provisioning/deliveries/${encodeURIComponent(delivery.id)}/download`;
    const send = (accessToken: string) => fetch(url, { headers: { Authorization: `Bearer ${accessToken}` }, cache: "no-store" });
    let response = await send(token);
    if (response.status === 401) {
      token = await getAccessToken({ forceRefresh: true }) ?? "";
      if (token) response = await send(token);
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : `Download failed (${response.status})`);
    }
    const objectUrl = window.URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = `byoc-source-export-${delivery.stack_id}.zip`;
    document.body.appendChild(anchor); anchor.click(); anchor.remove();
    window.URL.revokeObjectURL(objectUrl);
  }

  async function createSourceExport() {
    if (!activeOrgId || !selectedStack) return;
    setBusy("source-export"); setError(""); setNotice("");
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/stacks/${selectedStack.id}/exports`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() }, body: JSON.stringify({}),
      });
      setDeliveryCallback({ delivery_id: result.delivery.id, token: result.callback_token, secret_name: result.callback_setup.github_secret, mode: "source export" });
      setNotice("Customer-owned Terraform source package generated. Downloading the ZIP now.");
      await downloadSourceExport(result.delivery);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not generate customer source export"); }
    finally { setBusy(""); }
  }

  async function createGitHubPullRequest() {
    if (!activeOrgId || !selectedStack || !selectedRepositoryId) return;
    setBusy("github-pr"); setError(""); setNotice("");
    try {
      const result = await api(`/v1/organizations/${activeOrgId}/provisioning/stacks/${selectedStack.id}/github-pull-request`, {
        method: "POST", headers: { "Idempotency-Key": newIdempotencyKey() },
        body: JSON.stringify({ repository_id: selectedRepositoryId }),
      });
      setDeliveryCallback({ delivery_id: result.delivery.id, token: result.callback_token, secret_name: result.callback_setup.github_secret, mode: "GitHub pull request" });
      setNotice(`Customer-controlled infrastructure PR created: ${result.delivery.pull_request_url}`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not create GitHub provisioning PR"); }
    finally { setBusy(""); }
  }

  return (
    <main className="console-page">
      <div className="console-page-heading">
        <div><div className="console-kicker">INFRASTRUCTURE · BUILD</div><h1>Provisioning</h1><p>Governed AWS, Azure and Google Cloud infrastructure provisioning using fixed, reviewed Terraform templates.</p></div>
        <button className="console-button secondary" onClick={() => { void load(); if (selectedStackId) void loadStack(selectedStackId); }}>Refresh</button>
      </div>

      {error && <div className="console-global-alert error">{error}</div>}
      {notice && <div className="console-global-alert success">{notice}</div>}
      {latestJob && <div className="console-notice-card"><strong>Latest job:</strong> {latestJob.kind} · <span className={`console-status ${stateClass(latestJob.status)}`}>{latestJob.status.replaceAll("_", " ")}</span>{latestJob.error_summary && <p>{latestJob.error_summary}</p>}</div>}

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">STEP 1</div><h2>Connect a customer cloud account</h2></div><span className="console-count-pill">AWS + Azure + GCP · v0.16.0</span></div>
        <p className="console-help">AWS uses STS AssumeRole with ExternalId. Azure uses Lighthouse delegation plus a separate Blob state identity. GCP uses Workload Identity Federation to impersonate two distinct customer service accounts: one for project resources and one for GCS state. Never enter service-account private keys, client secrets, storage keys or SAS tokens here.</p>
        {canCreate ? <form className="console-form infra-form-grid" onSubmit={createTarget}>
          <label>Cloud provider<select value={providerType} onChange={(e) => { const next = e.target.value as "aws" | "azure" | "gcp"; setProviderType(next); setRegion(next === "aws" ? "ap-south-1" : next === "azure" ? "eastus" : "asia-south1"); setTargetName(next === "aws" ? "AWS sandbox" : next === "azure" ? "Azure sandbox" : "GCP sandbox"); setExternalId(""); }}><option value="aws">Amazon Web Services</option><option value="azure" disabled={!azureProvisioningEnabled}>Microsoft Azure{azureProvisioningEnabled ? "" : " (not enabled)"}</option><option value="gcp" disabled={!gcpProvisioningEnabled}>Google Cloud{gcpProvisioningEnabled ? "" : " (not enabled)"}</option></select></label>
          <label>Target name<input required minLength={2} maxLength={120} value={targetName} onChange={(e) => setTargetName(e.target.value)} /></label>
          <label>{providerType === "aws" ? "AWS account ID" : providerType === "azure" ? "Azure subscription ID" : "Google Cloud project ID"}<input required value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder={providerType === "aws" ? "123456789012" : providerType === "azure" ? "00000000-0000-0000-0000-000000000000" : "customer-gcp-project"} /></label>
          <label>Region / location<input required value={region} onChange={(e) => setRegion(e.target.value)} placeholder={providerType === "aws" ? "ap-south-1" : providerType === "azure" ? "eastus" : "asia-south1"} /></label>
          {providerType === "aws" ? <>
            <label className="infra-field-wide">Customer IAM role ARN<input required value={roleArn} onChange={(e) => setRoleArn(e.target.value)} placeholder="arn:aws:iam::123456789012:role/ByocProvisioning" /></label>
            <label className="infra-field-wide">S3 state bucket (pre-created)<input required value={stateBucket} onChange={(e) => setStateBucket(e.target.value)} placeholder="customer-terraform-state" /></label>
          </> : providerType === "azure" ? <>
            <label>Customer Microsoft Entra tenant ID<input required value={azureTenantId} onChange={(e) => setAzureTenantId(e.target.value)} placeholder="00000000-0000-0000-0000-000000000000" /></label>
            <label>Delegated resource group<input required value={azureResourceGroup} onChange={(e) => setAzureResourceGroup(e.target.value)} /></label>
            <label>State Storage Account<input required value={stateBucket} onChange={(e) => setStateBucket(e.target.value)} placeholder="byocstate123456" /></label>
            <label>State resource group<input required value={azureStateResourceGroup} onChange={(e) => setAzureStateResourceGroup(e.target.value)} /></label>
            <label>State Blob container<input required value={azureStateContainer} onChange={(e) => setAzureStateContainer(e.target.value)} /></label>
            <label>State subscription ID<input value={azureStateSubscriptionId} onChange={(e) => setAzureStateSubscriptionId(e.target.value)} placeholder="Defaults to managed subscription" /></label>
            <label>State identity tenant ID<input required value={azureStateTenantId} onChange={(e) => setAzureStateTenantId(e.target.value)} placeholder="Customer tenant ID (same as above usually)" /></label>
            <label>State identity application (client) ID<input value={azureStateClientId} onChange={(e) => setAzureStateClientId(e.target.value)} placeholder="Required for production workload identity; blank for local Azure CLI" /></label>
            <p className="console-help infra-field-wide">The platform identity must be delegated on the managed resource group. The state app must separately have Storage Blob Data Contributor directly on the state container: Azure Lighthouse does not grant Blob data-plane access.</p>
          </> : <>
            <label className="infra-field-wide">Target project service account email<input required type="email" value={gcpTargetServiceAccount} onChange={(e) => setGcpTargetServiceAccount(e.target.value)} placeholder="byoc-provisioner@customer-project.iam.gserviceaccount.com" /></label>
            <label>GCS state bucket (pre-created)<input required value={stateBucket} onChange={(e) => setStateBucket(e.target.value)} placeholder="customer-byoc-tfstate" /></label>
            <label>State bucket project ID<input required value={gcpStateProjectId} onChange={(e) => setGcpStateProjectId(e.target.value)} placeholder="state-project-id" /></label>
            <label className="infra-field-wide">Separate GCS state service account email<input required type="email" value={gcpStateServiceAccount} onChange={(e) => setGcpStateServiceAccount(e.target.value)} placeholder="byoc-tfstate@state-project.iam.gserviceaccount.com" /></label>
            <p className="console-help infra-field-wide">The BYOC WIF principal must be allowed to impersonate both service accounts. Grant the target account only the custom provisioning role in this project. Grant the state account Storage Object Admin plus bucket metadata read access on this bucket only.</p>
          </>}
          <label>Terraform state key prefix<input required value={statePrefix} onChange={(e) => setStatePrefix(e.target.value)} /></label>
          <div className="infra-field-wide"><button className="console-button primary" disabled={busy === "target"}>{busy === "target" ? "Registering…" : `Register ${providerType.toUpperCase()} target`}</button></div>
        </form> : <p className="console-help">Your organization role does not permit creating provisioning targets.</p>}
        {externalId && <div className="console-notice-card"><strong>One-time ExternalId</strong><p>Copy this value into the customer IAM role trust relationship. It is not shown in the target list.</p><code className="infra-token">{externalId}</code><button className="console-button secondary small" onClick={() => void navigator.clipboard.writeText(externalId)}>Copy ExternalId</button></div>}
        <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Target</th><th>Account / subscription · region</th><th>Identity / tenant</th><th>Status</th><th>Action</th></tr></thead><tbody>
          {targets.map((target) => <tr key={target.id}><td><strong>{target.name}</strong><br/><small>{target.id}</small></td><td>{target.account_id}<br/>{target.region}</td><td><small>{target.provider === "aws" ? target.role_arn : target.provider === "gcp" ? target.gcp_service_account_email : target.tenant_id}</small></td><td><span className={`console-status ${stateClass(target.status)}`}>{target.status.replaceAll("_", " ")}</span></td><td>{target.status !== "verified" && canCreate ? <button className="console-button secondary small" disabled={busy === `verify:${target.id}`} onClick={() => void verifyTarget(target.id)}>Verify access</button> : "—"}</td></tr>)}
          {!targets.length && <tr><td colSpan={5}>{loading ? "Loading targets…" : "No cloud provisioning target registered."}</td></tr>}
        </tbody></table></div>
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">STEP 2</div><h2>Create a stack from a supported template</h2></div></div>
        <p className="console-help">The current release supports fixed AWS, Azure and GCP templates. It does not accept arbitrary HCL, update or destroy existing resources, or automatically remediate drift.</p>
        {canCreate ? <form className="console-form infra-form-grid" onSubmit={createStack}>
          <label>Verified cloud target<select required value={targetId} onChange={(e) => { setTargetId(e.target.value); const provider = targets.find((item) => item.id === e.target.value)?.provider; setTemplateKey(provider === "azure" ? "secure_azure_storage_account" : provider === "gcp" ? "secure_gcp_storage_bucket" : "private_s3_bucket"); }}><option value="">Select target</option>{targets.filter((item) => item.status === "verified").map((item) => <option key={item.id} value={item.id}>{item.provider.toUpperCase()} · {item.name} · {item.account_id}</option>)}</select></label>
          <label>Stack name<input required value={stackName} onChange={(e) => setStackName(e.target.value)} /></label>
          <label>Template<select value={templateKey} onChange={(e) => setTemplateKey(e.target.value as typeof templateKey)}>{selectedTarget?.provider === "azure" ? <><option value="secure_azure_storage_account">Secure Azure Storage Account</option><option value="azure_container_registry">Azure Container Registry (admin disabled)</option></> : selectedTarget?.provider === "gcp" ? <><option value="secure_gcp_storage_bucket">Secure Google Cloud Storage bucket</option><option value="gcp_artifact_registry">Docker Artifact Registry (immutable tags)</option></> : <><option value="private_s3_bucket">Private S3 bucket</option><option value="private_ecr_repository">Private ECR repository</option></>}</select></label>
          <label>{templateKey === "private_s3_bucket" ? "Globally unique bucket name" : templateKey === "private_ecr_repository" ? "ECR repository name" : templateKey === "secure_azure_storage_account" ? "Azure Storage Account name" : templateKey === "azure_container_registry" ? "Azure Container Registry name" : templateKey === "secure_gcp_storage_bucket" ? "Globally unique GCS bucket name" : "Artifact Registry repository ID"}<input required value={resourceName} onChange={(e) => setResourceName(e.target.value)} placeholder={templateKey === "private_s3_bucket" ? "byoc-assets-12345" : templateKey === "private_ecr_repository" ? "byoc-api" : templateKey === "secure_azure_storage_account" ? "byocassets1234" : templateKey === "azure_container_registry" ? "byocregistry1234" : templateKey === "secure_gcp_storage_bucket" ? "byoc-assets-12345" : "byoc-api"} /></label>
          <div className="infra-field-wide"><button className="console-button primary" disabled={busy === "stack" || !targetId}>{busy === "stack" ? "Creating…" : "Create stack"}</button></div>
        </form> : <p className="console-help">Your organization role does not permit creating stacks.</p>}
      </section>

      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">STEP 3</div><h2>Review plan, approve and apply</h2></div><span className="console-count-pill">Human approval required</span></div>
        <div className="console-form infra-form-grid"><label className="infra-field-wide">Stack<select value={selectedStackId} onChange={(e) => setSelectedStackId(e.target.value)}><option value="">Select stack</option>{stacks.map((stack) => <option key={stack.id} value={stack.id}>{stack.name} · {stack.template_key} · {stack.status}</option>)}</select></label></div>
        {selectedStack && <div className="console-notice-card"><strong>{selectedStack.name}</strong><p>{selectedStack.template_key} v{selectedStack.template_version} · state key: <code>{selectedStack.state_key}</code></p><span className={`console-status ${stateClass(selectedStack.status)}`}>{selectedStack.status.replaceAll("_", " ")}</span>{canCreate && !["applying", "deployed", "reconciliation_required"].includes(selectedStack.status) && <p><button className="console-button primary" disabled={busy === "plan" || selectedStack.status === "planning"} onClick={() => void requestPlan(selectedStack.id)}>{busy === "plan" ? "Queueing…" : "Generate Terraform plan"}</button></p>}</div>}
        {plans.map((plan) => <div className="console-notice-card" key={plan.id}>
          <div className="console-section-heading"><div><strong>Plan {plan.id}</strong><p className="console-help">SHA-256: <code>{plan.plan_sha256}</code></p></div><span className={`console-status ${stateClass(plan.status)}`}>{plan.status.replaceAll("_", " ")}</span></div>
          <p>Creates: {plan.summary.create_count ?? 0} · No-op: {plan.summary.no_op_count ?? 0} · Expires: {new Date(plan.expires_at).toLocaleString()}</p>
          <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Terraform address</th><th>Actions</th></tr></thead><tbody>{(plan.summary.resource_changes ?? []).map((change) => <tr key={change.address}><td><code>{change.address}</code></td><td>{change.actions.join(", ")}</td></tr>)}</tbody></table></div>
          {plan.cost_review && <div className="console-notice-card">
            <strong>FinOps cost-impact review · {plan.cost_review.impact_status.replaceAll("_", " ")}</strong>
            <p>Customer-declared monthly delta: {plan.cost_review.currency} {plan.cost_review.monthly_cost_delta}. Review SHA-256: <code>{plan.cost_review.review_sha256.slice(0, 16)}…</code></p>
            <p className="console-help">{plan.cost_review.budget_snapshot.message ?? "Estimate checked against the matching active budgets."} This planning estimate is not a provider quote or guaranteed bill.</p>
            {plan.cost_review.budget_snapshot.budgets?.map((budget) => <p key={budget.budget_id ?? budget.name}>{budget.name ?? budget.budget_id}: projected {budget.currency} {budget.projected_month_end_with_change ?? "—"} / limit {budget.monthly_limit ?? "—"}</p>)}
          </div>}
          {plan.status === "planned" && canApprove && !plan.cost_review && <div className="console-form infra-form-grid">
            <label>Estimated monthly cost increase<input type="number" min="0.01" step="0.01" required value={costEstimate} onChange={(event) => setCostEstimate(event.target.value)} /></label>
            <label>Estimate currency<select value={costCurrency} onChange={(event) => setCostCurrency(event.target.value)}><option value="INR">INR · Indian Rupee</option><option value="USD">USD · US Dollar</option><option value="EUR">EUR · Euro</option><option value="GBP">GBP · Pound Sterling</option></select></label>
            <label className="infra-field-wide">Estimate rationale<input required minLength={12} maxLength={500} value={costRationale} onChange={(event) => setCostRationale(event.target.value)} /></label>
            <p className="console-help infra-field-wide">This is a planning estimate supplied by your team. BYOC compares it to imported spend and matching active budgets; it is not a cloud-provider price quote.</p>
            <div className="infra-field-wide"><button className="console-button primary" disabled={busy === `approve:${plan.id}`} onClick={() => void approvePlan(plan)}>{busy === `approve:${plan.id}` ? "Reviewing cost impact…" : "Review cost impact and approve"}</button></div>
          </div>}
          {plan.status === "planned" && canApprove && plan.cost_review && plan.cost_review.impact_status !== "over_budget" && <button className="console-button primary" disabled={busy === `approve:${plan.id}`} onClick={() => void approvePlan(plan)}>Approve reviewed plan</button>}
          {plan.cost_review?.impact_status === "over_budget" && <p className="console-global-alert error">Approval blocked by FinOps budget guardrail. Generate a new plan after revising the infrastructure or the approved budget.</p>}
          {plan.status === "approved" && canApprove && <button className="console-button primary" disabled={busy === `apply:${plan.id}`} onClick={() => void applyPlan(plan)}>Apply approved plan</button>}
          {plan.status === "reconciliation_required" && <p className="console-global-alert error">Do not retry automatically. Inspect the provider resources and the customer's Terraform state before recovery.</p>}
        </div>)}
        {!plans.length && <p className="console-empty-state">Select a stack and generate a plan. Planning does not create or change AWS resources.</p>}
      </section>
      <section className="console-section-card">
        <div className="console-section-heading"><div><div className="console-kicker">STEP 4 · CUSTOMER EXECUTION MODES</div><h2>Export source or open a GitHub pull request</h2></div><span className="console-count-pill">Customer controls state and execution</span></div>
        <p className="console-help">Choose a supported stack to generate a customer-owned Terraform package. BYOC does not run Terraform in either mode. The GitHub path writes only into a selected, connected repository and opens a pull request; it never applies infrastructure from this action.</p>
        <div className="console-form infra-form-grid">
          <label className="infra-field-wide">Selected stack<select value={selectedStackId} onChange={(e) => setSelectedStackId(e.target.value)}><option value="">Select stack</option>{stacks.map((stack) => <option key={stack.id} value={stack.id}>{stack.name} · {stack.status}</option>)}</select></label>
          <div><button className="console-button primary" disabled={!selectedStack || !canCreate || !selectedStackSupportsCustomerDelivery || !!busy} onClick={() => void createSourceExport()}>{busy === "source-export" ? "Generating ZIP…" : "Download customer Terraform ZIP"}</button></div>
          <label>Selected GitHub repository<select value={selectedRepositoryId} onChange={(e) => setSelectedRepositoryId(e.target.value)} disabled={!selectedStackSupportsCustomerDelivery}><option value="">Select a selected repository</option>{repositories.map((repo) => <option key={repo.repository_id} value={repo.repository_id}>{repo.full_name} · {repo.default_branch}</option>)}</select></label>
          <div><button className="console-button secondary" disabled={!selectedStack || !canCreate || !selectedStackSupportsCustomerDelivery || !selectedRepositoryId || !!busy} onClick={() => void createGitHubPullRequest()}>{busy === "github-pr" ? "Creating PR…" : "Create GitHub pull request"}</button></div>
        </div>
        {selectedStackTarget?.provider === "azure" && <p className="console-help">Azure customer-owned source export and GitHub PR workflows are not included in v0.15.0. Azure managed provisioning remains available through the reviewed plan and approval workflow above.</p>}
        {selectedStackSupportsCustomerDelivery && !repositories.length && <p className="console-help">No selected GitHub repositories are available. Connect the GitHub App and select a repository in <Link href="/console/integrations">Integrations</Link> first.</p>}
        {deliveryCallback && <div className="console-notice-card">
          <strong>Customer CI callback token — copy it to GitHub now</strong>
          <p>{deliveryCallback.mode} · delivery <code>{deliveryCallback.delivery_id}</code>. The token is scoped to this delivery and is not included in the source package.</p>
          <code className="infra-token">{deliveryCallback.token}</code>
          <p>Store it as GitHub Actions secret <code>{deliveryCallback.secret_name}</code>. Configure repository variable <code>BYOC_STATUS_URL</code> with your publicly reachable HTTPS BYOC provisioning API base URL. Do not commit the token.</p>
          <button className="console-button secondary small" onClick={() => void navigator.clipboard.writeText(deliveryCallback.token)}>Copy callback token</button>
        </div>}
        <div className="console-section-heading"><div><h3>Customer delivery history</h3><p className="console-help">Source packages and GitHub pull requests created for this organization.</p></div></div>
        <div className="console-table-wrap"><table className="console-table"><thead><tr><th>Delivery</th><th>Mode / destination</th><th>Status</th><th>Updated</th><th>Action</th></tr></thead><tbody>
          {deliveries.map((delivery) => <tr key={delivery.id}>
            <td><strong>{delivery.id}</strong><br/><small>Stack {delivery.stack_id}</small><br/><small>SHA-256 {delivery.package_sha256.slice(0, 16)}…</small></td>
            <td>{delivery.mode === "github_pr" ? <>{delivery.repository_full_name ?? "GitHub"}<br/>{delivery.branch_name}</> : "Customer Terraform ZIP"}</td>
            <td><span className={`console-status ${stateClass(delivery.status)}`}>{delivery.status.replaceAll("_", " ")}</span>{delivery.status_detail && <><br/><small>{delivery.status_detail}</small></>}</td>
            <td>{new Date(delivery.updated_at).toLocaleString()}</td>
            <td>{delivery.mode === "source_export" ? <button className="console-button secondary small" disabled={busy === `download:${delivery.id}`} onClick={() => { setBusy(`download:${delivery.id}`); void downloadSourceExport(delivery).catch((err) => setError(err instanceof Error ? err.message : "Download failed")).finally(() => setBusy("")); }}>Download ZIP</button> : delivery.pull_request_url ? <a href={delivery.pull_request_url} target="_blank" rel="noreferrer">Open PR</a> : "—"}</td>
          </tr>)}
          {!deliveries.length && <tr><td colSpan={5}>No customer deliveries yet.</td></tr>}
        </tbody></table></div>
      </section>
      <section className="console-section-card"><div className="console-kicker">SCOPE LIMITS · v0.16</div><p>Managed execution supports two fixed AWS, two Azure and two GCP create-only templates. Customer source export/GitHub PR delivery remains AWS-only. Azure Container Registry is private and requires a customer Private Endpoint/DNS path. GCP Artifact Registry private networking is not provisioned automatically. Arbitrary Terraform, updates, replacements, deletes and automatic remediation remain disabled.</p></section>
    </main>
  );
}
