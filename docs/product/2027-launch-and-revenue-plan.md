# BYOC Platform — 2027 product, customer and revenue plan

**Planning period:** 1 January–31 December 2027
**Commercial targets by 31 December 2027:** 10–12 paying customer organisations and at least ₹20 lakh of recognised subscription revenue before GST. Track annual contract bookings and cash collection as separate targets. These are management targets, not guaranteed outcomes.

## 1. Positioning

Build a customer-cloud infrastructure operations platform for engineering teams that need controlled delivery, existing-infrastructure discovery, provisioning governance and cloud cost visibility without handing ownership of their cloud accounts or provider bills to BYOC.

**Proposed positioning statement:**

> BYOC gives engineering teams one governed workflow to discover customer-owned infrastructure, review and execute delivery changes, and understand the budget impact before infrastructure changes are approved.

Do not position BYOC as a clone of another vendor. Qovery's current public product describes Kubernetes in customer cloud accounts/on-prem, GitOps deployment, preview environments, agents, provisioning, observability, security and optimization. Humanitec documents workload specifications and a platform orchestrator that reads desired resources and provisions through drivers. Harness Cost Management describes allocation by team/workload, budget/anomaly governance and Kubernetes-level cost attribution. Those are useful category references, but BYOC's initial differentiation should be the joined workflow between a saved infrastructure plan, an explicit customer cost estimate, FinOps budget context and a final pre-apply recheck. Do not claim parity with any vendor's feature set or compliance credentials.

## 2. Target customer profile

Start with Indian B2B SaaS, AI product and digital businesses that:

- run production workloads in AWS, Azure or GCP; existing Kubernetes/on-prem environments are initial read-only discovery conversations unless the precise adoption/deployment path has passed acceptance;
- have roughly 5–50 engineers, no large internal platform team, and frequent deployments or infrastructure changes;
- need customer-owned cloud accounts, audit evidence, cost ownership and a reviewable change process;
- currently combine GitHub Actions/GitLab CI, Terraform, cloud consoles and spreadsheets, and feel operational friction across those tools.

This is an initial hypothesis. Validate it through customer interviews; do not assume team size or cloud spend predicts willingness to pay.

## 3. Customer outcome and first pilot

Sell a scoped outcome, not a feature catalogue. A first 2–4 week pilot should select one low-risk non-production scope that is explicitly supported by the current capability matrix (for example, one of the curated provider resource templates) and produce:

1. a read-only inventory of the customer's chosen cloud scope;
2. a documented architecture/deployment path and responsibility boundary;
3. a Git-connected pipeline only where the selected real build/deploy runtime has passed customer acceptance; otherwise document the existing pipeline integration and keep any simulated pipeline clearly labelled;
4. one saved infrastructure plan for a supported template with a customer-reviewed cost impact;
5. source-labelled FinOps import/coverage, currency reconciliation and an agreed budget threshold;
6. an audit-evidence handover and an operator runbook.

The customer owns the cloud account, resources, state backend and cloud-provider charges. BYOC receives only the specific short-lived/least-privilege access required by the approved workflow. The customer signs off any execution. Never run a destructive plan in a pilot.

**Commercial pilot hypothesis:** a fixed-scope, paid pilot priced around one Base monthly fee (₹35,000 + GST), credited against an annual subscription if converted within an agreed window. Validate the willingness-to-pay before making it a universal policy. Do not promise free migration, unlimited engineering or production uptime outside a signed agreement.

## 4. Pricing reference

Current catalogue values from v0.43:

| Plan | Annual commitment, monthly equivalent | Monthly billing | Annual contract value before GST |
|---|---:|---:|---:|
| Free | ₹0 | ₹0 | ₹0 |
| Base | ₹35,000/month | ₹45,500/month | ₹4,20,000 |
| Professional | ₹95,000/month | ₹1,23,500/month | ₹11,40,000 |
| Enterprise | ₹1,75,000/month | ₹2,27,500/month | ₹21,00,000 |

GST is charged additionally at the configured 18% rate. GST collections are liabilities, not revenue. Monthly billing is 30% above the yearly monthly-equivalent price. Annual subscriptions are recognized over the service period; upfront cash collection/bookings must not be reported as the same thing as recognized revenue.

Illustrative pre-GST bookings: five annual Base customers would represent ₹21 lakh of annual contract value; two annual Professional customers would represent ₹22.8 lakh. Those examples do not mean the full amount is immediately recognised as revenue. For ₹20 lakh of recognised revenue at the Base annual-equivalent rate, the business needs about 58 paid customer-months (₹20,00,000 ÷ ₹35,000), before discounts and churn. For example, ten Base-equivalent customers active for six months would generate ₹21 lakh recognised revenue before GST. A quarterly cohort of 2 customers in Q1, 3 more in Q2, 3 more in Q3 and 2 more in Q4, all retained and billed at Base-equivalent rates from the start of each quarter, represents 75 customer-months or ₹26.25 lakh. This is an illustrative target scenario, not a forecast; late starts, pilots, discounts, churn and collection failures reduce it. Track booked ACV, cash collected, GST, MRR, ARR, churn, refunds and accounting revenue separately.

## 5. 2027 customer acquisition milestones

| Period | Product/customer milestone | Sales target (planning assumption) |
|---|---|---|
| Jan–Mar | Complete v0.44/v0.45 acceptance, harden one repeatable pilot path, recruit design partners | 2 paid pilots; 1–2 production conversions |
| Apr–Jun | Publish one measurable case study, improve onboarding and deployment handover | 3–4 cumulative paying customers |
| Jul–Sep | Standardize templates, support and cost review; add a second repeatable workload pattern | 6–8 cumulative paying customers |
| Oct–Dec | Focus on conversion, renewal/expansion and referrals; freeze non-essential feature work | 10–12 cumulative paying customers; evaluate ₹20 lakh target against booked and recognized revenue separately |

These milestones are targets only. Reforecast monthly from actual pipeline conversion, delivery capacity and retention.

## 6. Weekly go-to-market operating rhythm

Start with founder-led sales. Every week:

- identify 20 target accounts and 2–3 relevant technical/business contacts per account;
- send individual problem-specific outreach, not bulk feature spam;
- conduct discovery calls and record cloud, deployment, FinOps, security and buying-owner details;
- run demonstrations using a public sample environment, then agree on a scoped customer-owned pilot;
- issue a written statement of work, success criteria, security boundary and price before doing customer-specific engineering;
- log objections and lost reasons; use them to change the product or target profile.

Track the funnel as a hypothesis: target accounts → positive replies → discovery meetings → qualified opportunities → technical demos → paid pilots → annual contracts. Record the real conversion rates before increasing outreach volume.

## 7. Product roadmap after v0.45

| Release | Product objective | Release gate |
|---|---|---|
| v0.44 | FinOps-aware immutable provisioning change review | PostgreSQL migration 0010, API/worker double-check, tenant/role and stale-plan tests |
| v0.45 | Live customer launch-readiness checklist | endpoint/role/tenant checks; no mock green states; dashboard build |
| v0.46 | Pilot acceptance pack and evidence export | customer-approved scope, backup/restore evidence, support/incident checklist |
| v0.47 | Customer-side read-only discovery coverage | provider acceptance in disposable accounts; least-privilege and revoke tests |
| v0.48 | Repeatable application delivery workflow | real image build/push/deploy and rollback acceptance for each advertised runtime |
| v0.49 | FinOps data normalization and unit-cost reporting | source reconciliation, currency/credit/discount semantics, data coverage disclosure |
| v0.50 | Enterprise access and operational governance hardening | SSO/SCIM only when actually implemented, audit/retention controls, independent testing |

Do not release a feature merely because its UI exists. The current baseline only provisions a curated set of S3/ECR, Azure Storage/ACR and GCS/Artifact Registry resources under their specific identity and account controls; it is not arbitrary Terraform or complete Kubernetes/Helm PaaS parity. Existing Kubernetes/on-prem and general cloud inventory are read-only until an explicitly accepted execution path is shipped. Keep the capability matrix honest about simulated pipelines, limited adoption/import, deterministic (not autonomous) architecture guidance, and SAML/SCIM/MCP/self-hosted-control-plane features that are not shipped.

## 8. Launch gates before the first production customer

- Complete full release chain from a clean checkout, including PostgreSQL migrations, Docker image build, TypeScript/dashboard production build and Terraform validation.
- Execute staging plan/approval/apply/rollback/reconciliation using a disposable AWS account; repeat for Azure/GCP only when their product claims are enabled.
- Verify backup encryption, offsite retention, restore rehearsal, key recovery and database access policy.
- Verify SSO/token signature validation, tenant isolation, role boundaries, secret redaction, rate limits, CORS, TLS, incident response and vulnerability handling.
- Complete independent penetration testing and close material findings; publish only security/compliance claims supported by current evidence.
- Execute customer acceptance and define support hours, incident escalation, data retention/deletion, DPA/subprocessors, cloud responsibility and service availability terms.
- Have contracts, GST invoicing, payment reconciliation and accounting treatment reviewed by qualified Indian legal/tax/accounting professionals.

## 9. Competitive references and the BYOC differentiation

- **Qovery** is the closest BYOC/application-platform reference: its public documentation covers cloud/on-prem Kubernetes, GitOps, preview environments, agents, provisioning, observability, governance and optimization. BYOC should compete on an equally clear customer-owned cloud boundary, reviewed operations and a much tighter change-to-budget approval story—not on unverified claims of full feature parity.
- **Humanitec** is a platform-orchestration reference: its Score/workload specification and driver model show how platform teams can expose golden paths while retaining resource governance. BYOC can evolve its architecture catalogue and supported Terraform templates toward governed workload blueprints, but should keep its provider/resource support explicit.
- **Harness Cost Management** is a FinOps reference for allocation to teams/workloads, budgets, anomalies, Kubernetes attribution and chargeback/showback. BYOC already has imported-spend budget and allocation workflows; the differentiated near-term value is using that cost context in a plan review and checking it again before apply.

The objective is a focused product wedge, not a long feature checklist. Do not copy competitor text, UI, trademarks or proprietary implementation. Reassess the product matrix quarterly using live customer feedback and actual shipped evidence.

## 10. Management dashboard

Review weekly: qualified pipeline value, next-step date, number of discovery calls/demos/pilots, paid conversion, MRR/ARR/ACV, cash collected, recognized revenue, GST payable, refunds, cloud/support cost, gross margin, time-to-first-success, deployments per customer, incidents, support hours and renewal risk.

The north star is not the number of features shipped. It is customers who complete a safe, repeatable workflow, renew, and refer another customer.

## Reference reading

- Qovery product introduction: https://www.qovery.com/docs/getting-started/introduction
- Qovery BYOC model: https://www.qovery.com/learn/byoc
- Humanitec Platform Orchestrator overview: https://developer.humanitec.com/platform-orchestrator/docs/platform-orchestrator/overview/
- Humanitec Score: https://developer.humanitec.com/platform-orchestrator/docs/platform-orchestrator/score/
- Harness Cloud AI Cost Management: https://www.harness.io/products/cloud-ai-cost-management

These are category references, not an endorsement or proof that BYOC has equivalent coverage.
