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
  subscription_id                 = var.subscription_id
  tenant_id                       = var.managing_tenant_id
  use_oidc                        = true
  resource_provider_registrations = "none"
}

variable "subscription_id" { type = string }
variable "managing_tenant_id" { type = string }
variable "resource_group_name" { type = string }
variable "location" { type = string }
variable "registry_name" { type = string }
variable "platform_tags" { type = map(string) }

resource "azurerm_container_registry" "main" {
  name                          = var.registry_name
  resource_group_name           = var.resource_group_name
  location                      = var.location
  sku                           = "Premium"
  admin_enabled                 = false
  public_network_access_enabled = false
  zone_redundancy_enabled       = false
  tags                          = var.platform_tags
}

output "registry_id" { value = azurerm_container_registry.main.id }
output "registry_name" { value = azurerm_container_registry.main.name }
output "login_server" { value = azurerm_container_registry.main.login_server }
