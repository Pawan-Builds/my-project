# Production readiness — v0.32.0 + v0.33.0

## Implemented in source

- Apply lease expiry or an agent-reported apply failure no longer silently replays a deployment. It is moved to `needs_reconciliation`, including when the agent is offline.
- Reconciliation is read-only for Docker Compose, Kubernetes and Helm. An exact immutable-image match plus a healthy runtime state is required to mark an interrupted deployment successful.
- Reconciliation evidence is tenant-scoped, records the reporting agent ID/version, is append-only through the service API, hash-attributed and exposed in the deployment detail response.
- Unknown, degraded and mismatched runtime observations remain blocked. Retry or cancellation of a `needs_reconciliation` deployment is allowed only after an agent reports the deployment absent. Owners/admins can explicitly request another inspection.
- Metrics are protected by `X-Internal-Service-Key`; they do not expose organization labels or user identifiers.
- PostgreSQL backup archives are verified with `pg_restore --list`; SHA-256 manifests are written with mode 0600. Production backup invocation must include `--require-encryption --age-recipient ...`.
- Restore tests require an explicit confirmation flag, reject targets with user tables, do not use `pg_restore --clean`, use a single transaction and emit evidence only after verification.
- The Cilium policy helper fails before apply when the exact CRD/API, Cilium readiness, L7 proxy or expected cluster context is missing.

## Not certified by this patch

This patch does not automatically copy backups to offsite storage, manage your age private key, configure retention/object lock, operate a Prometheus/Grafana stack, deploy Cilium into clusters that do not already use it, or run provider-specific network acceptance tests. Those are operator/platform responsibilities and must be configured and evidenced before production workloads are enabled.

## Release gate

Run `make test-release-v033` in the project environment. The release gate intentionally composes the v0.31 gate with v0.32/v0.33 tests and static validation. Then perform the live acceptance items in `docs/operations/v0.32-v0.33-rollout.md`.
