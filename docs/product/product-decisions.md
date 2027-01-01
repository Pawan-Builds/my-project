# Product decisions — approved direction (working baseline)

Date: 2026-12-09  
Status: Product direction approved for implementation; all features remain subject to validation and staged delivery.

## 1. Positioning

A catalogue-led, AI-assisted, multi-cloud BYOC infrastructure and DevOps platform. Customers describe the application they are building, compare suitable architecture patterns, edit the proposed design, and then choose how infrastructure and delivery should be managed in their own cloud accounts.

## 2. Catalogue-first customer experience

The first product screen is a generic, public catalogue. It is not a personalized design or a provisionable Terraform plan.

The catalogue has three top-level workflows:

1. **Identify existing** — read-only discovery and inventory of supported cloud resources, Kubernetes clusters, Docker/Compose hosts, VMs and on-premises environments.
2. **Adapt existing** — assess and progressively adopt selected resources into platform visibility/management. Import and state ownership are resource-specific and must be reviewed before any apply.
3. **Build new** — select a versioned, tested architecture template and create new infrastructure after the appropriate paid entitlement and approvals.

The customer can browse generic sample architectures before payment. Customer-specific recommendations, full blueprint artifacts, reusable source bundles and execution features require an active, verified paid subscription. Legacy trial records do not unlock premium access in the v0.21 pay-only model.

## 3. Architecture Advisor

After the catalogue, provide a natural-language and structured questionnaire experience. The engine should:

- Ask about the application, language/runtime, services, database, cache, traffic, region, budget, availability, recovery and current infrastructure.
- Recommend multiple technically valid choices when possible (for example Docker Compose, managed containers, or Kubernetes/Helm).
- Explain why each option fits and list limitations, operational responsibilities and cost drivers.
- Let the customer edit the design using controlled fields and supported extension points.
- Validate provider/region/runtime compatibility, security policy, cost assumptions and template version before source generation.
- Save versioned architecture decisions and change history.

AI may interpret requirements and explain results. Deterministic validators, versioned templates and policy checks make the final provisionable definition. AI must not autonomously invent and apply arbitrary infrastructure.

## 4. Entitlements, trials and payment

### Public catalogue

Generic examples, broad capability descriptions and illustrative/non-binding cost examples may be visible without payment. Do not disclose a customer's personalized architecture or executable source bundle in the public catalogue.

### Founding launch trial

- Initial campaign: 30 days across Launch, Growth, Business and Enterprise trial tiers.
- The trial must grant the selected tier's feature set, with explicit quotas and safety limits. High-cost/enterprise-only capabilities may require onboarding approval, but must be described transparently.
- Cloud-provider bills are always the customer's responsibility when using their own cloud account, including on the Free plan.
- A trial is an entitlement state, not proof of payment. Payment status must come from verified payment-provider webhooks.
- Trial length must be configurable by campaign/plan, not hard-coded.
- After initial customer acquisition, test 14-day and 7-day trials using conversion, activation, support burden and unit economics. Do not retroactively shorten a trial already promised to a customer.

### Permanent/demo Playground

A separate restricted 7-day DevOps Playground provides a sample repository/application and a small CI/CD run (checkout, tests, container build, scan and sample deployment). It has strict compute/time quotas, no production cloud credentials, no arbitrary privileged Docker socket access, TTL cleanup, and explicit disclosure that customer cloud charges do not apply unless the customer separately connects their own account. This is distinct from the historical founding-trial promotion, which is not part of the v0.21 pay-only access policy.

### Paid/trial product entitlements

Once a customer has an active, verified paid subscription, the selected plan exposes only the personalized Architecture Advisor and infrastructure deliverables implemented for that plan. Reusable source bundles and any unimplemented execution capabilities remain separately gated. Legacy trial status does not grant premium access under the v0.21 pay-only model.

## 5. Customer execution modes

1. **Managed execution** — platform generates and protects a plan; authorized customer approves the exact plan; isolated worker applies it.
2. **Source-code export** — downloadable, versioned source bundle: relevant Terraform/OpenTofu modules, Dockerfile/Compose, Kubernetes manifests, Helm chart, CI/CD starter, architecture manifest, README and validation information. Exclude credentials, secrets, Terraform state and saved execution plan binaries by default.
3. **Customer Git execution** — write reviewed source to a customer-owned repository; customer pipeline runs checks/plan/apply using customer-owned identities and approval rules.

Source export must be portable and usable independently of the platform, with provider/runtime assumptions and external dependencies documented. Generated artifacts must be versioned and tested. This is different from exporting Terraform state or a saved `.tfplan`.

## 6. Preview environments

Two separate experiences:

- **DevOps Playground:** one-week public sandbox for evaluating the product with a safe sample application.
- **Customer PR preview environments:** after subscription/trial, a Git provider webhook may create an ephemeral environment for a pull request. Enforce quotas, per-PR identity/namespace/resource boundaries, optional sanitized test data, TTL, and cleanup on merge/close. Provide manual cleanup and orphan reconciliation. Never clone production secrets/data by default.

## 7. Existing infrastructure adoption

Make Identify / Adapt / Build visibly separate workflows. Discovery is read-only first. Adoption is an explicit, resource-by-resource process: map ownership, assess import support, capture current state, generate an adoption plan, review drift and destructive effects, then require approval before management changes. Avoid blanket import and avoid changing existing resources just because they were discovered.

Support targets progressively: AWS/Azure/GCP resources, managed/self-managed/on-prem Kubernetes, Docker/Compose hosts and VMs. Kubernetes connectors should use restricted RBAC and outbound-only communication where possible. Host connectors should be customer-installed, scoped, updateable and revocable; do not remotely execute arbitrary shell commands by default.

## 8. AI, Skills, agents and MCP

- AI Skills package repeatable instructions and tool workflows for architecture discovery, migration assessment, deployment diagnosis, cost explanation and runbook assistance.
- MCP server exposes the same authenticated APIs/policies as the UI. Read-only tools are the default.
- Agents receive scoped service identities/tokens, not human credentials. Apply tenant/project/environment/resource scoping, expiry, rate limits and audit.
- Read-only tools may inspect catalogue, architecture, inventory, deployment state and redacted logs.
- Write operations require policy authorization; infrastructure changes still require plan review/approval. Destruction, permission broadening and secret export are deny-by-default.
- AI troubleshooting summarizes evidence from logs/events/metrics/traces and suggests mitigations. It must redact secrets, distinguish facts from hypotheses and never execute remediation autonomously without explicit customer authorization and policy checks.

## 9. Enterprise product

Plan for SAML 2.0/OIDC SSO, SCIM provisioning/deprovisioning, custom RBAC, separation of duties, policy-as-code, approval policies, audit export/retention, SIEM integration, IP allowlists/private connectivity, data residency controls, customer-managed keys where supported, backup/restore evidence and self-hosted control-plane deployment. Do not market certifications or compliance guarantees without independent assessment and appropriate scope.

## 10. Cloud-provider expansion

Initial adapter targets: AWS, Azure and Google Cloud. Design a common provider capability contract. Scaleway is a possible fourth provider after the first three adapters and customer demand justify it. Its Kubernetes products include Kapsule (Scaleway-managed Kubernetes) and Kosmos (managed multi-cloud Kubernetes control plane); provider-specific service/region differences must remain visible rather than hidden by a lowest-common-denominator abstraction.


## v0.21 freemium access and subscription activation

- The public marketing site, generic architecture catalogue, plan information, and dashboard page previews are available without payment.
- New workspaces are created on the permanent Free plan and do not begin a paid tier or trial by selecting a plan in the browser.
- Existing founding-trial records already granted under earlier offers are preserved for historical/audit purposes, but the pay-only entitlement policy does not treat trial status as premium access.
- Premium page layouts remain discoverable in preview mode. Premium data and write actions are protected by service-side entitlement checks; hiding or disabling a browser control is not an authorization boundary.
- (Superseded by v0.23.0) The initial payment-provider direction used Stripe subscription webhooks. New checkout no longer uses Stripe.
- Current v0.23.0 payment methods are Razorpay and NEFT/RTGS. Razorpay paid access requires server-side captured-payment verification or a valid signed captured-payment webhook. A bank UTR alone never grants access; an operator must reconcile exact credited funds.
- Razorpay API keys, webhook secret, billing admin key and bank beneficiary details remain server-side. Checkout is disabled until required gateway, bank and legal/tax configuration is complete.
- Workspace membership and the preferred workspace are stored against the immutable OIDC subject. Email addresses are not used to infer membership.
- Local PostgreSQL, Redis, and Keycloak volumes are external Compose volumes so normal container recreation does not remove them. Operators must back up volumes and must not manually delete them; use `make down` rather than volume-pruning commands.


## v0.21.0 — persistent workspaces and freemium access

- Workspace identity is keyed by the immutable OIDC `sub` claim, never email. Membership rows and the preferred workspace live in PostgreSQL.
- The preferred workspace is resolved server-side on each authenticated load; browser storage is only a convenience fallback.
- Existing Compose volume names are explicitly retained as external volumes. `make up` checks for existing Compose-labelled volumes and refuses to silently switch to a new empty volume when an older data volume is found.
- Do not use `docker compose down -v` for a local installation containing workspace/customer data. Use `make down`.
- Public routes and dashboard previews remain browseable without a paid plan. Free workspaces can view the public catalogue, page structure, plan details and usage overview. Paid execution is gated in the API by verified entitlements, not by browser visibility alone.
- A new workspace is always Free. Paid access is activated only by a verified Stripe subscription webhook mapped to a configured Stripe Price ID. A checkout redirect or client-supplied plan name never grants access.
- Existing trial and paid records are not rewritten by the Free default; however, trial records remain browse-only and only a verified active paid subscription unlocks premium components.


## v0.23.0 — commercial pricing and payment policy

- Exactly four public plans: Free, Base, Professional and Enterprise.
- Effective 2027-01-01, published paid monthly-equivalent prices for yearly billing are Base ₹35,000, Professional ₹95,000 and Enterprise ₹1,75,000. Monthly billing remains 30% higher (₹45,500, ₹1,23,500 and ₹2,27,500). All prices are exclusive of 18% GST; backend checkout calculates GST and the final payable amount.
- Yearly is 12 months prepaid; monthly is one month prepaid. No auto-debit and no auto-renewal.
- Displayed plan prices exclude GST; checkout adds 18% GST and shows the tax breakdown and total.
- Razorpay and NEFT/RTGS are offered for every paid plan once configured. Razorpay is recommended for Base; bank transfer for Professional and Enterprise. Professional is the featured recommended plan.
- Razorpay captured-payment verification or exact bank-credit operator reconciliation is the only paid activation path. Payment attempt/UTR submission alone does not grant entitlements.
- Refund handling, statutory tax configuration and live payment acceptance are production launch gates and must not be represented as complete until independently tested and approved.
