# v0.28.0 production readiness

## Release assessment

v0.28.0 closes an important concurrency and stale-worker gap in provisioning. PostgreSQL now enforces one queued/running operation per stack. Worker heartbeats are renewed through generation- and token-fenced updates. An expired lease is not resurrected, and an apply that may have started is not automatically retried.

## Required before staging deployment

- Take a verified PostgreSQL backup, pause provisioning mutations, and drain all old worker/API replicas.
- Ensure no job remains `running`; migration 0009 intentionally blocks while an old running worker may still be executing.
- Run the duplicate queued-job diagnostic and resolve conflicts by operator review.
- Apply migration 0009 with a migration-only database principal.
- Pass the real PostgreSQL 16 migration and execution integration job in GitHub Actions.
- Run `make test-release-v028`, Ruff, Python compilation, Compose validation/build and runtime smoke in the actual release environment.
- Confirm production uses PostgreSQL, not SQLite, and the worker lease exceeds the configured Terraform timeouts with a safety margin.

## Required before customer production

- Run a staging fault-injection drill: interrupt a plan worker before apply and verify bounded requeue; interrupt after apply has been marked started and verify `reconciliation_required`, with no automatic reapply.
- Demonstrate remote-state lock behavior and state recovery for each provider/runtime actually advertised.
- Add production alerts for lease age/expiry, stuck queues, duplicate-operation conflicts and reconciliation-required jobs.
- Complete independent review of worker fencing, job cancellation, provider API revocation, network egress/SSRF, tenant isolation and privileged database roles.
- Confirm the v0.26 container restrictions and host controls are deployed in the real staging cluster. They are not VM/microVM isolation.
- Verify PostgreSQL backups/restores, Terraform state backups/restores, incident response and rollback.

## Explicit limitations

This release does not claim complete infrastructure-hostile-code isolation, complete exactly-once side effects, or disaster-recovery certification. Lease fencing prevents stale workers from renewing or committing stale job state; provider-side operations already in flight may still need reconciliation. Terraform remote-state locking remains essential. Do not run competing production writes when an apply result is uncertain.

**Release decision:** suitable for controlled staging validation after the above migration and hosted CI gates pass. Not yet approval for unrestricted public production provisioning.
