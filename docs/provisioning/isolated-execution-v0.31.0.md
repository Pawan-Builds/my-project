# v0.31.0 — Controlled cloud egress and workspace cleanup

This release builds on the v0.30.0 Kubernetes Job execution backend. It does not change application database schema.

## Network boundary

The Kubernetes NetworkPolicy remains default-deny for ingress and egress. A reviewed CiliumNetworkPolicy adds only DNS to the trusted `kube-dns` pods in `kube-system` (TCP/UDP 53) and TLS to an explicit FQDN allow-list (TCP 443). The runtime preflight requires exactly one namespaced Cilium policy with the expected identity and selector, validates the rule structure and hostnames, and rejects cluster-wide Cilium policies that may also select the execution pods. Do not treat an applied YAML object as evidence of datapath enforcement: verify with live Cilium policy verdicts and positive/negative network tests.

The host list is a starting allow-list for the supported Terraform providers and pinned templates. It does not support arbitrary module registries, custom provider downloads, arbitrary provisioners or shell scripts. Expand only after threat review and regression tests.

## Workspace janitor

A separate CronJob removes abandoned `byoc-job-*` directories only after the configured retention period (minimum two hours). It verifies root/workspace ownership, permissions, non-symlink directories and containment, takes the worker's sibling advisory lock non-blockingly, and rechecks the age under lock. Its ServiceAccount is tokenless and its NetworkPolicy denies all traffic. It has no access to Kubernetes Secrets or the Kubernetes API. Credential Secrets remain Job dependents and are cleaned by explicit worker deletion or the Job owner-reference/TTL lifecycle.

The janitor and worker must use the same encrypted RWX workspace PVC and lock directory semantics. The shared file system must support cross-pod advisory `flock`; validate this on the actual storage driver. Never deploy the janitor against a general application/shared-data volume.

## Production configuration gate

For `APP_ENV=production` and the provisioning worker component, configuration validation requires:
- `PROVISIONING_EXECUTION_BACKEND=kubernetes`;
- `PROVISIONING_EXECUTION_EGRESS_POLICY=cilium_fqdn`;
- explicit operator attestations for KMS-backed Kubernetes Secret encryption, encrypted workspace storage and Secret audit-body redaction.

These boolean values are attestations only. The application cannot verify a cluster's etcd encryption provider, cloud storage encryption settings or API-server audit policy. Keep them false until operators verify and record evidence. The preflight also reads the effective namespaced and cluster-wide Cilium policy objects; insufficient RBAC or extra policies fail closed.

## Rollout checklist

1. Apply v0.30 staging foundation and prove RuntimeClass, tokenless Job pods, workspace mount isolation and lock behavior.
2. Install/enable Cilium FQDN DNS proxy and confirm DNS interception targets only the trusted kube-dns service.
3. Apply the v0.31 Cilium policy and updated narrow Cilium read permissions. Verify no overlapping cluster-wide Cilium policy can select execution pods.
4. Install the tokenless/network-denied janitor CronJob. Verify it cannot access the Kubernetes API or Secrets and cannot delete active workspaces.
5. Merge the audit metadata rule into the full cluster API-server audit policy; prove Secret bodies are not logged. Verify API-server KMS encryption and workspace storage encryption separately.
6. Run positive/negative network tests, AWS/Azure/GCP staging apply/recovery, credential revocation, pod/worker interruption, and lease-fencing tests. Capture operator evidence.
7. Keep production disabled until the complete release gate and independent security review pass.

## Rollback

Disable new customer provisioning and stop new jobs first. Determine whether each active apply reached the provider before terminating or retrying it. Move uncertain operations to reconciliation. Roll back the worker image only after jobs stop; retain policy, PVC, audit and KMS configuration while evidence and workspaces are reviewed. Do not delete Terraform state or loosen network policy as a rollback shortcut.

## Limitations

Manifest/unit tests cannot prove live Cilium datapath enforcement, gVisor/Kata isolation, RWX semantics, KMS/etcd encryption, audit redaction, cloud IAM scoping or provider recovery. Those are production acceptance requirements, not inferred from these files.
