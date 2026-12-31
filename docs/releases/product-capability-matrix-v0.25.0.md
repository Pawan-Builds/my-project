# BYOC Platform product capability matrix — v0.25.0

This matrix distinguishes code paths that exist from capabilities that are limited or still require real customer/provider acceptance. A passing unit test, an HTTP 200, a healthy container or a simulated run does not prove a production cloud workflow.

## Implemented product surfaces

| Area | Implemented surface | Qualification boundary |
|---|---|---|
| Identity | Keycloak OIDC login/session integration and shared JWT validation | Production IdP hardening, domain/TLS and multi-identity acceptance still required |
| Organizations and workspaces | Organization creation, membership/roles, projects, persistent preferred workspace and workspace profile editing | Prove two-user/two-tenant isolation and host/database restore in staging |
| Public catalogue | Build, Identify and Adapt reference architecture catalogue with explicit maturity/limitations | Reference/limited patterns are not guarantees that every deployment combination is supported |
| Architecture Advisor / Studio | Deterministic recommendations, customization, saved architecture records and cost estimates | It is not an autonomous AI design/operations agent and does not provision by itself |
| Cloud discovery | AWS, Azure and GCP discovery code paths; customer-side discovery for Docker, Kubernetes, VMs and on-prem environments | Requires customer-approved least-privilege access, enrolled agent and reconciliation against provider inventory |
| Provisioning | Selected provider templates, Terraform plan/apply workflow, hash-bound approval, worker execution, verification and recovery paths | Only explicitly supported templates; test IAM, state locking, approval freshness, failure cleanup and restore in disposable accounts |
| Infrastructure adoption | Discovery/adoption assessment and supported import/export bundle paths | AWS resource allowlist is limited; Azure/GCP automatic import/state execution is not generally shipped |
| GitHub integration | GitHub App integration surfaces, repository access and signed/deduplicated webhook handling | Requires production App registration, least-privilege permissions, webhook/revocation acceptance |
| CI/CD | Pipeline service and worker, source/configuration checks, pipeline event processing and execution modes | Real build/scan/push needs isolated mTLS BuildKit, registry and KMS-backed secrets; `SIMULATED` is not a build |
| Application deployment | Deployment service, target enrollment/agent lifecycle, rollout and rollback paths, preview-related APIs | Requires public HTTPS control plane and a real enrolled customer agent; validate health and rollback on a canary |
| FinOps | Cost estimation, budgets/usage views and provider billing ingestion paths | Reconcile actual imported billing exports; estimates are not invoices |
| Governance | Read-only drift assessment, policy and compliance posture/finding/acknowledgement workflows | Scope is the BYOC-managed stack; no automatic remediation unless separately approved |
| Audit | Provisioning audit history, hash-chain integrity checks and bounded evidence export | Hash chaining is tamper-evident relative to stored chain heads, not independent WORM certification |
| Billing and entitlements | Free/Base/Professional/Enterprise plans, INR price contract, 18% GST calculations, Razorpay flow, manual NEFT/RTGS reconciliation, usage ledger and entitlement checks | Configure production merchant/webhook details; test success, failure, replay, cancellation, refund/reconciliation and tax/accounting workflow |
| Console | Dashboard pages for overview, catalogue, clusters/infrastructure, audit, agents, settings, billing, pipelines, deployments and other operations | Some pages display capability/status information; only backed APIs should be represented as live controls |
| Validation | Per-service tests, full-platform CI/release workflow, dashboard build, Terraform validation, Compose image builds and local runtime smoke | External cloud, security, payment, restore and real-customer acceptance remain separate gates |

## Limited or configuration-dependent capabilities

- AWS/Azure/GCP discovery and provisioning require customer account roles/identity federation and permissions. A local service being healthy does not establish a cloud connection.
- Provisioning is limited to the resource templates/adapters implemented and enabled for each provider. Do not advertise blanket support for every resource type.
- AWS adoption/import covers only the explicitly implemented resource allowlist. Azure/GCP automatic import is not equivalent to their discovery/provisioning paths.
- Kubernetes inventory is read-only; this is not a hosted Kubernetes control plane or arbitrary cluster mutation engine.
- Docker/Compose/VM/on-prem discovery requires the customer-side agent. It is not proof of general workload portability.
- Real application builds require isolated BuildKit with mTLS, registry credentials and production-grade secret encryption. Local simulation is only a configuration/test path.
- Deployment and rollback require an enrolled, reachable customer-side agent and an actual target runtime.
- FinOps output is only as reliable as the imported cloud billing data, account mapping, period and currency reconciliation.
- Bank-transfer UTR submission is not proof of payment; an authorized operator must reconcile actual bank credit before paid entitlement activation.
- Hash-chain audit evidence does not independently provide WORM retention or regulatory certification.

## Not shipped / defer until implemented and accepted

- Autonomous AI agents for operations/troubleshooting and a customer-scoped MCP server. The current advisor is deterministic.
- Self-service SAML federation, SCIM provisioning and complete enterprise identity lifecycle/policy controls.
- Long-lived personal API tokens.
- Supported Helm/OCI control-plane installer and air-gapped update channel. Kubernetes inventory must not be described as full Helm deployment support.
- Built-in outbound email/Slack notification delivery.
- Signed standalone customer-agent installer.
- Self-hosted control-plane installer/operational update channel.
- General-purpose Azure/GCP infrastructure import and automatic Terraform state adoption.

## Release policy

Only enable and market the precise capability/provider/resource/runtime combinations that passed staging acceptance. Keep simulated, reference, limited and blocked integrations clearly distinguished from live execution.
