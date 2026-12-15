# Product and engineering roadmap

The roadmap is dependency-driven, not a calendar promise. Do not skip an exit gate to meet a target date.

## Milestone 0 — local catalogue and advisor foundation (v0.1)

- Public sample catalogue and Identify / Adapt / Build navigation.
- Configurable entitlement service and deterministic Architecture Advisor.
- Local Docker Compose and per-service CI foundations.

Completed in v0.1. Personalized endpoints at that stage were not yet authenticated.

## Milestone 1A — sign-in, organizations and tenant foundation (v0.2)

- Local Keycloak OIDC sign-in/sign-up using Authorization Code + PKCE.
- Organization service, owner membership, project endpoints and tenant checks.
- Idempotent founding-trial assignment at workspace creation.
- JWT signature/JWKS validation, issuer and authorized-party checks.
- Advisor endpoints require token, membership and entitlement.

Completed as a local development foundation in v0.2. Production IdP hardening, API audience validation, invitation flows, migration tooling and full authorization coverage remain required.

## Milestone 1B — durable product records

- Database migrations via Alembic for service-owned databases.
- Persist architecture drafts, immutable versions and change history.
- Audit event contract and append-only records.
- API Gateway/BFF, versioned OpenAPI contracts and correlation IDs.

Exit: cross-tenant isolation tests pass for architecture records, plans, artifacts and audit paths.

## Milestone 2 — paid product foundation

- Billing integration and verified webhook ledger.
- Plan entitlements, usage meters, promo trial campaign configuration (30-day founding offer; later test 14 and 7 days).
- Paid/trial blueprint and source export entitlements.
- Generic public catalogue remains visible.

Exit: webhook replay/duplicate tests and entitlement reconciliation pass.

## Milestone 3 — architecture catalog and source generation

- Versioned AWS starter templates first.
- Region/resource compatibility, policy checks and real provider pricing inputs.
- Terraform/OpenTofu, Docker, Compose, Kubernetes and Helm source generation for individually tested templates.
- Deterministic source bundle and checksums.

Exit: generated bundles pass static, integration and create/update/no-op/destroy tests in a sandbox.

## Milestone 4 — safe managed provisioning (v0.9.0 foundation; v0.10.0 sandbox reliability)

- v0.9 adds a narrow AWS sandbox provisioning path with a dedicated API/worker and two fixed create-only templates (private S3 bucket and private ECR repository).
- v0.10 fixes provisioning-worker database discovery/startup with an explicit Docker network, DNS alias, readiness check and retry/backoff; it adds state bucket preflight, post-apply resource verification and an AWS SSO/STS sandbox bootstrap.
- Customer-owned S3 state, encrypted saved plans, plan hash binding, owner/admin approval and separate exact-plan apply.
- Idempotent jobs, bounded leases and explicit reconciliation for uncertain apply outcomes.
- Still outstanding: durable workflow orchestration (including Temporal decision), hardened external per-job isolation, broader provider/template coverage, complete policy engine, resource verification, revocation/failure injection and tested recovery.

Exit: worker crash, partial apply, API throttling, revoked permission and destroy simulations pass in disposable sandboxes; state, plan and worker isolation are independently reviewed. v0.9.0 is only the first restricted slice, not completion of this milestone.

## Milestone 5 — application delivery and preview environments

- GitHub App, isolated build workers, BuildKit, image scanning and registry push.
- Docker/Compose on approved hosts; then managed AWS containers.
- Customer PR preview environments with TTL and orphan cleanup.

Exit: build/deploy/rollback and PR cleanup end-to-end tests pass.

## Milestone 6 — existing infrastructure

- Identify: read-only inventory for AWS and supported Kubernetes first.
- Adapt: tested resource import and state adoption for a narrow set of resources.
- Add Docker/Compose host and VM connector only after threat model and agent hardening.

Exit: discovery is read-only, adoption has a reviewable diff, import is recoverable and no update occurs without approval.

## Milestone 7 — provider and developer ecosystem

- Azure and GCP adapters.
- CLI, stable REST API, Terraform provider for platform resources.
- AI Skills, MCP server, scoped agent identities and AI troubleshooting.
- Scaleway evaluation/adapter when customer demand and capability tests justify it.

Exit: API/CLI/provider compatibility tests and agent authorization/audit tests pass.

## Milestone 8 — enterprise and deployment hardening

- SAML/OIDC SSO, SCIM, custom RBAC and governance policies.
- Self-hosted control-plane package (Helm/OCI), update/backup/restore and optional air-gapped deployment design.
- Independent security testing, SRE runbooks and production beta.

Exit: production readiness checklist and contract/support model approved.
