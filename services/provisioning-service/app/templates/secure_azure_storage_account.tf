terraform {
  required_version = ">= 1.10.0, < 2.0.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 5.16.0"
    }
  }
  backend "azurerm" {}
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
  # Azure Lighthouse authorizes the managing-tenant service principal at the
  # customer resource-group scope. Do not use the customer's tenant here.
  tenant_id                       = var.managing_tenant_id
  use_oidc                        = true
  resource_provider_registrations = "none"
}

variable "subscription_id" { type = string }
variable "managing_tenant_id" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "storage_account_name" { type = string }
variable "platform_tags" { type = map(string) }

resource "azurerm_storage_account" "main" {
  name                              = var.storage_account_name
  resource_group_name               = var.resource_group_name
  location                          = var.location
  account_tier                      = "Standard"
  account_replication_type          = "LRS"
  account_kind                      = "StorageV2"
  https_traffic_only_enabled        = true
  min_tls_version                   = "TLS1_2"
  allow_nested_items_to_be_public   = false
  shared_access_key_enabled         = false
  public_network_access             = "Disabled"
  infrastructure_encryption_enabled = true
  cross_tenant_replication_enabled  = false
  tags                              = var.platform_tags
}

output "storage_account_id" { value = azurerm_storage_account.main.id }
output "storage_account_name" { value = azurerm_storage_account.main.name }
output "primary_blob_endpoint" { value = azurerm_storage_account.main.primary_blob_endpoint }
