terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = "5.80.0" }
  }
}

variable "region" { type = string }
variable "bucket_name" { type = string }
variable "tags" { type = map(string) }

provider "aws" {
  region = var.region
  default_tags { tags = var.tags }
}

resource "aws_s3_bucket" "acceptance" {
  bucket        = var.bucket_name
  force_destroy = true
}
resource "aws_s3_bucket_public_access_block" "acceptance" {
  bucket                  = aws_s3_bucket.acceptance.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_server_side_encryption_configuration" "acceptance" {
  bucket = aws_s3_bucket.acceptance.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}
resource "aws_s3_bucket_versioning" "acceptance" {
  bucket = aws_s3_bucket.acceptance.id
  versioning_configuration { status = "Enabled" }
}
output "resource_id" { value = aws_s3_bucket.acceptance.arn }
