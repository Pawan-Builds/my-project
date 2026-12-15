terraform {
  required_version = "= 1.10.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 8.12.0"
    }
  }
}

provider "google" {
  project                     = var.project_id
  region                      = var.region
  impersonate_service_account = var.target_service_account_email
}

variable "project_id" { type = string }
variable "region" { type = string }
variable "target_service_account_email" { type = string }
variable "repository_id" { type = string }
variable "platform_labels" { type = map(string) }

resource "google_artifact_registry_repository" "this" {
  project       = var.project_id
  location      = var.region
  repository_id = var.repository_id
  description   = "Managed by BYOC Platform; customer-owned IAM-restricted registry."
  format        = "DOCKER"
  mode          = "STANDARD_REPOSITORY"
  labels        = var.platform_labels

  docker_config {
    immutable_tags = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "repository_id" {
  value = google_artifact_registry_repository.this.repository_id
}

output "repository_url" {
  value = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.this.repository_id}"
}
