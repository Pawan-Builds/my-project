# Production readiness — v0.30.0

**Status: staging-only; not eligible for customer production provisioning.**

Implemented: one disposable Kubernetes Job per Terraform command, tokenless execution identity, non-default RuntimeClass requirement, private workspace subPath, worker-owned lock, read-only credential Secret, reduced RBAC, bounded resources and output, and strict supported-credential validation.

Hard blockers before enabling customer provisioning:
- v0.31 reviewed Cilium FQDN egress and cluster-wide policy conflict checks.
- Real cluster proof that gVisor/Kata is installed and used on every eligible node.
- RWX filesystem proof for ownership, mode, encryption and cross-pod `flock`.
- KMS-backed Kubernetes Secret encryption, encrypted workspace storage and Secret audit redaction.
- Live cloud staging apply/reconcile/rollback for AWS, Azure and GCP.
- Independent security assessment, image/SBOM/signature verification, operational alerting and recovery drills.

No claim of production readiness or compliance certification is made.
