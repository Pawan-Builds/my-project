# Changelog — v0.31.0

- Added strict Cilium FQDN egress policy validation: only the reviewed cloud/provider host allow-list, cluster DNS proxy and TCP/443 are accepted.
- Added namespaced and cluster-wide policy conflict checks so overlapping Cilium rules fail closed.
- Extended execution namespace RBAC only for reading the Cilium policies required by runtime preflight.
- Added a tokenless, network-denied workspace janitor that removes only sufficiently old workspaces while respecting active workspace locks; it has no Secret API permissions.
- Added static manifest validation for namespace Pod Security, worker RBAC, tokenless identities, RuntimeClass, RWX workspace PVC, Cilium egress, janitor isolation and Secret audit policy.
- Production provisioning now requires Kubernetes execution, the exact reviewed Cilium policy, KMS-backed Secret encryption, encrypted workspace storage and Secret audit-body redaction attestations.
- No database migration is required.
