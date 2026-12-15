# Provisioning service — v0.9.0

The provisioning service is a separate API/worker boundary for governed infrastructure creation. It uses a dedicated PostgreSQL database and the same verified OIDC/organization membership pattern as the infrastructure service.

## v0.9 scope

- AWS target registration with a unique ExternalId, encrypted at rest; list APIs never return the ExternalId.
- STS `AssumeRole` and account verification.
- Two fixed Terraform templates: `private_s3_bucket` and `private_ecr_repository`.
- Customer-owned S3 remote state with native S3 lock files.
- Encrypted saved plans (Fernet only in local development; KMS data-key envelope encryption required in production configuration).
- Idempotent job creation, bounded lease recovery, hash-bound owner/admin approval and exact saved-plan apply.
- No arbitrary HCL, update, destroy, Azure/GCP provisioning or automatic retry after an uncertain apply.

## Run locally

Follow the root `PATCH-INSTRUCTIONS.md` and `docs/provisioning/aws-target-setup-v0.9.md`. The local feature gate is intentionally off by default. Set `ENTITLEMENTS_DEV_ENABLE_INFRASTRUCTURE_PROVISIONING=true` only for local sandbox testing. Production does not honor this override; the production billing entitlement must be integrated in a later release.

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test-provisioning
```

The API health endpoint is `/health`; interactive OpenAPI docs are at `/docs`. The worker runs as `python -m app.worker` in a separate container.

## Database

The service owns the `provisioning` database. Fresh local PostgreSQL volumes create it via `infra/local/postgres-init/06-create-provisioning-database.sh`. Existing volumes must be upgraded explicitly with:

```bash
./scripts/create-provisioning-db.sh
./scripts/migrate-provisioning-v09.sh
```

The migration is additive and idempotent. Production schema creation is refused at startup; production migrations are applied out-of-band.

## Operational safety

- Do not mount the Docker socket into the worker.
- Use a dedicated platform worker IAM role and customer-side role delegation with ExternalId.
- Use customer-owned versioned and encrypted S3 state; keep BYOC's own plan artifacts encrypted.
- Do not add arbitrary templates or caller-supplied HCL to this service.
- Treat all apply failures after the apply boundary as uncertain until reconciled against customer AWS resources and state.
- Do not use this milestone for customer production environments until the `PRODUCTION_READINESS.md` gates are completed.

## v0.10 reliability and AWS sandbox additions

- The API/worker/PostgreSQL share an explicit `provisioning_runtime` network; the database hostname is `provisioning-postgres` inside Compose. The published host port (for example 5433) is not used for container-to-container DB traffic; containers use port 5432.
- `/health` is liveness; `/ready` checks the provisioning DB and is used by the API container health check.
- The worker retries transient DB DNS/connect errors before starting its polling loop. Its Docker health check also executes `SELECT 1`.
- Run `make migrate-provisioning-v010` to add stack verification outputs/timestamp columns to a v0.9 database.
- After an apply, the worker verifies the S3/ECR resource with AWS APIs before marking the stack deployed. `outputs` exposes only the approved non-sensitive Terraform outputs.
- Use `docs/provisioning/aws-account-bootstrap-v0.10.md` to bootstrap the dedicated sandbox role and customer-owned state bucket. Local AWS credentials should come from IAM Identity Center and the temporary-STS helper, not from long-lived keys.

v0.10 remains a disposable AWS sandbox milestone, not production certification. The mandatory production gates are listed in `PRODUCTION_READINESS.md`.

## v0.11.0 customer deployment modes

The provisioning service now exposes three execution paths for supported fixed AWS stacks:

- Managed execution: the BYOC worker produces an encrypted saved plan, requires owner/admin approval bound to that plan hash, then applies and verifies it.
- Customer source export: the service produces a deterministic source-only ZIP; BYOC does not execute it.
- Customer GitHub PR: the provisioning service asks the GitHub integration service to write an immutable generated source branch and open a PR in the organization's selected connected repository. PR plan and manually dispatched apply workflows execute under customer-owned GitHub Actions and customer AWS OIDC roles.

Delivery endpoints are tenant-scoped. `Idempotency-Key` is required on export and PR creation. Delivery history omits the callback credential. The response to the creator contains the callback token for repository-secret setup; store it under the unique secret name returned by the API/UI. Optional callbacks are authenticated with a high-entropy per-delivery token and update a monotonic CI status record.

The additive migration is `migrations/0003_customer_delivery.sql`; from the repository root run `make migrate-provisioning-v011`. For current setup and security requirements, read `PATCH-INSTRUCTIONS-v0.11.0.md`.


## v0.16.0 — Google Cloud provisioning foundation

The provisioning service now supports GCP target registration using ADC in local development or Workload Identity Federation in hosted environments. The worker impersonates separate customer target and GCS state service accounts. It validates the target project, state project, state bucket project-number ownership, Object Versioning, uniform bucket-level access and Public Access Prevention before marking a target verified.

Two fixed create-only templates are available when `PROVISIONING_GCP_ENABLED=true`: `secure_gcp_storage_bucket` and `gcp_artifact_registry`. Both use the pinned Google provider 8.12.0. Plans that contain update, replacement or delete actions are rejected; apply remains bound to the exact approved plan hash. GCS backend state uses a tenant-scoped prefix and Terraform's native GCS state locking.

See `docs/provisioning/gcp-target-setup-v0.16.md` for local ADC, hosted WIF, target/state service-account grants, GCS bucket preparation and onboarding. Add the settings from `.env.v0.16.gcp.example` once to the ignored `.env`. Keep `PROVISIONING_GCP_ENABLED=false` until all Google identities and permissions are ready.

This is the initial GCP provisioning slice, not full GCP application runtime deployment. Cloud Run/GKE workload rollout, private endpoints/DNS, existing-resource import, update/destroy and arbitrary HCL are not enabled.
