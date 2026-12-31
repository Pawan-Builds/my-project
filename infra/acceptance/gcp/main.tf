terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    google = { source = "hashicorp/google", version = "8.12.0" }
  }
}

variable "project_id" { type = string }
variable "region" { type = string }
variable "bucket_name" { type = string }
variable "labels" { type = map(string) }

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_storage_bucket" "acceptance" {
  name                        = var.bucket_name
  project                     = var.project_id
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  labels                      = var.labels
  versioning { enabled = true }
  lifecycle_rule {
    action { type = "Delete" }
    condition { age = 2 }
  }
}
output "resource_id" { value = google_storage_bucket.acceptance.id }
