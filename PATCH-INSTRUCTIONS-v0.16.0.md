# BYOC Platform v0.16.0 — GCP Provisioning Foundation

This is an incremental overlay for the existing `Startup.v2/startupV2` project after v0.15.0. It preserves the existing AWS and Azure flows. It does not replace the project or reset databases/volumes.

## Included

- GCP provider target registration (project ID, target service account, separate state project and state service account).
- ADC for local development and external-account Workload Identity Federation for hosted workloads.
- Separate service-account impersonation for the customer resource project and customer GCS state backend.
- GCS backend preflight including bucket/project ownership, object versioning, uniform bucket-level access, public access prevention and state-prefix list access.
- GCP Terraform templates:
  - `secure_gcp_storage_bucket`
  - `gcp_artifact_registry`
- Create/no-op-only plan policy, exact saved-plan SHA-256 approval, explicit apply and post-apply verification.
- Additive migration `0005_gcp_targets.sql`.
- Provisioning Console GCP target fields and templates.
- Local ADC preparation and credential-configuration validation scripts.

## 1. Checkpoint the existing project

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.16.0"
```

Do not commit `.env`, `secrets/`, cloud credential files, Terraform state, plans or customer data.

## 2. Extract the ZIP into the existing project root

```bash
unzip -o ~/Downloads/byoc-gcp-provisioning-deployment-patch-v0.16.0.zip -d .
```

Keep your existing `.env`. Do not replace it with `.env.example` or `.env.v0.16.gcp.example`.

## 3. Merge GCP environment settings once

Add these entries once to `.env`:

```dotenv
PROVISIONING_GCP_ENABLED=false
GCP_AUTH_MODE=workload_identity
GOOGLE_APPLICATION_CREDENTIALS=/run/gcp/application_default_credentials.json
```

Leave GCP disabled until the credential configuration, target service account, state service account and GCS bucket are ready. Do not add a service-account private key or permanent Google credentials to `.env`.

## 4. Install dependencies and apply the migration

```bash
source .venv/bin/activate
python -m pip install -r requirements-dev.txt

docker compose up -d postgres
make migrate-provisioning-v016
```

The migration is additive. It adds the GCP service-account and state-project columns and expands the state bucket field; it does not delete or replace AWS/Azure records.

## 5. Configure a local GCP sandbox (development only)

Follow `docs/provisioning/gcp-target-setup-v0.16.md` to create the customer target/state service accounts, assign the narrow custom roles, enable required APIs and prepare a dedicated versioned/private GCS state bucket.

Then:

```bash
gcloud auth application-default login
make prepare-gcp-adc-local
python scripts/validate-gcp-credentials.py --file secrets/gcp/application_default_credentials.json --mode adc
```

For local testing only, set:

```dotenv
PROVISIONING_GCP_ENABLED=true
GCP_AUTH_MODE=adc
GOOGLE_APPLICATION_CREDENTIALS=/run/gcp/application_default_credentials.json
```

ADC must be a local developer identity that is allowed to impersonate the two customer service accounts. Use an isolated sandbox project and a limited developer identity; do not use project Owner just to make tests pass.

## 6. Configure hosted production identity

Production requires `GCP_AUTH_MODE=workload_identity` and a valid Google `external_account` credential configuration mounted read-only at `/run/gcp/application_default_credentials.json`. It must not include `service_account_impersonation_url`; BYOC impersonates the target and state identities separately. Bind only the exact platform WIF principal using `roles/iam.workloadIdentityUser` on each customer service account. See the WIF section of `docs/provisioning/gcp-target-setup-v0.16.md`.

## 7. Run regression tests

```bash
make test-gcp-provisioning
make test-provisioning
make test
```

`make test` runs all project backend suites. If your workstation cannot run the combined target within its shell timeout, run the service targets individually; do not interpret a command timeout as a pass.

## 8. Build the dashboard and restart services

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..

docker compose config --quiet
docker compose up --build -d provisioning-service provisioning-worker dashboard
```

Check:

```bash
docker compose ps -a
curl -fsS http://localhost:8009/health
curl -fsS http://localhost:8009/ready
curl -fsS http://localhost:8009/v1/templates
docker compose logs --tail=150 provisioning-service provisioning-worker
```

Open `http://localhost:3000/console/provisioning`. Register the GCP target, verify access, create a test bucket or Artifact Registry repository, inspect the plan hash, approve as an owner/admin, apply, then verify the resource in the GCP console.

## Scope limits

- The initial GCP release supports two create-only resource templates: GCS bucket and Artifact Registry repository.
- It does not deploy applications to Cloud Run or GKE; it creates registry/storage resources that later deployment features can consume.
- It does not import existing GCP resources, support arbitrary HCL, update/delete, drift remediation, Cloud Run, GKE, VPC/private endpoint/DNS, billing export, or GCP FinOps ingestion.
- GCS state buckets must be pre-created by the customer. State bucket creation is intentionally not delegated to the same target apply process that needs the bucket to store state.

See `PRODUCTION_READINESS-v0.16.0.md`. Passing automated tests is not equivalent to live GCP integration or production certification.
