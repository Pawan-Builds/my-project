targetScope = 'resourceGroup'

@description('Full resource ID output by lighthouse-registration-definition.bicep.')
param registrationDefinitionId string

@description('Stable label identifying this customer resource group delegation.')
param assignmentName string = 'BYOC delegated provisioning access'

var assignmentGuid = guid(resourceGroup().id, registrationDefinitionId, assignmentName)

resource assignment 'Microsoft.ManagedServices/registrationAssignments@2022-10-01' = {
  name: assignmentGuid
  properties: {
    registrationDefinitionId: registrationDefinitionId
  }
}

output registrationAssignmentId string = assignment.id
