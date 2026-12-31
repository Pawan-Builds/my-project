# Current patch instructions

Apply `PATCH-INSTRUCTIONS-v0.27.0.md` for the current incremental release. v0.27.0 hardens AWS target-role identity binding and the customer-owned S3 Terraform state backend, adds a read-only AWS staging preflight, and extends the dedicated bootstrap policy with narrowly scoped read permissions. It is based on v0.26.0; no database migration or new runtime environment variable is required. Complete the live disposable AWS acceptance runbook before enabling a pilot.

# Current patch instructions — v0.28.0

Apply `PATCH-INSTRUCTIONS-v0.28.0.md` to the v0.27.0 baseline. v0.28.0 introduces PostgreSQL migration 0009, one active provisioning/governance job per stack, and token/generation-fenced worker heartbeats. Before production rollout, run the duplicate-active-job diagnostic, take and verify a PostgreSQL backup, apply migration 0009 with a migration-only principal, deploy the API and workers together, and require the PostgreSQL 16 GitHub Actions integration test to pass. Do not drop the index during app rollback and do not automatically retry an apply whose outcome is uncertain.

## Current release patches — v0.30.0 and v0.31.0

Apply `PATCH-INSTRUCTIONS-v0.30.0.md` to v0.29.0 first, deploy to a staging cluster, and keep customer provisioning disabled. Then apply `PATCH-INSTRUCTIONS-v0.31.0.md` on top of v0.30.0 and complete the Cilium/network/credential acceptance matrix before enabling production provisioning.

## Current release patches — v0.30.0 and v0.31.0

Apply `PATCH-INSTRUCTIONS-v0.30.0.md` to v0.29.0 first and validate the staging-only execution backend. Then apply `PATCH-INSTRUCTIONS-v0.31.0.md` on top, complete Cilium FQDN/cluster policy and credential acceptance in staging, and gather KMS/storage/audit evidence before considering production enablement.
