# BYOC incident response — v0.36

## Roles

Every production incident has an Incident Commander (IC), an Operations Lead and a Communications Lead. The IC owns severity, timeline and go/no-go decisions. The Operations Lead runs mitigations and preserves evidence. The Communications Lead updates affected customers through the approved status channel. One person may hold more than one role for a small incident, but the IC must be explicit.

## Severity

- **SEV-1:** suspected cross-tenant data exposure, credential compromise, unauthorized infrastructure change, loss/corruption of production customer data, or broad production unavailability. Page immediately; freeze risky automated actions; isolate affected control-plane/worker paths; revoke exposed credentials; preserve audit and provider evidence.
- **SEV-2:** material degradation affecting multiple customers, failed provisioning/deployment recovery, sustained SLO burn, or backup/restore failure with a viable secondary recovery path. Assign an owner immediately and mitigate before routine feature work.
- **SEV-3:** limited single-customer impact without evidence of data exposure, recoverable worker backlog, or a non-critical integration degradation. Track to a committed remediation and communicate the workaround.

## First 15 minutes

1. Acknowledge the alert and record `alertname`, service, environment, first-seen time and a new incident ID.
2. Assign IC, Operations and Communications roles. Open a timestamped incident log.
3. Determine impact scope without enumerating or exposing another tenant's data. Use correlation/request IDs, service logs and deployment/audit event IDs.
4. For suspected credential or tenant boundary compromise, pause affected execution queues and provisioning mutations, revoke/rotate the implicated identity, and preserve read-only evidence before cleanup.
5. For a failed rollout, stop repeated retries, inspect deployment reconciliation evidence, and roll back only to the last verified immutable artifact. Never blindly replay a partially applied infrastructure operation.
6. For suspected data loss, stop write-capable workers and follow the v0.35 restore drill procedure. Do not overwrite a live database to test recovery.
7. Notify customers with confirmed impact and next update time; avoid speculating about cause or scope.

## Alert runbooks

- `service-down`: check target health, container/pod restarts, last deployment, database connectivity and credential rotation. Do not disable authentication on `/internal/prometheus-metrics` to make a scrape green.
- `service-readiness`: inspect `/ready`, database migration state, DNS, TLS and dependencies. Liveness and readiness are separate; do not restart a healthy process for a dependency-only readiness failure without checking impact.
- `high-error-rate`: inspect the service's 5xx rate, correlated request IDs, dependency errors and recent release. Roll back only if a regression is established.
- `high-latency`: inspect p95, database pool saturation, queue backlog and provider API latencies. Avoid logging request bodies or tenant identifiers during debugging.
- `slo-burn`: prioritize mitigation over root-cause debate; consider disabling a risky operation, pausing workers or rolling back.

## Closure and follow-up

Close only after customer impact has stopped, queue/reconciliation state is understood, backups remain recoverable, credentials are rotated where needed, and monitoring is green for the agreed observation window. Complete a blameless post-incident review within five business days, including timeline, customer impact, contributing factors, recovery validation, corrective actions, owners and due dates. Do not mark a security incident closed until the security owner accepts the containment and retest evidence.
