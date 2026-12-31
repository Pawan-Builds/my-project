# BYOC build status — v0.30.0

## Source baseline

- Base: v0.29.0 source archive supplied by the project owner.
- Incremental release: per-command Kubernetes execution and credential handoff.
- No database migration.

## Validation performed in the patch-authoring environment

- Kubernetes execution and credential handoff tests: 19 passed.
- Python compileall for provisioning application/tests: passed.
- Full provisioning regression suite: not completed in the patch-authoring environment; the combined run reached the time limit before reporting a final summary. Individual focused suites passed.
- Ruff and Docker CLI were unavailable in the authoring environment; no Compose build/runtime assertion is made here.
- No live Kubernetes cluster, gVisor/Kata node, encrypted RWX PVC, KMS audit setup, or cloud apply was available.

The v0.30 worker is deliberately staging-only. Production worker startup fails closed until v0.31 adds the reviewed Cilium FQDN egress and policy-preflight controls. This is not a production certification.
