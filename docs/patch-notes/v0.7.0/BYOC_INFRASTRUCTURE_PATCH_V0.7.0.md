# BYOC Platform v0.7.0 — Infrastructure Discovery (Identify)

This is an **incremental patch** for the existing `Startup.v2/startupV2` repository. It is not a full project archive. Extract it into the existing project root and preserve the current `.env`, PostgreSQL volumes, Keycloak data and source files that are not listed in this patch.

## What this version adds

- A separate `infrastructure-service` API and `infrastructure-worker` process.
- Organization-scoped provider connections, discovery jobs, inventory records and audit events.
- Read-only AWS discovery using cross-account STS `AssumeRole`, a unique connection ExternalId, account-ID verification and temporary credentials.
- Read-only Azure Resource Graph discovery using the platform's managed/workload identity and customer-side delegation.
- Read-only Google Cloud Asset Inventory discovery using ADC / Workload Identity Federation.
- A customer-side discovery agent for host, Docker, Compose and Kubernetes metadata; Helm listing is explicitly opt-in.
- Separate API integration and infrastructure-worker internal keys.
- Paginated provider discovery, resource caps, worker concurrency and lease renewal.
- An Infrastructure Center page with separate **Identify**, **Adapt** and **Build** categories. Only Identify is active in v0.7; Adapt/Build are explicitly marked as not enabled.

## Important scope boundary

v0.7 implements **read-only Identify**. It does not import Terraform state, create/update/delete/tag/stop/start customer resources, remediate drift, or perform infrastructure adoption. Missing resources in a partial or capped scan are not inferred to be deleted. A scan that reaches a configured cap must not be described as a complete account inventory.

## Local installation

1. Back up your current working tree (do not delete it):

   ```bash
   git status --short
   git add -A && git commit -m "checkpoint before infrastructure discovery v0.7.0"
   ```

   If you are not using Git yet, make a copy of the project folder first.

2. Download and extract this patch into your existing repository root:

   ```bash
   cd /mnt/c/users/pawan/Downloads/Startup.v2/startupV2
   unzip -o ~/Downloads/byoc-infrastructure-discovery-patch-v0.7.0.zip -d .
   ```

3. Keep your existing `.env`. Add or verify these settings; generate the two secrets independently and do not reuse `INTERNAL_SERVICE_KEY`:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   Set the first generated value as `INFRA_AGENT_TOKEN_PEPPER` and a second independently generated value as `INFRA_WORKER_SERVICE_KEY`.

   Also verify these entries exist in `.env`:

   ```dotenv
   INFRASTRUCTURE_PORT=8008
   NEXT_PUBLIC_INFRASTRUCTURE_API=http://localhost:8008
   INFRA_AGENT_POLL_SECONDS=5
   INFRA_AGENT_ENROLLMENT_TTL_SECONDS=1800
   INFRA_WORKER_POLL_SECONDS=3
   INFRA_WORKER_LEASE_SECONDS=900
   INFRA_WORKER_CONCURRENCY=2
   INFRA_MAX_RESOURCES_PER_RUN=10000
   INFRA_MAX_REGIONS_PER_CONNECTION=10
   AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN=
   ```

   Keep `INTERNAL_SERVICE_KEY` as the existing key used for service-to-service organization/entitlement calls. `INFRA_WORKER_SERVICE_KEY` must be a different value.

4. Install the new provider SDK dependencies into the existing virtual environment:

   ```bash
   source .venv/bin/activate
   python -m pip install -r requirements-dev.txt
   ```

5. Create the additional PostgreSQL database. The Compose init script creates it for a brand-new Postgres volume; because you already have a volume, run the additive script:

   ```bash
   docker compose up -d postgres
   ./scripts/create-infrastructure-db.sh
   ```

   This script creates only the `infrastructure` database if it does not exist. **Do not run `docker compose down -v`, remove volumes, or reset PostgreSQL.**

6. Run tests:

   ```bash
   make test-infrastructure
   make test
   ```

7. Build and start only the new/affected services:

   ```bash
   docker compose up --build -d infrastructure-service infrastructure-worker dashboard
   docker compose ps
   docker compose logs -f infrastructure-service infrastructure-worker
   ```

8. Check the service and open the Infrastructure Center:

   - Health: `http://localhost:8008/health`
   - API docs: `http://localhost:8008/docs`
   - Dashboard: `http://localhost:3000/console/infrastructure`

## Provider setup

Read `docs/infrastructure/provider-setup.md` before registering a provider.

- **AWS:** Set `AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN` to the platform worker IAM role. The customer creates a read-only role trusting that principal and the unique ExternalId displayed once when the connection is registered. The API intentionally refuses to register an AWS connection while the platform principal ARN is empty. The discovery worker itself needs permission to call `sts:AssumeRole` only for approved customer roles.
- **Azure:** Configure platform managed identity or workload identity and the customer-approved Azure Lighthouse/delegation scope. `AZURE_TENANT_ID` in the worker environment is the platform identity's home tenant, not the customer tenant.
- **GCP:** Configure the platform worker's ADC / Workload Identity Federation. Do not upload service-account private keys.
- **Docker/Kubernetes/on-prem:** Create a discovery agent from the UI and enroll it once. Use least-privilege read access. Do not mount an unrestricted Docker socket or grant Kubernetes `cluster-admin`.

## Authentication prerequisite

All customer-facing discovery endpoints continue to require a valid, strictly verified Keycloak access token with `sub`, issuer, signature and expiry checks, plus organization membership and role authorization. This patch does not weaken JWT validation. If the earlier missing-`sub` issue is unresolved, health checks and API documentation can be tested, but authenticated connection/agent actions will continue to return 401 until the Keycloak `basic` client scope and Subject mapper are correctly assigned to the `byoc-dashboard` client.

## Tests and verification status

In the reconstructed source archive used to create this patch, `make test` passed **96 tests**, including **22 infrastructure-service tests**. The archived baseline contained 20 GitHub tests; your most recent local baseline reported 34 GitHub tests and 88 total tests. This patch does not modify GitHub service code, so your local total may be higher (110 if the 88-test baseline remains unchanged).

Python tests, Python syntax, YAML parsing and TSX syntax were checked in the build environment. Docker was not available there, no real AWS/Azure/GCP credentials were present, and a full Next.js install/build was not run. Therefore the patch is a complete v0.7 read-only discovery implementation, **not a claim of production certification**.

## Do not use for critical production accounts yet

Before commercial onboarding, complete the gates in `services/infrastructure-service/PRODUCTION_READINESS.md`: real sandbox-account integration tests for all providers; distinct task identities and least-privilege permissions; signed, versioned agent distribution with mTLS/device identity and credential rotation; WAF/rate limits; KMS-backed encryption and encrypted backups; formal versioned DB migrations and tested restore; monitoring/runbooks; and independent security review/penetration test.
