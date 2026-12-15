# Build Pipeline Service

This service owns pipeline configurations, registry connections, run history, logs and the build worker queue. It receives GitHub events through an authenticated internal endpoint and creates idempotent pipeline runs.

## Local execution modes

- `PIPELINE_EXECUTOR=mock`: retrieves and validates a commit-pinned source archive, then marks the run `simulated`. It does **not** build, scan or push an image.
- `PIPELINE_EXECUTOR=buildkit`: runs Trivy and BuildKit against a remote BuildKit endpoint using mTLS and pushes to the selected OCI registry.

Mock execution is forbidden when `APP_ENV=production`.

## Production security requirements

The build worker must run in a separate, isolated worker pool. Do not mount `/var/run/docker.sock` into this service or worker. Docker daemon access can grant host-level control. The configured BuildKit endpoint must be private, mTLS-authenticated and isolated per tenant/job (ideally an ephemeral VM or sandboxed worker per build). Apply CPU, memory, disk, process, runtime and wall-clock limits outside this service. Restrict worker egress and never provide customer cloud credentials to the build process.

In production, registry secrets are encrypted with AWS KMS using an encryption context containing organization and registry identifiers. The worker requires narrowly scoped IAM permission to decrypt only the relevant key. For local development, use a generated Fernet key in `.env`.

The current service builds Dockerfile-based images. A pipeline may select an optional Dockerfile stage (for example `test`) whose `RUN` steps execute inside the remote BuildKit worker before the final image build. This is the controlled customer test hook in this milestone; arbitrary host-side shell commands are not accepted.

GitHub push and same-repository pull-request events are delivered through a durable outbox. Fork pull requests are deliberately ignored until a separate fork authorization and threat model is implemented. Docker Compose multi-service deployments, Kubernetes/Helm releases, GitHub Checks status reporting and preview environment lifecycle are subsequent milestones.

For local development, the worker is set to `mock`; it validates the commit-pinned source archive and Dockerfile/context paths, then records `simulated`. A simulated run is not a successful container build. Do not enable real builds until the remote BuildKit worker is isolated per tenant/job, has private mTLS networking, egress restrictions and hard resource limits.

## Pipeline behavior and important limits in v0.5

- Pushes and same-repository pull requests can enqueue runs. Fork pull requests are rejected because they require a separate authorization and untrusted-source policy.
- The worker retrieves a source archive pinned to the exact commit SHA. It never checks out a moving branch name after the event was accepted.
- `test_target` selects a named stage in the customer's Dockerfile (for example `test`). The stage is built by the remote BuildKit executor before the runtime image. If it is empty, no customer test command is inferred or executed.
- Build output is retained in the pipeline log table. Logs are access-controlled by organization and run ID. Redaction is best-effort and must not be treated as a guarantee that arbitrary customer output cannot contain sensitive data.
- Real builds push a candidate image into `<registry-prefix>/_byoc-quarantine/` and scan it before pushing the final commit tag. Configure a registry lifecycle/retention rule to delete old `_byoc-quarantine` artifacts. The platform does not currently delete these artifacts itself.
- The registry connection currently supports generic OCI username/password credentials. Dynamic, short-lived AWS ECR authorization via the customer's IAM role is not implemented in this milestone; do not store an ECR token as a long-lived registry password.
- The image tag is based on the source commit. Configure immutable-tag enforcement in the destination registry where available, and pin downstream deployments to the reported image digest.
- The current real executor handles Dockerfile image build, scan and publish. It does not yet deploy the resulting image to Docker Compose, a VM, Kubernetes or Helm. Those are subsequent deployment-engine milestones.
- GitHub Check Runs/status reporting, multi-architecture builds, build cache tenancy isolation, and preview-environment lifecycle are not included yet.

## Local setup

1. Create a local Fernet key:

   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

2. Put the generated value in your ignored `.env` as `PIPELINE_SECRET_ENCRYPTION_KEY=...`. Never commit `.env`.
3. Keep `PIPELINE_EXECUTOR=mock` for local development. `simulated` means the repository snapshot and Dockerfile/context were checked; it does not mean an image was built.
4. The `pipelines` database is created automatically only for a brand-new PostgreSQL volume by `infra/local/postgres-init/03-create-pipeline-database.sql`. For an existing volume, create it once as described in the patch instructions. Do not delete the volume.

## Real BuildKit prerequisites

Set `PIPELINE_EXECUTOR=buildkit` only after all of these are available:

- A private BuildKit endpoint with mutual TLS; no public unauthenticated BuildKit TCP endpoint.
- Ephemeral per-job or per-tenant builder isolation (prefer a disposable VM or a sandboxed runtime such as gVisor/Kata around the build worker). A single shared BuildKit daemon is not an acceptable production isolation boundary for mutually untrusted customer builds.
- CPU, memory, disk, PID, execution-time and concurrent-build limits enforced outside this service.
- Network egress controls that deny cloud metadata endpoints and internal control-plane networks, and allow only required source, package, base-image and registry destinations.
- Build worker mTLS client certificates mounted read-only under `secrets/buildkit/`; never commit these files.
- Production KMS encryption for registry credentials. The API role needs narrowly scoped KMS `Encrypt`; the worker role needs narrowly scoped `Decrypt`, with the organization/registry encryption context.
- Registry access with least-privilege push permissions and a quarantine cleanup policy.

The Compose stack deliberately does not start a BuildKit daemon. It will not mount `/var/run/docker.sock` into the build worker.
