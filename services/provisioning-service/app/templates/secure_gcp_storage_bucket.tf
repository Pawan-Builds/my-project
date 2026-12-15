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
variable "bucket_name" { type = string }
variable "platform_labels" { type = map(string) }

resource "google_storage_bucket" "this" {
  project                     = var.project_id
  name                        = var.bucket_name
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  labels                      = var.platform_labels

  versioning {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "bucket_name" {
  value = google_storage_bucket.this.name
}

output "bucket_url" {
  value = "gs://${google_storage_bucket.this.name}"
}
