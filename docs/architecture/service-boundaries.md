# Microservices boundaries and ownership

## Principles

- Independently deployable services with owned APIs, storage, tests, Dockerfiles, CI and operational SLOs.
- Service-owned data: no cross-service database reads/writes. Use APIs or versioned events.
- Prefer a small number of clear domain services over one service per table or helper function.
- Use synchronous REST for immediate queries/commands; use durable workflows and asynchronous events for long-running operations.
- Use an API Gateway/BFF for customer traffic. Internal service communication must use workload identity/mTLS in production.
- Use a transactional outbox for database changes that publish events. Consumers must be idempotent.

## Initial services in the local starter

| Component/service | Responsibility | Owns |
|---|---|---|
| Keycloak (local IdP) | User sign-in/sign-up and OIDC token issuance | User credentials and identity records |
| Catalog | Public generic architecture catalogue and template metadata | Versioned catalogue definitions |
| Organization | Organizations, memberships, projects and tenant authorization | Organization, membership and project records |
| Entitlements | Trial state, plan entitlements and limits | Organization entitlement records |
| Architecture Advisor | Requirements normalization, recommendations and customization validation | Later: architecture versions and decisions |

Keycloak owns identity credentials; organization-service stores the OIDC subject, not passwords. The local entitlement service grants a configurable founding trial through an internal endpoint. Payment verification is not implemented yet.

## Target domain services

| Service | Responsibilities | Data ownership |
|---|---|---|
| Identity Provider | OIDC/SAML authentication, user lifecycle, MFA and sessions | Identity credentials and IdP user records (Keycloak or selected managed IdP) |
| Organization/Tenant | Tenant directory, membership, roles and authorization checks | Organizations, memberships, invitations and role assignments |
| Project | Project/environment hierarchy and policy inheritance | Projects, environments, labels |
| Cloud Connection | Delegated identity onboarding, verification, rotation, revocation | Connection metadata, provider capability state; never a long-lived cloud secret bucket |
| Catalog | Generic architecture patterns and immutable template metadata | Catalog releases and compatibility matrices |
| Architecture Advisor | Requirements, recommendations, customization and architecture versions | Architecture specifications and version history |
| Cost Estimation | Provider pricing ingestion and workload-based estimates | Pricing snapshots and estimate assumptions |
| Provisioning | Plan jobs, approval bindings, execution state and reconciliation | Provisioning jobs, plan metadata/hashes and state references |
| Deployment | Git integration, builds, release records and rollout/rollback | Build/deployment/release metadata |
| Existing Infrastructure | Discovery snapshots, resource graph, adoption/import workflow | Inventory and adoption mapping |
| Preview Environment | PR preview lifecycle, quotas, TTL and cleanup | Preview environment records |
| Monitoring/FinOps | Telemetry summaries, drift, usage/cost anomalies | Observations and optimization recommendations |
| Billing/Entitlements | Subscription ledger, verified payment events, quotas and entitlements | Billing ledger, invoices, entitlement state |
| Audit | Append-only security/admin/change events and exports | Audit events and retention metadata |
| Notification | Email/webhook/in-app notifications | Delivery jobs and templates |
| AI Gateway/Agent Control | Skills, MCP, tool authorization, context redaction and model routing | Agent registrations, scoped tokens/permissions and AI job audit |

## Service communication

- Customer request enters API Gateway/BFF.
- Gateway validates the access token and supplies a signed tenant/user context; downstream services still enforce authorization.
- Provisioning and deployment commands create durable workflow records before returning a job ID.
- Temporal coordinates long-running steps. Activities are idempotent and use bounded retries.
- Domain events are published through a transactional outbox and consumed through at-least-once delivery with deduplication.
- Event schemas are versioned. Consumers tolerate unknown optional fields and old event versions during rolling deployments.

## Failure isolation

Use timeouts, circuit breakers, bounded exponential backoff with jitter, bulkheads/worker pools, queue limits, dead-letter queues, health/readiness checks and graceful degradation. A notification failure must not fail provisioning; a monitoring outage must not stop already-running customer workloads; an entitlement or policy uncertainty must fail closed for new privileged operations. A worker crash during apply triggers reconciliation, not blind retry.

## Data architecture

Start with one managed PostgreSQL cluster if cost warrants it, but use separate databases or strongly isolated schemas/users per service. Each service owns its migrations. Redis is cache/coordination only, never the source of truth. Store encrypted source bundles and Terraform artifacts in tenant-scoped object storage. Terraform state requires separate controls, locking and restricted access.
