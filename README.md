# BYOC Platform — Startup.v2/startupV2

This repository is developed through incremental, additive patches. Do not replace the project directory or reset Docker volumes when installing a version patch.

## Current implementation baseline

- v0.7–v0.8: read-only infrastructure discovery and customer-controlled AWS adoption.
- v0.9–v0.10: managed AWS provisioning and worker reliability.
- v0.11–v0.12: customer deployment modes and application delivery.
- v0.13–v0.14: Architecture Studio, cost estimation and FinOps.
- v0.15: Azure managed provisioning foundation (Azure Lighthouse, customer Blob state identity, StorageV2 and ACR templates).
- v0.16: GCP managed provisioning foundation (WIF/ADC, separate target/state service accounts, GCS state and Artifact Registry templates).
- v0.17: Multi-cloud governance, read-only Terraform refresh-only drift detection, metadata-only findings and manual remediation proposals.
- v0.18: Continuous compliance monitors, durable scheduled assessments, posture scoring and findings for BYOC-managed stacks.

See the version-specific build and production-readiness reports for the current validation boundary.

## v0.15.0

Read `PATCH-INSTRUCTIONS-v0.15.0.md` before installation and `docs/provisioning/azure-v0.15.md` before onboarding an Azure target. Azure is disabled by default. Local WSL testing may use Azure CLI mode; hosted deployments must use workload identity.

The file `.env.v0.15.template` is a sanitized reference, not a replacement for the ignored local `.env`. Merge the non-secret settings, generate all placeholders locally, then run `python scripts/validate-env-v015.py --file .env`.

## General safety

- Never commit `.env`, credentials, state files, plan artifacts, token files or customer data.
- Keep AWS access-key variables empty and use SSO/workload roles.
- Production requires managed identity, KMS, versioned migrations, isolated workers, network controls, monitoring and a rehearsed recovery plan.
- Passing unit tests is not equivalent to live-cloud validation or production certification.


## v0.16.0 — GCP provisioning foundation

The provisioning service supports a third provider, Google Cloud, alongside AWS and Azure. v0.16.0 adds WIF/ADC source authentication, separate target/state service-account impersonation, a customer-owned GCS Terraform backend with native state locking, and two fixed create-only templates: secured GCS Storage and IAM-restricted Artifact Registry.

Start with `docs/provisioning/gcp-target-setup-v0.16.md`. GCP is disabled by default. For local development, add `.env.v0.16.gcp.example` settings to the ignored `.env`, run `make prepare-gcp-adc-local`, then enable `PROVISIONING_GCP_ENABLED=true` and `GCP_AUTH_MODE=adc`. Hosted production must use an `external_account` WIF configuration; service-account key JSON and ADC user credentials are rejected in production.

The initial GCP release is not yet Cloud Run/GKE application deployment and does not support existing-resource import, private endpoint/DNS management, drift remediation, updates, destroy or arbitrary HCL. Complete the v0.16 production-readiness gates before onboarding critical customer projects.

## v0.17.0 — Governance & Drift Detection

The provisioning console now includes `/console/governance` for workspace-scoped governance policies, read-only Terraform refresh-only drift assessments, metadata-only policy findings, acknowledgements and manual remediation proposals across verified AWS, Azure and GCP managed stacks. A proposal never executes a cloud change; actual remediation must use a separately reviewed and approved workflow. Install using `PATCH-INSTRUCTIONS-v0.17.0.md` and review `docs/provisioning/governance-v0.17.md` plus `PRODUCTION_READINESS-v0.17.0.md` before customer use.

## v0.18.0 — Continuous Compliance Monitoring & Security Posture

Adds one scheduled compliance monitor per organization-managed stack, durable worker scheduling, read-only refresh-only drift assessments, six fixed control-plane rules, posture scoring, assessment/finding history and a `/console/compliance` dashboard. Install using `PATCH-INSTRUCTIONS-v0.18.0.md`; review `docs/provisioning/compliance-v0.18.md` and `PRODUCTION_READINESS-v0.18.0.md`. This is a BYOC managed-stack control set, not a full CSPM scanner or compliance certification. Assessments do not run Terraform apply or automatically modify customer resources.


## v0.21.0 — Persistent workspaces, freemium access and verified subscriptions

v0.21.0 persists the preferred workspace by immutable OIDC subject in the Organizations database, keeps the local Postgres/Redis/Keycloak Docker volumes external and stable, and refuses to silently create a replacement database volume when it detects an older Compose-managed data volume. It adds workspace persistence diagnostics and duplicate-workspace prevention when the browser remembers a workspace but the API returns no memberships.

The public website, catalogue, pricing and dashboard page previews are browseable without a paid subscription. New organizations are Free by default. Paid capabilities remain gated by service-side entitlements. As of v0.23.0, the four commercial plans are Free, Base, Professional and Enterprise; paid checkout uses server-priced Razorpay orders or direct NEFT/RTGS bank transfer. Razorpay access is activated only after captured-payment verification (or a valid captured-payment webhook); bank transfers remain pending until an authorized operator reconciles the exact credited amount. No automatic debit or renewal is performed.

Upgrade using `PATCH-INSTRUCTIONS-v0.21.0.md`. Run `make migrate-v021`, then `make test-workspace-persistence test-volume-persistence test-freemium-billing`. Use `make diagnose-workspace-persistence` if a previously selected workspace is not returned. Never use `docker compose down -v` on a database containing workspace or customer data; use `make down`.


## v0.22.0 — Product Surface Completion & Capability Transparency

v0.22.0 makes workspace profile settings editable by owners/admins with server-side validation and unique slug enforcement, corrects the Discovery Agents feature gate, repairs the homepage delivery-workflow anchor, adds a public capability matrix and improves deployment-agent enrollment prerequisites. The public product surfaces distinguish available, configuration-dependent, limited-scope and not-shipped functionality; local pipeline simulation is explicitly not described as a successful build. No database migration is required. Install using `PATCH-INSTRUCTIONS-v0.22.0.md`, run the organization, catalogue and dashboard checks, then complete the provider/identity/build-runner staging checklist.


## v0.22.1 — Catalogue contract and real-customer acceptance

v0.22.1 corrects the public catalogue maturity contract: design patterns are labelled `reference`, constrained operational workflows are labelled `limited`, and every entry carries a capability note. The catalogue validates this metadata at startup and returns defensive copies. It also removes the retired static Clusters & Environments mock by routing that legacy entry to the operational Infrastructure inventory, clarifies that autonomous AI/MCP agents are not shipped while linking to the live customer-side discovery-agent workflow, and fixes product-surface regression checks to test the actual implementation instead of a non-existent enrollment button on the AI Agents page.

The release adds a read-only customer acceptance runner (`scripts/customer_acceptance_v0221.py`) for platform health, API route contracts, public pages, catalogue metadata, authenticated workspace/billing views and paid-feature entitlement behavior. It never provisions, deploys, mutates resources or charges a payment method. See `docs/operations/customer-acceptance-v0.22.1.md` for Free/paid staging runs and the evidence matrix.


## v0.23.0 — Razorpay, NEFT/RTGS and four-plan billing

The commercial plan catalogue is now exactly Free, Base, Professional and Enterprise. Pricing is displayed exclusive of GST. Yearly billing is 12 months prepaid at the published monthly-equivalent rate; monthly billing is one month prepaid at 1.30 times that rate. Checkout calculates 18% GST and displays the taxable amount, tax and final total. Razorpay and NEFT/RTGS are offered for all paid plans when the operator has completed their respective configuration. Razorpay is recommended for Base; bank transfer is recommended for Professional and Enterprise. Professional is highlighted as the recommended plan.

Razorpay orders are created server-side in paise; checkout callback verification includes a server-side payment fetch and requires a captured payment. Webhooks are validated against the raw request body and deduplicated. Bank UTR submission is not proof of payment and never grants access by itself; an authorized operator must reconcile the exact bank credit. No automatic debit or auto-renewal is used. See `PATCH-INSTRUCTIONS-v0.23.0.md` and `PRODUCTION_READINESS-v0.23.0.md`. Legacy Stripe database references are retained only for historical compatibility; new Stripe checkout/webhook flows are not active.

## v0.23.1 — CI/CD reliability hotfix

v0.23.1 fixes the source issues reported by the v0.23.0 GitHub Actions run: 80 Ruff findings across eight services, the organization-service test import path, and the missing `/console/build` landing page. It does not alter billing, payment behavior, migrations or cloud provisioning. Apply `PATCH-INSTRUCTIONS-v0.23.1.md` and verify the complete GitHub Actions run before release promotion. See `BUILD_STATUS-v0.23.1.md` for the exact local test evidence and outstanding checks.

## v0.23.3 — Consolidated CI/CD reliability hotfix

The v0.23.3 patch corrects service test import paths, the entitlements CI shared-package dependency, the reported Ruff finding, Azure Terraform formatting checks, and the `/console/build` route tracking issue. Apply `PATCH-INSTRUCTIONS-v0.23.3.md` on top of v0.23.2 and review `BUILD_STATUS-v0.23.3.md` before treating the release as complete. The hosted Ruff, Terraform, dashboard build and image-publishing gates must still pass.
