terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "5.16.0" }
  }
}

variable "subscription_id" { type = string }
variable "resource_group_name" { type = string }
variable "storage_account_name" { type = string }
variable "location" { type = string }
variable "tags" { type = map(string) }

provider "azurerm" {
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  features {}
}

resource "azurerm_resource_group" "acceptance" {
  name     = var.resource_group_name
  location = var.location
  tags     = var.tags
}
resource "azurerm_storage_account" "acceptance" {
  name                            = var.storage_account_name
  resource_group_name             = azurerm_resource_group.acceptance.name
  location                        = azurerm_resource_group.acceptance.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  https_traffic_only_enabled      = true
  min_tls_version                 = "TLS1_2"
  public_network_access           = "Disabled"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false
  tags                            = var.tags
}
output "resource_id" { value = azurerm_storage_account.acceptance.id }
