# Azure Terraform state identity prerequisites

The state backend is a separate data-plane security boundary from Azure Lighthouse.

1. Create a dedicated storage account and a private Blob container for Terraform state. Enable Blob versioning, soft delete, encryption, and disable public network access.
2. Create a customer-tenant app registration/service principal for the state identity. Add a federated identity credential that trusts the exact issuer, subject, and audience of the BYOC worker workload identity. No client secret is needed.
3. Assign **Storage Blob Data Contributor** directly to that service principal at the single Terraform state container scope. The built-in role ID is `ba92f5b4-2d11-453d-a403-e96b0029c9fe`.
4. Provide the state identity's tenant ID, client ID, subscription ID, storage account name, resource group and container to the BYOC target form.
5. The same mounted OIDC assertion file is exchanged for tokens for two different app registrations. Both registrations must have a matching federated credential. A Lighthouse delegation alone does not grant Blob data-plane permissions.

The state storage account can live in a different subscription from the managed workload subscription; set the state subscription separately in the BYOC target form.
