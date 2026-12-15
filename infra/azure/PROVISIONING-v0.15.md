# Azure provisioning v0.15.0

Azure provisioning is opt-in (`PROVISIONING_AZURE_ENABLED=false` by default). The release supports two create-only templates: `secure_azure_storage_account` and `azure_container_registry`.

Identity is split between (1) a BYOC managing-tenant app delegated through Azure Lighthouse to a designated customer resource group, and (2) a separate customer-tenant identity with Blob data-plane access to the customer-owned Terraform state container. No Azure client secret, storage key or SAS token is stored by BYOC.

See `docs/provisioning/azure-v0.15.md` for onboarding commands, required RBAC, WSL local testing, workload identity, state backend networking and validation limits.
