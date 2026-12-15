targetScope = 'subscription'

@description('Stable name for this BYOC managing-service offer.')
param registrationDefinitionName string = 'BYOC managed provisioning'

@description('Description shown to the customer when reviewing delegated access.')
param description string = 'Customer-authorized, resource-group-scoped infrastructure provisioning by BYOC. Access can be revoked by the customer.'

@description('Microsoft Entra tenant ID that owns the BYOC managing identity.')
param managingTenantId string

@description('Service principal object ID (not application/client ID) in the managing tenant.')
param managingServicePrincipalObjectId string

@description('Display name for the delegated managing principal.')
param managingPrincipalDisplayName string = 'BYOC Provisioning Worker'

// Built-in Contributor is scoped to a dedicated customer resource group in the
// separate registration-assignment deployment. Do not use Owner or subscription scope.
var contributorRoleId = 'b24988ac-6180-42a0-ab88-20f7382dd24c'
var definitionName = guid(subscription().id, managingTenantId, managingServicePrincipalObjectId, registrationDefinitionName)

resource definition 'Microsoft.ManagedServices/registrationDefinitions@2022-10-01' = {
  name: definitionName
  properties: {
    registrationDefinitionName: registrationDefinitionName
    description: description
    managedByTenantId: managingTenantId
    authorizations: [
      {
        principalId: managingServicePrincipalObjectId
        principalIdDisplayName: managingPrincipalDisplayName
        roleDefinitionId: contributorRoleId
      }
    ]
  }
}

output registrationDefinitionId string = definition.id
