# Isolated Terraform execution: v0.30.0 and v0.31.0

This runbook covers the staged rollout of the Kubernetes execution backend. Apply v0.30 first, validate it in a non-production cluster, then apply v0.31 before enabling customer provisioning. **Do not use v0.30 alone for production cloud applies.** The v0.30 namespace policy is default-deny; v0.31 is the release that adds the reviewed Cilium FQDN egress policy and makes production execution eligible for configuration validation.

## Security boundary

The provisioning worker remains a control-plane process. For every Terraform command it creates a short-lived Kubernetes Job with a distinct pod. The job uses a non-default gVisor/Kata RuntimeClass, a tokenless execution ServiceAccount, a read-only root filesystem, no privilege escalation, no Linux capabilities, seccomp `RuntimeDefault`, resource/ephemeral-storage limits, a bounded wall clock/output wrapper, and a tmpfs `/tmp`.

The job mounts only the active workspace PVC `subPath`; it never mounts the shared workspace root. The worker's lock files live in a sibling `.byoc-locks` directory that the job cannot see. Cloud authentication is copied into an immutable per-invocation Kubernetes Secret. The worker creates the Job first and then creates the Secret with an owner reference to that Job; worker-side `finally` cleanup deletes both. If the worker disappears, Job `activeDeadlineSeconds`, the Kubernetes TTL-after-finished controller and owner-reference garbage collection are the fallback cleanup chain. The Secret annotation `byoc.io/credential-expected-expiry` is informational; Kubernetes does not expire Secrets from that annotation.

This is not an arbitrary-code multi-tenant VM service. The current catalogue remains template/provider constrained. Do not accept arbitrary customer HCL, provider plugins, remote modules, provisioners, shell scripts, or arbitrary repository execution under this runtime.

## Required cluster capabilities

Before rollout, provision and test all of the following:

1. A supported Kubernetes distribution with the TTL-after-finished controller enabled. Job `ttlSecondsAfterFinished` is the fallback garbage-collection path for the dependent credential Secret; Kubernetes documents cascading removal of dependent objects when a finished Job is TTL-deleted: <https://kubernetes.io/docs/concepts/workloads/controllers/ttlafterfinished/>.
2. gVisor (`runsc`) or Kata Containers installed on dedicated nodes. Apply `provisioning-execution-runtimeclass-gvisor.example.yaml` only after the handler is installed and node label `byoc.io/runtime-gvisor=true` accurately identifies those nodes. The API preflight checks the RuntimeClass handler string; it cannot prove the handler binary is installed or that every scheduled node is configured correctly.
3. An isolated RWX filesystem PVC, not a shared application volume. Use a dedicated storage access point/root with POSIX owner UID/GID `65532`, mode `0700`, encryption at rest, no unrelated workload mounts and working cross-pod advisory `flock` semantics. The EFS CSI Access Point pattern is one possible implementation on AWS, not a requirement. Validate concurrent lock behavior on the actual storage backend before enabling.
4. Namespace Pod Security Admission `enforce`, `audit`, and `warn` all set to `restricted`. Kubernetes Restricted requires non-root execution, no privilege escalation, dropped capabilities and a seccomp profile; see <https://kubernetes.io/docs/concepts/security/pod-security-standards/>.
5. Kubernetes API encryption at rest for Secrets using a KMS-backed provider, and an API-server audit policy that records Secret metadata without request/response bodies. The supplied audit policy YAML is an excerpt: merge its Metadata rule before any broad Secret Request/RequestResponse audit rule in the cluster's existing audit policy. Do not replace the cluster policy with the excerpt.
6. A namespace-scoped worker Role/RoleBinding and the narrow cluster-level RuntimeClass/namespace/Cilium reader. The worker may create and delete Secrets, but must not get, list or watch Secrets. The execution ServiceAccount and workspace janitor ServiceAccount must have `automountServiceAccountToken: false`.
7. v0.31 requires Cilium FQDN policy support with the DNS proxy/L7 policy enabled. The DNS proxy must inspect DNS traffic to the trusted cluster DNS service only; Cilium explains that DNS responses populate `toFQDNs` IPs and recommends intercepting queries to the cluster DNS service rather than arbitrary resolvers: <https://docs.cilium.io/en/stable/security/policy/layer7/> and <https://docs.cilium.io/en/stable/security/policy/layer3/>.
8. A reviewed, digest-pinned BYOC provisioning image. Use the exact same immutable image digest for `PROVISIONING_EXECUTION_IMAGE` and the worker deployment patch. Do not use `latest` or a mutable tag.

The booleans `PROVISIONING_EXECUTION_SECRET_ENCRYPTION_CONFIRMED`, `PROVISIONING_EXECUTION_WORKSPACE_ENCRYPTION_CONFIRMED`, and `PROVISIONING_EXECUTION_SECRET_AUDIT_REDACTION_CONFIRMED` are operator attestations. The application cannot independently verify etcd encryption, storage encryption or the audit policy. Leave them `false` until the corresponding cluster evidence has been checked.

## Apply manifests

Start with v0.30 foundations:

```bash
kubectl apply -f infra/kubernetes/provisioning-execution-v030.yaml
kubectl apply -f infra/kubernetes/provisioning-execution-quota-v030.yaml
```

Edit `provisioning-execution-pvc.example.yaml` and replace the storage class with the dedicated encrypted RWX storage class/access point before applying it. Do not apply the example unchanged:

```bash
kubectl apply -f infra/kubernetes/provisioning-execution-pvc.example.yaml
kubectl apply -f infra/kubernetes/provisioning-execution-runtimeclass-gvisor.example.yaml
```

Apply the Cilium policy only after installing/enabling the Cilium DNS proxy and verifying DNS from the execution namespace:

```bash
kubectl apply -f infra/kubernetes/provisioning-execution-egress-v031.yaml
kubectl apply -f infra/kubernetes/provisioning-execution-secrets-v031.yaml
```

The last manifest installs only a tokenless, network-denied workspace janitor CronJob. It does not grant the janitor Secret list/read permissions. Credential Secrets are Job dependents; do not add a Secret-cleanup controller with `list` or `get` permission across the namespace.

Merge `apiserver-audit-policy-execution.example.yaml` into the cluster's existing API-server audit policy configuration, restart/roll the API-server configuration by the distribution's supported method, and verify that Secret request/response bodies are not logged. This is a control-plane operator task, not a namespaced `kubectl apply` resource.

Adapt `provisioning-worker-execution-patch.example.yaml` to the actual worker Deployment name, container name, namespace and image digest, then apply it using the deployment platform's normal reviewed release process. The file is a strategic-merge example, not a drop-in replacement for your full Deployment. Retain the worker's database, internal service, health, and observability settings while merging the listed environment and volume entries.

For AWS EKS, attach the worker ServiceAccount to the dedicated platform provisioning role using IRSA or EKS Pod Identity; the attached role must match `PROVISIONING_PLATFORM_PRINCIPAL_ARN`. This platform role is used only to assume the registered customer role. Do not give the Terraform execution Job's ServiceAccount the platform role. For Azure and GCP, mount the projected federation tokens and the GCP external-account configuration as shown in the example. The execution Job receives only the validated target's credential material and not the worker's Kubernetes or control-plane credentials.

## Required configuration

Set these values on the **provisioning worker only**:

```dotenv
APP_ENV=staging
PROVISIONING_EXECUTION_BACKEND=kubernetes
PROVISIONING_EXECUTION_NAMESPACE=byoc-execution
PROVISIONING_EXECUTION_RUNTIME_CLASS=gvisor
PROVISIONING_EXECUTION_IMAGE=registry.example/byoc/provisioning@sha256:<64-lowercase-hex-digest>
PROVISIONING_EXECUTION_WORKSPACE_PVC=byoc-execution-workspaces
PROVISIONING_WORK_ROOT=/var/lib/byoc-execution
PROVISIONING_EXECUTION_WORKSPACE_MOUNT_PATH=/var/lib/byoc-execution
PROVISIONING_EXECUTION_SERVICE_ACCOUNT=byoc-execution-job
PROVISIONING_EXECUTION_EGRESS_POLICY=cilium_fqdn
PROVISIONING_EXECUTION_SECRET_ENCRYPTION_CONFIRMED=false
PROVISIONING_EXECUTION_WORKSPACE_ENCRYPTION_CONFIRMED=false
PROVISIONING_EXECUTION_SECRET_AUDIT_REDACTION_CONFIRMED=false
PROVISIONING_EXECUTION_CREDENTIAL_ROOTS=/run/secrets/azure,/run/gcp
```

The sample deliberately shows the attestations as `false`. Only switch them to `true` after independently confirming the underlying cluster controls. Set `APP_ENV=production` only after the complete staged acceptance matrix below passes. Production worker startup fails closed when Kubernetes isolation, Cilium FQDN egress and operator security attestations are missing.

Keep Terraform CPU/memory requests below limits, and size namespace quotas for the actual customer concurrency contract. The application validates positive CPU/memory quantities and rejects requests that exceed limits. Do not solve quota pressure by removing limits.

## Preflight and RBAC checks

Run as a cluster administrator, then verify the effective permissions under the worker's ServiceAccount:

```bash
kubectl get namespace byoc-execution --show-labels
kubectl get runtimeclass gvisor -o yaml
kubectl -n byoc-execution get pvc byoc-execution-workspaces -o yaml
kubectl -n byoc-execution get networkpolicy byoc-terraform-deny-all -o yaml
kubectl -n byoc-execution get ciliumnetworkpolicy byoc-terraform-egress -o yaml

WORKER=system:serviceaccount:byoc-execution:byoc-provisioning-worker
kubectl auth can-i create secrets -n byoc-execution --as="$WORKER"
kubectl auth can-i delete secrets -n byoc-execution --as="$WORKER"
kubectl auth can-i get secrets -n byoc-execution --as="$WORKER"   # must be no
kubectl auth can-i list secrets -n byoc-execution --as="$WORKER"  # must be no
kubectl auth can-i watch secrets -n byoc-execution --as="$WORKER" # must be no
kubectl auth can-i create jobs.batch -n byoc-execution --as="$WORKER"
kubectl auth can-i get jobs.batch -n byoc-execution --as="$WORKER"
kubectl auth can-i list pods -n byoc-execution --as="$WORKER"
```

The `byoc-execution-job` ServiceAccount must remain tokenless. Verify that no execution Pod has a Kubernetes API token mount. Confirm the namespace has exactly the BYOC deny-all Kubernetes NetworkPolicy and exactly the reviewed Cilium policy. The provisioning worker preflight rejects additive namespaced network policies and potentially matching Cilium cluster-wide policies.

## Staged acceptance matrix

Run the following only in a dedicated staging cluster and in customer-owned cloud sandbox accounts:

- Create a harmless Terraform Job that runs `terraform version`; verify RuntimeClass, UID/GID `65532`, no token mount, read-only root filesystem, no added capabilities, resource limits, per-job subPath and bounded output.
- Run two jobs concurrently for distinct tenant workspace directories. Confirm one Job cannot read or modify the other's files. Confirm two workers cannot acquire the same workspace lock simultaneously.
- Force-delete the worker Pod during a test Job. Verify `activeDeadlineSeconds` ends the Job, the TTL-after-finished controller removes it, the owner-reference dependent Secret is garbage-collected, and the workspace janitor removes only the expired locked/unlocked workspace after retention. Confirm the janitor cannot read/list/delete Kubernetes Secrets.
- Verify an unapproved domain and direct metadata/private-network destinations are blocked from the execution Pod. Verify DNS queries go only to kube-dns. Capture Cilium policy verdicts; do not infer enforcement from the YAML object alone.
- Perform plan/apply/verify on AWS, Azure and GCP staging resources with the exact reviewed provider versions and target roles. Verify the expected customer account/subscription/project and state backend, rollback/reconciliation and lease fencing.
- Confirm provider registry, provider releases, target cloud API and state backend endpoints resolve through the approved domains. Any additional endpoint requires a reviewed policy change and tests; never add `world`, cluster entities or `0.0.0.0/0` as a workaround.
- Scan worker and execution images, record their immutable digests and SBOMs, verify the release artifacts, and test key rotation and credential revocation.

The fixed FQDN list deliberately does not support arbitrary remote module sources, arbitrary provider downloads or arbitrary provisioners. Expand it only after threat review, then update both the manifest and exact-policy tests.

## Rollback

Disable customer provisioning at the entitlement/worker operational gate first. Stop accepting new provisioning jobs and let or safely terminate existing Terraform Jobs. Do not kill an apply and automatically retry it; check the cloud target and state backend and move uncertain work into reconciliation. Revert the worker Deployment to the prior image/configuration only after all isolated Jobs have stopped. Keep the namespace, PVC, audit configuration and KMS encryption in place until job/secret cleanup and evidence retention are complete. Do not delete a PVC or Terraform state backend as a rollback action.

## What this implementation does not certify

Source tests and static manifests do not prove gVisor/Kata is correctly installed, that all scheduled nodes enforce it, that Cilium's datapath is active on all nodes, that an RWX volume honors cross-pod locks, or that the KMS/audit settings are actually active. Those require a real staging cluster, failure injection and operator evidence. This release does not yet provide a general-purpose hostile-code VM boundary, an independent penetration test, compliance certification or live production-cloud acceptance.
