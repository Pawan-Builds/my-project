# Production readiness — v0.31.0

**Status: production-gated implementation; operator acceptance and external security validation remain mandatory.**

Implemented in code/manifests:
- Dedicated Kubernetes Job per Terraform command; tokenless execution identity and configured gVisor/Kata RuntimeClass.
- Private per-job PVC subPath, bounded resources/time/output, read-only rootfs, dropped capabilities and seccomp RuntimeDefault.
- Validated temporary AWS STS, Azure OIDC and GCP WIF credential handoff through a per-job Secret with Job owner reference.
- Strict Cilium FQDN allow-list and DNS proxy policy validation; rejects extra egress destinations and potentially overlapping cluster-wide Cilium policies.
- Tokenless network-denied workspace janitor with lock-aware deletion and no Kubernetes Secret permissions.
- Production startup gates for Kubernetes backend, Cilium FQDN egress and operator attestations for KMS encryption, workspace encryption and audit redaction.

Not yet proven by source tests or this authoring environment:
- gVisor/Kata is installed and enforced on every eligible production node.
- Cilium DNS proxy, policy enforcement and deny paths work in the live datapath on all nodes.
- RWX storage permissions, encryption and cross-pod advisory locks meet the required semantics.
- Kubernetes etcd/Secret encryption, KMS key rotation and Secret audit policy are active in the target cluster.
- AWS/Azure/GCP staging apply, revocation, state locking, rollback/reconciliation and failure recovery have passed end-to-end.
- Image provenance, SBOM/signature verification, independent penetration test, monitoring, alerting and incident-response drills are complete.

Do not set operator attestation environment variables to true from configuration alone. Gather and retain independent cluster evidence first. This patch is not a compliance certification or guarantee of production safety.
