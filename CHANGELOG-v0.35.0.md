# BYOC v0.35.0 — Offsite database backup and restore assurance

- Eight PostgreSQL DB backups encrypted with age and S3 SSE-KMS.
- S3 versioning, Object Lock COMPLIANCE retention, KMS key rotation and immutable version-pinned index.
- Eight-database restore drill to unique empty PostgreSQL targets.
- AWS backup bucket/KMS Terraform module with scoped IAM, TLS enforcement and retention.
- Backup requires operator attestation of maintenance mode and drained writers.

See `docs/operations/v0.34-v0.35-critical-readiness.md` for setup and live run steps.
