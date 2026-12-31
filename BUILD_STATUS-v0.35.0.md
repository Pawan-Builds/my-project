# BYOC v0.35.0 build status

Implemented an all-eight-PostgreSQL-database age-encrypted offsite backup set, S3 SSE-KMS/versioning/Object Lock COMPLIANCE verification, KMS rotation enforcement, exact-version aggregate index and isolated restore drill. Added the dedicated AWS bucket/KMS Terraform module.

The complete local `scripts/tests` suite passed **115 tests**, including the v0.35 backup/restore and v0.34 acceptance checks. A live backup/restore drill, Terraform CLI validation and provider-account checks were not run here. Restore checks include archive hashes, transactional `pg_restore`, `SELECT 1` and table-count equality; application-level/row-level semantic comparisons are still an additional recovery exercise.
