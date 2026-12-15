# BYOC Platform v0.12.0 — Application Delivery Patch

This is an incremental overlay for the existing `Startup.v2/startupV2` repository at the tested v0.11.0 baseline. It is not a replacement project or full source archive.

## Included feature cycle

- Build artifact handoff from Pipeline Service to Deployment Service.
- CycloneDX SBOM generation, storage, download and hash validation.
- Trivy source/image scanning and digest-preserving Skopeo promotion of the scanned image.
- Provenance metadata checks, immutable digest deployment and runtime health checks.
- Exact-plan approval for deployments and rollback to the preceding successful immutable release.
- Pull-request preview lifecycle for Compose/Kubernetes: create, isolated naming, PR-close cleanup, TTL expiry, manual cleanup and target-side cleanup job handling.
- Dashboard controls, migrations, CI/backend tests and operations documentation.

## 1. Back up the current project

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.12.0 application delivery"
```

Back up PostgreSQL as well. Do not include `.env`, secrets, Terraform state, customer data or credentials in Git.

## 2. Overlay the patch

Extract this ZIP into the existing repository root, preserving paths. Do not create a new project folder and do not delete existing files.

```bash
unzip -o ~/Downloads/byoc-application-delivery-patch-v0.12.0.zip -d .
```

Keep your existing `.env`, GitHub App credentials, IAM setup, Keycloak data and PostgreSQL volumes. The existing local `PIPELINE_EXECUTOR=mock` remains a simulated-only mode; it does not build an image and mock runs cannot be deployed.

## 3. Apply additive migrations

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
docker compose up -d postgres
make migrate-application-delivery-v012
```

The migration script updates only the existing `pipelines` and `deployments` databases. It adds SBOM/provenance columns, preview tables and rollback metadata. Both SQL migrations are additive and re-runnable. Never run `docker compose down -v` for this upgrade.

## 4. Test the backend

```bash
make test-application-delivery
make test
python -m compileall -q services/pipeline-service/app services/deployment-service/app
```

## 5. Test the dashboard

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

## 6. Validate Compose and rebuild changed services

```bash
docker compose config --quiet
docker compose up --build -d \
  pipeline-service pipeline-worker \
  deployment-service deployment-preview-sweeper dashboard
```

Inspect service status and logs:

```bash
docker compose ps -a
docker compose logs --tail=150 pipeline-service pipeline-worker deployment-service deployment-preview-sweeper
```

Readiness checks (these verify database connectivity, not only process liveness):

```bash
curl -fsS http://localhost:8006/ready
curl -fsS http://localhost:8007/ready
curl -fsS http://localhost:8006/health
curl -fsS http://localhost:8007/health
```

Open:

- Pipelines: `http://localhost:3000/console/pipelines`
- Deployments: `http://localhost:3000/console/deployments`

## 7. Configure real image builds

To move beyond mock runs, provision a private remote BuildKit endpoint using mutual TLS and per-job isolation. Configure `PIPELINE_EXECUTOR=buildkit`, `BUILDKIT_ADDR`, mount its CA/client certificate/key read-only in `secrets/buildkit/`, and connect a least-privilege OCI registry. Production additionally requires KMS-backed registry-secret encryption. Do not mount the host Docker socket into the build worker or expose unauthenticated BuildKit TCP.

The pipeline worker runs Trivy scans and promotes the already-scanned quarantine image with Skopeo while preserving its digest. Check the SBOM download from the selected pipeline run before using the image for a release.

## 8. Customer runtime and preview setup

Enroll a customer-side deployment agent for the target runtime. For Kubernetes, pre-create a dedicated preview namespace and bind the agent to namespace-scoped Roles/RoleBindings; previews use PR-specific Deployment/Service names and `ClusterIP`. Do not grant cluster-admin to the agent. Helm releases are supported for normal deployments, but Helm PR previews are rejected because arbitrary charts may create cluster-scoped resources.

For Docker Compose, the agent binds the app port to loopback. Configure customer-owned reverse proxy/ingress and TLS separately. Preview cleanup needs an online customer agent; an offline target keeps cleanup queued until it reconnects.

## Production-readiness boundary

This release has automated backend coverage, but a green unit suite is not production certification. Before customer production, validate real BuildKit, Trivy, registry push/promotion, Docker/Kubernetes/Helm runtime operations, failure recovery, tenant isolation, Kubernetes RBAC, encrypted state/artifact storage, backup restore, signed provenance, key rotation, monitoring, support and an independent security review. The build provenance in this release is structured unsigned metadata, not a cryptographically signed SLSA/in-toto attestation. See `docs/operations/application-delivery-v012.md` for the complete limitations and validation checklist.
