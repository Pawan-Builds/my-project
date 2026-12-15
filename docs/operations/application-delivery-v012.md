# Application delivery v0.12.0

This release extends the existing BYOC v0.11.0 customer deployment modes. It does not replace the repository, reset a database, or change customer cloud resources by itself.

## What is added

- A protected internal pipeline-artifact endpoint used by the deployment service.
- CycloneDX SBOM persistence and customer download, SHA-256 integrity checks, and build provenance metadata.
- Build-time source scanning and image scanning with Trivy; CRITICAL and HIGH findings fail the build.
- Promotion of the exact scanned quarantine image manifest with Skopeo `--preserve-digests`; the final image is not rebuilt after scanning.
- Deployment by immutable image digest, runtime health checks, and explicit approval of the deployment plan.
- Rollback requests that select the preceding successful non-preview immutable image. Rollback still requires a fresh plan and approval.
- Pull-request previews for Docker Compose and Kubernetes with per-target/repository/PR resource names, PR-close cleanup delivery, TTL cleanup, and a per-organization concurrency cap.
- A target-side cleanup phase that waits for an in-flight plan or apply to finish. Pending, not-yet-applied jobs are cancelled when the PR closes or preview is manually removed.
- A deployment preview sweeper and additive database migrations.

## Supported runtime and preview boundaries

- Docker Compose deployments are supported. The agent writes the application port to loopback (`127.0.0.1`) by default. Put customer-owned ingress/reverse-proxy configuration in front of it; the platform does not expose a public load balancer automatically.
- Kubernetes deployments are supported. Create and secure the target namespace before enrolling the agent. For Kubernetes previews, configure a dedicated preview namespace and namespace-scoped Role/RoleBinding for the agent. Preview Deployment and Service names are PR-specific and Service type is forced to `ClusterIP`; the platform does not create namespaces or grant the agent cluster-wide namespace permissions.
- Helm deployments remain supported for normal releases using an exact OCI chart version and SHA-256. Helm pull-request previews are intentionally rejected in this release because an arbitrary chart can contain cluster-scoped resources (for example CRDs or ClusterRoles) that cannot be safely constrained by a namespace-only preview policy.
- Preview cleanup requires the customer-side agent to reconnect. If the agent is offline, cleanup remains queued and is visible in the console; cloud/runtime resources are not claimed to be deleted until the agent reports success.

## Build execution requirements

Local development defaults to `PIPELINE_EXECUTOR=mock`. Mock runs are labelled `simulated` and cannot be deployed. They validate configuration and source handling only.

Real builds require `PIPELINE_EXECUTOR=buildkit` and all of the following:

1. A private BuildKit endpoint with mutual TLS. Do not expose unauthenticated BuildKit TCP.
2. Per-job ephemeral isolation or an equivalent hardened sandbox, with CPU, memory, disk, process, concurrency and timeout quotas enforced outside the pipeline service.
3. Restricted egress that blocks metadata endpoints and platform control-plane/database/secret networks.
4. The BuildKit CA, client certificate and client key mounted read-only under `./secrets/buildkit/`.
5. A registry connection with least-privilege push access to the quarantine and final repositories. The worker writes temporary registry auth to a mode-0600 file in a temporary directory and removes it at job end.
6. Trivy and Skopeo available in the worker image. The worker image pins the Trivy archive checksum; Skopeo promotes the same scanned manifest while preserving its digest.

The `byoc.build-provenance.v1` object produced here is structured build metadata, not a cryptographically signed in-toto/SLSA attestation. Production policy must not treat it as a substitute for signed provenance. A later hardening step should add KMS/Sigstore signing and independent signature verification before enabling high-trust production deployments.

## Configuration

Keep existing `.env` settings and secrets. The Compose changes wire the pipeline worker to `DEPLOYMENT_SERVICE_URL` and expose the preview sweeper controls:

```dotenv
PREVIEW_MAX_ACTIVE_PER_ORG=10
PREVIEW_SWEEP_INTERVAL_SECONDS=60
```

Do not change existing GitHub App credentials, internal service keys, database passwords, registry credentials or agent token peppers merely to install this patch. Production must use unique managed secrets, TLS, encrypted databases/backups and least-privilege cloud/runtime identities.

## Upgrade

From the existing repository root, back up the code and databases, overlay the v0.12 ZIP, then run:

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make migrate-application-delivery-v012
make test-pipeline
make test-deployment
make test
```

For the dashboard:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

Rebuild only affected services first:

```bash
docker compose config --quiet
docker compose up --build -d pipeline-service pipeline-worker deployment-service deployment-preview-sweeper dashboard
```

Check:

```bash
docker compose ps -a
curl -fsS http://localhost:8006/ready
curl -fsS http://localhost:8007/ready
curl -fsS http://localhost:8006/health
curl -fsS http://localhost:8007/health
docker compose logs --tail=150 pipeline-service pipeline-worker deployment-service deployment-preview-sweeper
```

The migration script applies `services/pipeline-service/migrations/0003_application_delivery.sql` to the `pipelines` database and `services/deployment-service/migrations/0002_application_delivery.sql` to the `deployments` database. Both are additive and re-runnable. Do not run `docker compose down -v`.

## Required validation before real customer production

The patch's automated tests are not production certification. Before production use, validate in your own staging environment:

- BuildKit mTLS handshake, per-job isolation, egress policy, quotas and worker termination under timeout/crash.
- Real Trivy source/image scans, CycloneDX SBOM integrity, Skopeo digest-preserving promotion and registry permissions.
- Docker Compose, Kubernetes and Helm deployments against disposable target environments; test health failure and rollback.
- Kubernetes preview namespace RBAC and cleanup; verify the agent cannot mutate other namespaces or cluster-scoped resources.
- PR close and TTL cleanup while jobs are queued, planning, applying, failed and the agent is offline.
- PostgreSQL migration rehearsal, backup/restore, concurrent preview creation and worker restart.
- Tenant isolation across builds, artifacts, SBOMs, deployments, preview records, logs and download endpoints.
- Signed build provenance (not yet implemented here), KMS-backed encryption/key rotation, independent penetration testing, monitoring, incident runbooks and support ownership.
- Legal review of terms, privacy notice, DPA, cloud authorization and customer data retention.

## Known limitations

- This release does not implement Azure or GCP image build/deployment target adapters.
- BuildKit, Trivy, registry, Docker, Kubernetes and Helm integration have not been exercised against live external services in the patch authoring environment.
- Compose and Kubernetes agents are customer-side components; the platform control plane does not itself become a customer cluster orchestrator.
- Preview links/ingress, DNS and TLS certificates are customer-managed; Compose previews bind to loopback and Kubernetes preview Services are ClusterIP.
- Helm previews are disabled; regular Helm releases remain supported.
- Build provenance is unsigned metadata pending a dedicated signing/verification implementation.
