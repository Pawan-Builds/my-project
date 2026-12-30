# BYOC v0.26.0 — background worker sandbox baseline

## Purpose

The background workers process customer-controlled source archives, provider SDK calls, Terraform plans and remote build requests. They must not inherit a writable container root filesystem, Linux capabilities or unbounded process/resource allocation by default.

v0.26.0 applies a defensive Compose baseline to:

- `infrastructure-worker`
- `pipeline-worker`
- `provisioning-worker`
- `deployment-preview-sweeper`

## Controls applied

Each worker is configured with:

- explicit non-root UID/GID `65532:65532`;
- read-only container root filesystem;
- all Linux capabilities dropped;
- `no-new-privileges:true`;
- no privileged mode and no host networking;
- per-worker PID, memory, CPU and `/tmp` size ceilings (validated against the resolved configuration and running container);
- no host PID, IPC or UTS namespace sharing and no device passthrough;
- a writable ephemeral `/tmp` tmpfs with an explicit size and mode `1777`, plus `nosuid` and `nodev`;
- no `noexec` on `/tmp`: Terraform provider plugins and verified scanner binaries must execute from the temporary worker directory;
- read-only mounts for runtime credential/certificate directories;
- no Docker socket mount;
- an init process and a bounded stop grace period.

Worker scratch files, source snapshots, Terraform workspaces, provider plugins and scanner caches are ephemeral. Persistent customer data remains in the existing service databases or the customer's state backend; this patch does not remap or delete any database volume.

## Runtime enforcement

`make validate-worker-sandbox-v026` validates the resolved Compose configuration without requiring the stack to be running.

`scripts/ci/smoke-compose-stack.sh` additionally invokes the checker with `--runtime`. That mode inspects the actual running containers and fails if Docker applied different settings from the Compose file. The full-platform GitHub Actions smoke therefore checks the effective container settings, not just the YAML declarations.

## Resource tuning

Defaults are intentionally finite and can be adjusted in the operator's `.env` after measuring real workloads:

| Worker | Memory | CPU | PID ceiling | `/tmp` |
|---|---:|---:|---:|---:|
| Infrastructure | 1 GiB | 1 CPU | 128 | 512 MiB |
| Pipeline | 4 GiB | 2 CPUs | 256 | 2 GiB |
| Provisioning | 2 GiB | 2 CPUs | 128 | 1 GiB |
| Preview sweeper | 512 MiB | 0.5 CPU | 64 | 256 MiB |

The pipeline worker's ephemeral storage is sized for the configured source archive/expanded-source limits. Do not raise archive limits without reassessing memory, tmpfs, CPU and queue-concurrency budgets together.

## Apply and verify

From the repository root:

```bash
docker compose config --quiet
make validate-worker-sandbox-v026

docker compose up -d --build \
  infrastructure-worker pipeline-worker provisioning-worker deployment-preview-sweeper

python scripts/provisioning_worker_sandbox_check.py --runtime
bash scripts/ci/smoke-compose-stack.sh
```

The runtime checker requires all four workers to be running. It does not create customer records, invoke cloud APIs, run Terraform or change customer resources.

## Security boundary and limitations

This is defense-in-depth for the current Compose worker deployment. It is **not** a hostile-code sandbox and does not replace externally isolated per-job execution. In particular:

- the workers still need internal service/database connectivity and outbound provider/registry/identity endpoints;
- this patch does not implement cloud egress allowlists, a service mesh, microVMs, per-job VMs or Kubernetes sandboxed jobs;
- it does not certify Docker daemon/host security or prevent every container escape;
- it does not replace least-privilege customer IAM, STS ExternalId, KMS, tenant isolation, secrets rotation, SBOM/vulnerability scanning or incident response.

Production hosting must separately implement network egress controls and a reviewed per-job execution isolation boundary. Use workload identity/task roles for hosted AWS workers. The temporary SSO credential injection helper remains a local disposable-account workflow only; never place long-lived AWS user keys in `.env` or an image.

## Rollback

To roll back the container hardening configuration, revert the v0.26.0 Compose and checker changes and redeploy the prior reviewed image/configuration. Do not remove or recreate PostgreSQL, Redis or Keycloak volumes. A rollback should be treated as a security exception and recorded with an owner and expiry.
