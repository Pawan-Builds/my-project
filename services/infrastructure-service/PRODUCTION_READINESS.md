# v0.8 Production readiness — infrastructure adoption

v0.8 adds a customer-controlled Terraform import bundle workflow. It is intentionally **not** a BYOC-managed Terraform apply system.

## Implemented

- Tenant-scoped adoption assessment and bundle generation.
- Explicit AWS resource import allowlist for EC2 instance, VPC, subnet, security group, S3 bucket, RDS DB instance, EKS cluster and ECS cluster.
- Account/region/identifier validation and duplicate remote identity rejection.
- Fresh-inventory check (24-hour maximum age) and active connection check.
- Idempotency key bound to a canonical request fingerprint; concurrent inventory adoption is serialized with database row locks where supported.
- Customer-owned state backend choices: existing backend or customer-owned S3 partial backend configuration.
- Deterministic bundle ZIP, SHA-256 integrity checking and no-store download response.
- Terraform import blocks without resource stubs so `-generate-config-out` can generate starter resource configuration.
- Customer account preflight helper and state report helper that streams Terraform state JSON through memory and emits only minimal expected resource metadata.
- Tenant/role/entitlement checks, audit events and customer deletion of BYOC bundle metadata.
- Deletion does not affect customer cloud resources or customer Terraform state.
- Versioned additive PostgreSQL migration and production schema verification mode.
- Regression tests for resource mapping, generated HCL shape, safe state report output, tenant isolation, role/feature gates, idempotency collision, stale inventory, backend validation and metadata deletion.

## Explicitly not implemented in v0.8

- BYOC does not assume customer Terraform roles to import resources.
- BYOC does not run Terraform/OpenTofu plan or apply for adoption.
- BYOC does not receive or store raw customer state or binary plans.
- Azure/GCP imports are not supported yet.
- Existing Kubernetes, Docker/Compose hosts, on-premises resources and VMs are not imported by this bundle workflow.
- Terraform state adoption is not independently verified by the platform; the status is customer-reported.
- Inventory fingerprint deltas are not Terraform drift detection.

## Mandatory gates before production customers

1. Run live AWS sandbox tests for every supported importer and account boundary. Verify all import IDs against the pinned AWS provider version and real services.
2. Test the generated HCL with supported Terraform versions. `-generate-config-out` is experimental and generated configuration may require manual edits.
3. Review the customer's IAM role, S3 state bucket policy, KMS grants, object versioning and lock-file permissions. Never store keys in backend configuration.
4. Rehearse `0002_adoption.sql` against a production-like copy of the v0.7 database; verify backup and restore.
5. Apply schema migrations out of band and set `INFRA_AUTO_CREATE_SCHEMA=false` in production. The service fails startup if required schema tables are missing.
6. Encrypt PostgreSQL and backups at rest, restrict database access, set retention/deletion policy for bundle source and run independent security tests.
7. Review organization membership, role authorization, JWT signature/issuer/subject validation, idempotency and concurrent adoption under production-like PostgreSQL.
8. Alert on adoption bundle generation errors, repeated idempotency conflicts, download failures, stale inventory and customer-reported import failures.
9. Clearly explain that deleting the BYOC bundle removes platform metadata only; it does not destroy customer state or cloud resources.

Passing automated tests is necessary but not sufficient for production certification. The live provider, Terraform generation, security and recovery gates above remain mandatory.
