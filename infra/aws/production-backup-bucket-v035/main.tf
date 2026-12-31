terraform {
  required_version = ">= 1.6.0, < 2.0.0"
  required_providers {
    aws = { source = "hashicorp/aws", version = "5.80.0" }
  }
}

variable "region" { type = string }
variable "bucket_name" { type = string }
variable "backup_role_name" {
  type        = string
  description = "Existing platform backup automation IAM role name to attach the least-privilege policy to."
}
variable "retention_days" {
  type    = number
  default = 90
  validation {
    condition     = var.retention_days >= 35 && var.retention_days <= 3650
    error_message = "Backup retention must be between 35 and 3650 days."
  }
}
variable "tags" {
  type    = map(string)
  default = { managed_by = "byoc-platform", purpose = "platform-backups" }
}

provider "aws" {
  region = var.region
  default_tags { tags = var.tags }
}

resource "aws_kms_key" "backups" {
  description             = "BYOC platform production PostgreSQL backup encryption"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  lifecycle { prevent_destroy = true }
}

resource "aws_kms_alias" "backups" {
  name          = "alias/byoc-platform-production-backups"
  target_key_id = aws_kms_key.backups.key_id
}

# Object Lock must be enabled at bucket creation. Do not retrofit this module
# over an existing bucket without first reviewing its data and retention policy.
resource "aws_s3_bucket" "backups" {
  bucket              = var.bucket_name
  object_lock_enabled = true
  force_destroy       = false
  lifecycle { prevent_destroy = true }
}

resource "aws_s3_bucket_versioning" "backups" {
  bucket = aws_s3_bucket.backups.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_object_lock_configuration" "backups" {
  bucket = aws_s3_bucket.backups.id
  rule {
    default_retention {
      mode = "COMPLIANCE"
      days = var.retention_days
    }
  }
  depends_on = [aws_s3_bucket_versioning.backups]
}

resource "aws_s3_bucket_public_access_block" "backups" {
  bucket                  = aws_s3_bucket.backups.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "backups" {
  bucket = aws_s3_bucket.backups.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.backups.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "backups" {
  bucket = aws_s3_bucket.backups.id
  rule {
    id     = "expire-retained-backup-versions"
    status = "Enabled"
    filter { prefix = "byoc-production/" }
    expiration { days = var.retention_days + 30 }
    noncurrent_version_expiration { noncurrent_days = var.retention_days + 30 }
    abort_incomplete_multipart_upload { days_after_initiation = 7 }
  }
}

resource "aws_s3_bucket_policy" "backups" {
  bucket = aws_s3_bucket.backups.id
  policy = data.aws_iam_policy_document.backups.json
}

data "aws_iam_policy_document" "backups" {
  statement {
    sid    = "DenyInsecureTransport"
    effect = "Deny"
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.backups.arn, "${aws_s3_bucket.backups.arn}/*"]
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
  statement {
    sid    = "DenyNonKmsObjectWrites"
    effect = "Deny"
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.backups.arn}/byoc-production/*"]
    condition {
      test     = "StringNotEquals"
      variable = "s3:x-amz-server-side-encryption"
      values   = ["aws:kms"]
    }
  }
  statement {
    sid    = "DenyWrongKmsKey"
    effect = "Deny"
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.backups.arn}/byoc-production/*"]
    condition {
      test     = "StringNotEquals"
      variable = "s3:x-amz-server-side-encryption-aws-kms-key-id"
      values   = [aws_kms_key.backups.arn]
    }
  }
}

resource "aws_iam_policy" "backup_operator" {
  name   = "byoc-platform-offsite-backup-${substr(sha256(var.bucket_name), 0, 8)}"
  policy = data.aws_iam_policy_document.backup_operator.json
}

data "aws_iam_policy_document" "backup_operator" {
  statement {
    sid = "ReadBackupBucketControls"
    actions = [
      "s3:ListBucket", "s3:GetBucketLocation", "s3:GetBucketVersioning",
      "s3:GetEncryptionConfiguration", "s3:GetBucketPublicAccessBlock", "s3:GetBucketObjectLockConfiguration"
    ]
    resources = [aws_s3_bucket.backups.arn]
  }
  statement {
    sid = "WriteAndRestoreVersionedBackups"
    actions = [
      "s3:PutObject", "s3:GetObject", "s3:GetObjectVersion", "s3:PutObjectRetention",
      "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"
    ]
    resources = ["${aws_s3_bucket.backups.arn}/byoc-production/*"]
  }
  statement {
    sid       = "ListBackupMultipartUploads"
    actions   = ["s3:ListBucketMultipartUploads"]
    resources = [aws_s3_bucket.backups.arn]
  }
  statement {
    sid       = "UseCustomerManagedBackupKey"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey", "kms:GetKeyRotationStatus"]
    resources = [aws_kms_key.backups.arn]
  }
}

resource "aws_iam_role_policy_attachment" "backup_operator" {
  role       = var.backup_role_name
  policy_arn = aws_iam_policy.backup_operator.arn
}

output "bucket_name" { value = aws_s3_bucket.backups.bucket }
output "bucket_arn" { value = aws_s3_bucket.backups.arn }
output "object_lock_mode" { value = "COMPLIANCE" }
output "retention_days" { value = var.retention_days }
output "kms_key_arn" { value = aws_kms_key.backups.arn }
