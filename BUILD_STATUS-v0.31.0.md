# BYOC build status — v0.31.0

## Source baseline

- Base release: v0.30.0.
- Incremental release: controlled FQDN egress, cluster-policy conflict checks and least-privilege workspace cleanup.
- No database migration.

## Automated validation performed in the patch-authoring environment

- Kubernetes execution, credential handoff and security tests: 32 passed.
- Static Kubernetes execution manifest validator: passed.
- YAML syntax for the workflow, Compose and Kubernetes manifests: passed.
- Python compilation for the provisioning application/tests: passed.
- Full provisioning-service regression suite: attempted, but the combined run hit the authoring command limit without a final pytest summary. It must be run in the project environment and CI before merge.
- Ruff and Docker CLI were unavailable in the authoring environment. No Docker image build/runtime test is claimed.
- No real Kubernetes cluster, Cilium datapath, gVisor/Kata node, encrypted RWX storage, Kubernetes KMS/audit setup or live customer-cloud apply was available.

This release contains production configuration gates, not proof that the operator-managed cluster controls are correctly installed. Production stays blocked until those controls are independently verified and the complete v0.31 release gate passes.
