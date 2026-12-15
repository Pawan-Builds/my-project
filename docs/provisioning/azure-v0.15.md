# BYOC v0.15.0 — Azure provisioning and deployment

v0.15 adds managed, create-only Azure provisioning for two fixed Terraform templates. Existing AWS targets, stacks, Terraform plans, saved state, customer exports and GitHub delivery are preserved.

## Supported scope

- Azure subscriptions with Azure Lighthouse delegation to the BYOC managing tenant.
- Managed resource group must exist before the target is registered and delegated.
- `secure_azure_storage_account`: StorageV2, HTTPS-only, TLS 1.2, anonymous blob access disabled, shared-key access disabled, public network access disabled.
- `azure_container_registry`: Premium ACR, admin account disabled, public network access disabled.
- AzureRM provider is pinned to `5.16.0`; Terraform is pinned to `1.10.5` in the provisioning worker image.
- Plan policy permits only resource creation and no-op actions. Update, replacement and deletion actions fail closed.
- Source export and GitHub PR delivery remain AWS-only in this release. GCP provisioning, arbitrary HCL, resource group creation, private endpoint creation, resource update/destroy and drift remediation are not included.

ACR is created with public network access disabled. The release does not create its Private Endpoint, private DNS zone or VNet links. The customer must configure a reachable private endpoint/network path before pushing or pulling images from that registry.

## Identity model

There are two independent Azure identity paths:

1. **Managing identity**: an app registration/service principal in the BYOC managing tenant. Azure Lighthouse delegates the customer's managed resource group to this identity. It is used for ARM operations on the target subscription/resource group.
2. **State identity**: a separate customer-tenant app registration/service principal with `Storage Blob Data Contributor` directly on the Terraform state Blob container. Azure Lighthouse does not grant Blob data-plane access.

For hosted production, both app registrations must have federated identity credentials matching the exact worker OIDC issuer, subject and audience. The same projected OIDC assertion file may be exchanged for tokens for both app registrations only when both federated credential configurations trust the exact same issuer/subject/audience. No client secrets, account keys or SAS tokens are accepted or stored.

### Local WSL development with Azure CLI

The Docker provisioning worker image intentionally does not contain an interactive Azure CLI login. Use the host helper instead:

```bash
az login --tenant <BYOC_MANAGING_TENANT_ID>
az account show --output table
```

Set these `.env` values for local testing:

```dotenv
APP_ENV=development
PROVISIONING_AZURE_ENABLED=true
AZURE_AUTH_MODE=azure_cli
AZURE_TENANT_ID=<BYOC_MANAGING_TENANT_ID>
```

Do not add `AZURE_CLIENT_SECRET`, storage keys, SAS values or user passwords. Leave the federated token variables at their default paths; they are not used in CLI mode.

Run the worker on the WSL host so it can use the local Azure CLI session and host-installed Terraform:

```bash
source .venv/bin/activate
python scripts/run-provisioning-worker-azure-cli.py
```

The helper stops the Docker `provisioning-worker` before starting the host worker to prevent duplicate job consumers. It uses the local `POSTGRES_PORT` mapping to connect to the `provisioning` database. Press Ctrl+C to stop it, then restore the normal Docker worker:

```bash
docker compose start provisioning-worker
```

Do not use Azure CLI auth in production or a shared environment.

### Hosted production with workload identity

Use a hosted worker platform that can provide a projected OIDC assertion token file. Configure:

```dotenv
APP_ENV=production
PROVISIONING_AZURE_ENABLED=true
AZURE_AUTH_MODE=workload_identity
AZURE_CLIENT_ID=<BYOC_MANAGING_APP_CLIENT_ID>
AZURE_TENANT_ID=<BYOC_MANAGING_TENANT_ID>
AZURE_FEDERATED_TOKEN_FILE=/run/secrets/azure/azure-identity-token
AZURE_STATE_FEDERATED_TOKEN_FILE=/run/secrets/azure/azure-state-identity-token
```

Mount both token files read-only into the provisioning worker. The state identity client ID is entered per Azure target because customers may use different state identities. Production also requires the existing provisioning service KMS and managed-worker controls; Fernet local encryption is not production-safe.

## Customer onboarding: Azure Lighthouse

The customer must prepare a dedicated, pre-existing resource group for BYOC-managed resources. Do not delegate an entire subscription when a resource-group scope is sufficient.

1. In the customer tenant, create the dedicated resource group in the target subscription.
2. Obtain the **service principal object ID** of the BYOC managing app registration in the BYOC managing tenant. Do not use its application/client ID in the Lighthouse definition.
3. A customer administrator with `Microsoft.Authorization/roleAssignments/read`, `write` and `delete` permissions deploys the registration definition at subscription scope. The included Bicep file assigns the built-in Contributor role to the managing service principal.
4. Deploy the registration assignment at the dedicated resource-group scope, pointing to the registration definition ID from step 3.
5. Verify the registration assignment in the customer subscription and record the delegated scope. Customers can remove the assignment to revoke access.

Example with Azure CLI (run by the customer administrator in the customer tenant):

```bash
az deployment sub create \
  --name byoc-lighthouse-definition \
  --location eastus \
  --template-file infra/azure/lighthouse-registration-definition.bicep \
  --parameters managingTenantId=<BYOC_MANAGING_TENANT_ID> \
               managingServicePrincipalObjectId=<BYOC_MANAGING_SERVICE_PRINCIPAL_OBJECT_ID>
```

Read the `registrationDefinitionId` output, then deploy the assignment at the dedicated resource-group scope:

```bash
az deployment group create \
  --resource-group <BYOC_MANAGED_RESOURCE_GROUP> \
  --name byoc-lighthouse-assignment \
  --template-file infra/azure/lighthouse-resource-group-assignment.bicep \
  --parameters registrationDefinitionId=<FULL_REGISTRATION_DEFINITION_RESOURCE_ID>
```

The customer administrator performing onboarding needs role-assignment permissions. BYOC's delegated runtime identity receives Contributor only at the dedicated resource-group scope; it is not granted Owner.

## Customer-owned Terraform state

Create a separate storage account and Blob container for Terraform state before registering the target. It may be in a different subscription and tenant from the managed resource group.

- Enable Blob versioning and soft delete; use platform-managed encryption or customer-managed keys according to the customer's policy.
- Disable anonymous Blob access and shared-key authentication.
- Grant the state identity `Storage Blob Data Contributor` directly at the state container scope. Do not rely on Azure Lighthouse for this permission.
- Ensure the provisioning worker can reach the Blob data-plane endpoint. If the storage account uses a Private Endpoint, provide private DNS and routing from the worker network. If using a public endpoint, use an explicit network firewall/egress allowlist; do not enable anonymous access or shared keys.
- Terraform's `azurerm` backend uses Entra ID/OIDC and Azure Blob locking. No local state file or account key is uploaded to BYOC.

## Register an Azure target

Open the Provisioning page and enter:

| Field | Value |
|---|---|
| Provider | Azure |
| Azure subscription ID | Customer managed subscription GUID |
| Customer Entra tenant ID | Customer tenant GUID |
| Resource group | Pre-existing delegated resource group |
| Region | Azure region such as `eastus` |
| State storage account | 3–24 lowercase alphanumeric Azure Storage Account name |
| State resource group | Resource group containing the state account |
| State Blob container | 3–63 lowercase letters/digits/hyphens, no consecutive hyphens |
| State subscription ID | Subscription containing the state account (may differ from managed subscription) |
| State identity tenant ID | Tenant that owns the state identity |
| State identity client ID | Required for production workload identity; optional for same-account local Azure CLI tests |

Click **Register Azure target**, then **Verify access**. Verification checks the customer resource group through ARM and the state Blob container through the separate state identity. A successful API liveness response is not a substitute for a successful target verification job.

## Provisioning workflow

1. Choose a verified Azure target.
2. Select `secure_azure_storage_account` or `azure_container_registry`.
3. Use a globally unique name with the required `byoc` prefix.
4. Generate a plan and inspect every resource action.
5. An organization owner/admin explicitly approves the exact SHA-256 plan hash.
6. Apply runs that exact encrypted plan; post-apply ARM verification checks the security properties before marking the stack deployed.

The release only permits create/no-op actions. If a plan proposes an update, replacement or delete, it is blocked. If apply is interrupted or verification is uncertain, the job enters reconciliation and is not blindly retried.

## Limitations and production gates

- The worker's public/private network path to the state Blob endpoint must be proven in the hosting environment.
- ACR Private Endpoint, DNS and VNet integration are customer-managed in this release.
- Azure source export and GitHub PR delivery are intentionally disabled until a customer-owned Azure OIDC workflow and exact-plan apply path are implemented and tested.
- Run live Azure sandbox tests for resource-group delegation, state RBAC, create-only plans, post-apply security verification, role revocation, state-lock contention, interrupted applies and backup/restore.
- Production requires workload identity, KMS-backed artifact encryption, isolated per-job Terraform execution, restricted egress, immutable worker images, security review, monitoring, tested recovery and independent penetration testing.

Passing unit tests does not constitute Azure integration or production certification.
