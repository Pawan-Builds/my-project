# BYOC Platform v0.15.0 — Azure Provisioning & Deployment

Incremental overlay for the existing `Startup.v2/startupV2` repository. This release adds a managed Azure provisioning path while preserving the existing AWS provisioning implementation.

## Before applying

1. Work from the existing repository root; do not create a replacement project.
2. Back up the working tree and the `provisioning` PostgreSQL database.
3. Keep `.env`, Docker volumes, Keycloak data, AWS account configuration, and customer Terraform state out of source control.
4. Read `ENV-AUDIT-v0.15.0.md`. The `.env` values shared with the patch authoring conversation must be treated as exposed and rotated.

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.15.0"
docker compose exec postgres pg_dump -U "$POSTGRES_USER" -d provisioning > provisioning-before-v015.sql
```

If the `pg_dump` shell variables are not exported in your WSL shell, use the configured database user explicitly:

```bash
docker compose exec postgres pg_dump -U byoc -d provisioning > provisioning-before-v015.sql
```

## Apply the patch

Extract `byoc-azure-provisioning-deployment-patch-v0.15.0.zip` into the existing repository root:

```bash
unzip -o ~/Downloads/byoc-azure-provisioning-deployment-patch-v0.15.0.zip -d .
```

Do not overwrite your real `.env` with `.env.v0.15.template`. The template is a clean reference with placeholders. Merge its missing non-secret settings into the existing ignored `.env`, generate new secrets locally, and never commit either file.

## Clean up `.env`

The `.env` shared for the audit contained duplicate provisioning keys, escaped/Markdown-formatted URLs and comments, and values that should be rotated. Compose uses the last occurrence of a duplicate key. Keep exactly one copy of each setting.

For local WSL development, retain the existing local ports and use plain URL values, for example:

```dotenv
OIDC_ISSUER=http://localhost:8088/realms/byoc-local
OIDC_JWKS_URL=http://keycloak:8080/realms/byoc-local/protocol/openid-connect/certs
NEXT_PUBLIC_PROVISIONING_API=http://localhost:8009
CORS_ORIGINS=http://localhost:3000
GITHUB_INTEGRATION_URL=http://github-integration-service:8000
```

Use ordinary `#` comments, no leading backslashes, no Markdown link syntax, and no duplicate variable names. Keep `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN` empty; use AWS IAM Identity Center/SSO instead.

Audit the local file without printing secret values:

```bash
python scripts/validate-env-v015.py --file .env
```

The audit intentionally fails when generated placeholders, duplicate variables, escaped comments, Markdown URLs, or incomplete Azure settings remain.

## Azure modes

Azure is disabled by default. Do not enable it until the customer resource group is delegated through Azure Lighthouse and the separate Terraform-state Blob identity is configured.

### Local WSL sandbox mode

Use Azure CLI only in local development/test:

```dotenv
APP_ENV=development
PROVISIONING_AZURE_ENABLED=true
AZURE_AUTH_MODE=azure_cli
AZURE_TENANT_ID=<BYOC_MANAGING_TENANT_ID>
```

Then authenticate in WSL:

```bash
az login --tenant <BYOC_MANAGING_TENANT_ID>
az account show --output table
```

Install Terraform and Azure CLI on the WSL host. Run the host worker helper, which stops the Docker provisioning worker first so that two workers cannot claim the same jobs:

```bash
source .venv/bin/activate
python scripts/run-provisioning-worker-azure-cli.py
```

Press Ctrl+C to stop the host worker, then restore the Compose worker:

```bash
docker compose start provisioning-worker
```

Do not use Azure CLI credentials in a shared or production deployment.

### Hosted workload identity mode

For production-like hosted workers, use a projected OIDC assertion file and exact federated-credential issuer/subject/audience matches for both the BYOC managing identity and the customer-owned state identity:

```dotenv
APP_ENV=production
PROVISIONING_AZURE_ENABLED=true
AZURE_AUTH_MODE=workload_identity
AZURE_CLIENT_ID=<BYOC_MANAGING_APP_CLIENT_ID>
AZURE_TENANT_ID=<BYOC_MANAGING_TENANT_ID>
AZURE_FEDERATED_TOKEN_FILE=/run/secrets/azure/azure-identity-token
AZURE_STATE_FEDERATED_TOKEN_FILE=/run/secrets/azure/azure-state-identity-token
```

Mount those token files read-only into the provisioning worker. Never put Azure client secrets, Storage account keys, or SAS tokens in `.env`. Production also requires the existing provisioning KMS configuration and hardened worker isolation; local Fernet keys and auto-created schemas are development-only.

## Azure Lighthouse and state setup

Read `docs/provisioning/azure-v0.15.md` before creating a target. It contains:

- the managing-tenant and customer-tenant identity split;
- the supplied subscription registration definition and resource-group assignment Bicep templates;
- the required role-assignment privileges for the customer's onboarding administrator;
- the direct `Storage Blob Data Contributor` data-plane grant for the customer state identity;
- private endpoint/DNS/routing requirements for workers that need to reach a private Blob endpoint;
- target registration fields, verification, plan, approval, apply, and recovery boundaries.

The managed BYOC identity is delegated Contributor only at the dedicated customer resource-group scope. The platform does not require subscription-wide Owner. The state identity is separate because Lighthouse grants ARM management-plane access, not Blob data-plane access.

## Database migration

Keep the existing database and apply the additive migration through the repository target:

```bash
docker compose up -d postgres
make migrate-provisioning-v015
```

This runs the existing provisioning migrations in order and then adds `0004_azure_targets.sql`. It does not drop tables or volumes. For production, use `PROVISIONING_AUTO_CREATE_SCHEMA=false` and rehearse migration plus restore on a production-like database copy first.

## Tests and build

```bash
make test-azure-provisioning
make test-provisioning
python -m compileall -q services/provisioning-service/app scripts
python scripts/validate-env-v015.py --file .env
docker compose config --quiet
```

Then build and restart only the affected services:

```bash
docker compose up --build -d provisioning-service provisioning-worker dashboard
docker compose ps -a
docker compose logs --tail=150 provisioning-service provisioning-worker
```

The provisioning API health endpoint is liveness only. Use readiness for dependency status:

```bash
curl -fsS http://localhost:8009/health
curl -fsS http://localhost:8009/ready
curl -fsS http://localhost:8009/v1/templates
```

Open `http://localhost:3000/console/provisioning`. Azure templates appear only when `PROVISIONING_AZURE_ENABLED=true`.

## First Azure sandbox test

Start with a non-production customer subscription and a dedicated pre-created resource group. Register the Azure target, verify Lighthouse access and state Blob access, then create either:

- `secure_azure_storage_account` (StorageV2 with HTTPS/TLS, anonymous blob access disabled, shared-key access disabled, public network access disabled), or
- `azure_container_registry` (Premium ACR with admin account and public network access disabled).

Names must begin with `byoc`. Inspect the complete Terraform plan, approve the exact plan hash, and apply. The policy rejects updates, replacements and deletes. Check the actual resource properties in Azure after verification.

ACR is private by default, but v0.15 does not create its Private Endpoint, private DNS zone, or VNet links. The customer must establish a reachable private network path before pushing/pulling images. The state Blob endpoint must also be reachable from the worker network; private endpoints need private DNS and routing.

## Scope boundary

v0.15 adds managed Azure provisioning for the two templates above. It does not add Azure source export or GitHub PR delivery, GCP managed provisioning, arbitrary HCL, resource-group creation, private endpoint provisioning, update/destroy, drift remediation, or production certification. AWS provisioning remains available and its target/schema fields are preserved.
