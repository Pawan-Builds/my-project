# BYOC Platform — product capability matrix v0.45.0

This matrix is the customer-facing truth source for the first 2027 pilot cohort. A route or UI page does not by itself imply a complete provider/runtime feature.

| Area | Current state | Boundaries to disclose |
|---|---|---|
| BYOC ownership model | Customer-owned cloud target registration and short-lived/cross-account identity workflows exist | Customer owns and pays cloud-provider resources; exact permission scopes and cloud template combinations must be agreed |
| Multi-cloud target and provisioning | AWS, Azure and GCP target and execution code paths exist | Managed provisioning is limited to six curated resource templates: private S3, private ECR, secure Azure Storage, Azure Container Registry, secure GCS bucket and GCP Artifact Registry; provider enablement, IAM and staging acceptance required |
| Existing infrastructure | Read-only discovery/inventory for supported customer agents/providers | General-purpose import/adoption is limited; Kubernetes/on-prem inventory is not equivalent to arbitrary Kubernetes/Helm provisioning |
| Provisioning change review | Saved Terraform plan hash, approval binding, cost-review evidence, API/worker pre-apply checks | Monthly delta is customer-entered; not a live provider quote; budget coverage depends on imported data |
| Application CI/CD | Pipeline configuration/run service and worker | UI or simulated modes must be labelled; advertise a real build/push/deploy combination only after that exact runtime is verified |
| Deployments and previews | Deployment/agent/reconciliation paths exist | Customer-side agent reachability, actual target runtime, health/rollback acceptance and public TLS endpoint are required |
| FinOps | Imported daily spend, budgets/signals, CSV export, cost allocation/showback and plan-review budget preflight | No currency conversion; source/period coverage must be shown; provider bill semantics/credits need reconciliation; a customer estimate is not an invoice |
| Governance/compliance | Drift and posture assessment, findings, acknowledgements and audit chain | Does not mean BYOC is SOC 2/ISO certified; report scope and evidence window must be stated |
| Launch readiness | Live read-only checklist and downloadable point-in-time JSON report | Checklist is not certification and does not execute the missing setup steps |
| Identity and enterprise access | OIDC, JWT verification, workspace roles and entitlement enforcement | Do not claim complete SAML/SCIM lifecycle until shipped and externally accepted |
| AI and MCP | Deterministic Architecture Advisor and available product integrations | Autonomous operations/troubleshooting agents and a production customer-scoped MCP server are not generally shipped |
| Self-hosted control plane | Not shipped as a supported installer/update channel | Do not sell it until installation, upgrade, recovery and support processes are validated |
| Billing | INR Free/Base/Professional/Enterprise catalogue (Free ₹0; Base ₹35,000; Professional ₹95,000; Enterprise ₹1,75,000 monthly-equivalent on annual billing), Razorpay and manual NEFT/RTGS reconciliation code | Monthly billing is 30% higher; GST is additional. Production merchant/GST setup, refunds, webhook verification, reconciliation and tax/accounting acceptance required |

## Pilot rule

For the first production customers, sign a written scope limited to supported provider/template/runtime paths. Keep discovery read-only until a separate import/execution path has been accepted. Require customer-owned cloud accounts, least-privilege access, reviewable plans, explicit approval, budget context and a completed rollback/offboarding runbook.
