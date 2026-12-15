# Customer-side deployment agent (development release)

The deployment agent runs in the customer's own environment. It initiates outbound HTTPS requests to the BYOC control plane; the control plane does not need inbound access to the customer's private host or cluster.

## Supported v0.6 targets

- Docker Compose host: one BYOC-managed application service per deployment. Docker Engine and Docker Compose V2 must be installed on the target host. The agent user must be able to access the Docker daemon. **Access to a conventional Docker daemon/socket is effectively host-root access.** Prefer rootless Docker or a dedicated runner VM and do not install the agent on a shared sensitive host.
- Existing Kubernetes cluster: an existing namespace is required. The kubeconfig/context used by the agent must be restricted to that namespace and must not be a cluster-admin credential. The adapter manages a Deployment and Service with server-side apply and waits for rollout. The namespace must already exist; the agent does not need cluster-scoped namespace creation permissions.
- Existing Kubernetes cluster with Helm: an existing namespace and a Helm OCI chart are required. The exact chart version and SHA-256 of the downloaded chart archive must be supplied. Helm hooks are disabled for deployment. The chart must conform to the documented BYOC image values contract (`image.repository` and `image.digest`).

Namespaces are deliberately not created by the Kubernetes adapter. A customer administrator should provision the namespace and grant the least privileges required by the selected runtime. This prevents an agent credential from needing cluster-wide namespace-creation permissions.

## Install the agent in development

The v0.6 source distribution is currently the development form of the agent; a signed, versioned installer/container release is a later release-engineering task. On the target host, obtain the `services/deployment-service` agent package from your controlled source distribution and install its Python requirements. Install only the runtime tools needed by that target (Docker CLI + Compose V2, or kubectl, or kubectl + Helm).

From the `services/deployment-service` directory, create a Python environment and install `requirements.txt`. The agent needs Python 3.12+ and network access to the BYOC HTTPS endpoint.

Use the one-time token displayed when the target is created. Prefer a hidden prompt rather than putting the token directly in shell history:

```bash
read -rsp "Enrollment token: " BYOC_ENROLLMENT_TOKEN; echo
python -m app.agent enroll \
  --url https://YOUR-BYOC-CONTROL-PLANE \
  --target-id YOUR_TARGET_ID \
  --enrollment-token-env BYOC_ENROLLMENT_TOKEN
unset BYOC_ENROLLMENT_TOKEN
```

The agent detects installed tools at enrollment and advertises only those capabilities. It refuses remote plain-HTTP control-plane URLs. The agent token is saved under `~/.config/byoc/agent-token` with file mode `0600`. Then keep the agent running under a dedicated service account or systemd unit:

```bash
python -m app.agent run \
  --url https://YOUR-BYOC-CONTROL-PLANE \
  --target-id YOUR_TARGET_ID \
  --poll-seconds 3
```

For a private CA, pass `--ca-bundle /path/to/ca.pem`. Production rejects non-HTTPS control-plane URLs. Do not put tokens or kubeconfigs into Git, build contexts, pipeline environment variables or dashboard-visible runtime configuration.

## Execution and approval model

1. A user selects a successful pipeline run. The deployment service verifies that the run belongs to the same organization and contains an immutable `sha256` image digest.
2. The agent claims a plan job with a short lease and creates a read-only plan/diff using the configured target runtime.
3. The control plane stores a hash bound to the deployment, target, immutable image, normalized runtime config and plan output.
4. An authorized organization member reviews and approves that exact hash.
5. The agent claims the apply job and executes it. A changed plan requires a fresh approval.
6. If an apply lease expires, the control plane marks the deployment `needs_reconciliation`; it does not blindly replay an uncertain operation.

## Current v0.6 scope and limitations

- Docker Compose currently deploys a BYOC-managed single application service from an immutable image; arbitrary customer Compose YAML, build contexts, bind mounts, privileged containers and host namespaces are not accepted.
- Kubernetes currently manages a Deployment and Service in a pre-existing namespace. Ingress, custom CRDs, autoscaling, service mesh, network policies and multi-service application graphs are later capabilities.
- Helm currently supports OCI charts with exact version and archive SHA-256. Chart-specific values schemas differ; the customer must provide a compatible chart and values contract.
- Database and application secrets are not sent in the runtime configuration. The target administrator must configure required secrets locally in the runtime or secret manager. A versioned secret-reference workflow is a later milestone.
- The agent uses bearer-token authentication over HTTPS. Production launch still requires a reviewed mTLS/agent identity strategy, signed agent release artifacts, rate controls, security testing, monitoring, and customer-specific RBAC validation.

This is a production-oriented development foundation, not a certification that the runtime adapters have been validated against every customer's Docker/Kubernetes/Helm installation. Run sandbox integration tests for each supported runtime before production workloads.
