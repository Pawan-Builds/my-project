# v0.30.0 — Per-command isolated Terraform execution

## Scope

v0.30.0 introduces an opt-in Kubernetes Job backend for Terraform commands. The provisioning worker remains the control-plane orchestrator; each `init`, `plan`, `apply`, `show`, or refresh command is executed in a disposable pod using a non-default gVisor/Kata RuntimeClass. The Job gets a tokenless ServiceAccount, a private subdirectory of a dedicated RWX workspace PVC, a read-only credential Secret, read-only root filesystem, no privilege escalation, dropped capabilities, seccomp `RuntimeDefault`, and bounded CPU, memory, ephemeral storage, wall time, and output.

Credential handoff supports temporary AWS STS credentials, Azure workload identity OIDC tokens, and Google external-account Workload Identity Federation. It rejects static AWS credentials, Azure CLI/managed-identity fallback, Google service-account key JSON, executable/URL credential sources and unapproved environment variables. Credential files are validated against configured read-only roots. A Kubernetes Secret is created only after its Job exists and has a UID; the Secret has an owner reference to that Job and is explicitly deleted by the worker when possible. The worker has create/delete Secret permissions only; it does not get/list/watch Secret values.

The worker's Kubernetes service-account token is re-read for every API request to support projected-token rotation. The execution pod never receives a Kubernetes API token. The workspace lock is held in a sibling lock directory outside the job's PVC `subPath`, so Terraform cannot unlink the worker's lock file.

## Staging-only security boundary

**Do not enable customer provisioning or set the provisioning worker to `APP_ENV=production` with v0.30 alone.** Production startup deliberately fails closed with an explicit v0.31 requirement. The supplied namespace NetworkPolicy denies all ingress and egress. v0.30 is suitable for offline smoke tests (for example, checking the pinned toolchain and command lifecycle), not real cloud provisioning. v0.31 adds reviewed FQDN egress and the additional network-policy checks needed before production configuration can be accepted.

This design is not a general-purpose hostile-code VM boundary. Do not accept arbitrary customer HCL, arbitrary provider plugins, remote modules, provisioners, shell scripts or arbitrary repository execution under this runtime.

## Operator prerequisites

1. A Kubernetes cluster with TTL-after-finished enabled.
2. A gVisor (`runsc`) or Kata runtime installed on dedicated nodes. The RuntimeClass handler string is checked by the application, but node installation and scheduling correctness must be verified by the operator.
3. A dedicated encrypted RWX filesystem PVC, isolated from application/customer volumes, owned by UID/GID 65532 with mode `0700`, and with verified cross-pod `flock` behavior.
4. The execution namespace's Pod Security Admission enforce/audit/warn labels set to `restricted`.
5. Kubernetes API Secret encryption at rest with KMS, Secret audit-body redaction, and encrypted workspace storage. The v0.30 config does not allow production, so these are still staging setup requirements for the next release.
6. A reviewed execution image pinned by full `sha256` digest. Use the exact digest in the worker config and Terraform Job template.
7. A staging-only provisioning worker service account with the narrow RBAC from `provisioning-execution-v030.yaml`. It can create/delete per-job Secrets but cannot read/list/watch them.

The PVC and RuntimeClass files are examples. Replace storage-specific placeholders, install the runtime, and verify actual semantics before applying. The worker Deployment patch is a strategic-merge example, not a drop-in replacement: preserve the real Deployment's database, service URLs, probes, observability and rollout settings.

## Rollout

1. Apply `provisioning-execution-v030.yaml` and `provisioning-execution-quota-v030.yaml` to a dedicated staging cluster.
2. Configure a dedicated encrypted RWX PVC from `provisioning-execution-pvc.example.yaml` and apply it only after replacing the storage class and validating UID/GID, permissions and `flock`.
3. Install gVisor/Kata on dedicated nodes, then apply `provisioning-execution-runtimeclass-gvisor.example.yaml` after checking its node selector and handler.
4. Pin a worker/execution image digest and merge the worker example into the staging Deployment. Set `APP_ENV=staging`, backend `kubernetes`, egress `deny_all`, workspace paths consistently, and cloud identity files only for the provider under test.
5. Verify the worker's effective RBAC: create/delete Secret yes; get/list/watch Secret no. Verify the execution ServiceAccount has token automount disabled.
6. Run offline Terraform command tests, concurrent-workspace isolation and lock tests. Force-delete a worker and verify Job deadline/TTL/owner-reference cleanup. Inspect Pod specs and runtime class on the actual cluster.
7. Do not enable customer cloud applies until v0.31 and its acceptance matrix are complete.

## Rollback

Disable new provisioning jobs first. Let safe jobs finish or terminate them only after determining whether an apply began. Never automatically retry an uncertain apply. Remove the worker's isolated-execution configuration and roll back its image only after disposable Jobs have stopped. Retain the PVC until workspaces, audit evidence and state reconciliation have been reviewed; never delete customer Terraform state as part of rollback.

## Validation boundary

Automated unit tests and static manifest review do not prove gVisor/Kata node installation, Kubernetes admission enforcement, RWX cross-pod locking, KMS encryption, audit configuration, or cloud API behavior. Those require a real staging cluster and operator evidence. v0.30.0 is a staging implementation milestone, not production certification.
