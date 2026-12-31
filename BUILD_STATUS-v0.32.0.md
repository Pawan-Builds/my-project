# BYOC build status — v0.32.0

## Scope

Durable deployment recovery and read-only runtime reconciliation.

## Implementation included

- Expired apply leases and agent-reported apply failures transition to `needs_reconciliation`; an uncertain apply is not replayed automatically.
- The recovery sweeper returns expired read-only reconciliation leases to a safe inspection queue.
- Agents receive a separate `reconcile` phase and inspect runtime state without changing resources.
- Docker Compose reconciliation checks the managed container image/state and repeats the configured HTTP health check.
- Kubernetes reconciliation checks the target Deployment's image, generation, ready replicas and availability.
- Helm reconciliation checks rendered workloads and live release-labelled pods; Helm values alone are not accepted as proof of the running image.
- Tenant-scoped evidence records the agent identity/version, desired and observed image information, attempt number and report hash.
- Retry/cancel remain blocked unless the latest evidence proves absence; unknown, degraded and mismatched results remain blocked. Owner/admin reinspection is audited.

## Validation performed in this authoring environment

- Runtime adapter unit tests: **8 passed** in an isolated run.
- Recovery sweeper tests: **3 passed** in an isolated run.
- Two deployment API recovery test cases (expired apply lease and failed apply): **2 passed**. The pytest process then failed to terminate cleanly in this runner, so the entire deployment-service suite is **not** claimed as passed.
- Python compileall for changed deployment and backup/restore modules: passed.
- Ruff is unavailable in this runner and has not been verified here.

## Operator acceptance still required

No customer Docker daemon, Kubernetes cluster, real Helm release or connected customer-side agent was available. Run Compose/Kubernetes/Helm adapter checks against representative customer targets, including image drift, partial apply, unreachable agent and lease expiry, before production rollout. Do not edit database state manually to bypass the reconciliation gate.
