# BYOC v0.8 — Customer-controlled Terraform adoption

## Scope

v0.8 creates a reusable, downloadable Terraform import bundle for a limited allowlist of discovered AWS resources. BYOC does **not** assume the customer's Terraform role, run `terraform plan/apply`, store customer Terraform state, or receive binary plan files. The customer owns the backend and performs the import in its own controlled environment.

Supported mappings in this release:

| BYOC inventory type | Terraform resource | Import identifier |
|---|---|---|
| `ec2.instance` | `aws_instance` | Instance ID |
| `ec2.vpc` | `aws_vpc` | VPC ID |
| `ec2.subnet` | `aws_subnet` | Subnet ID |
| `ec2.security_group` | `aws_security_group` | Security group ID |
| `s3.bucket` | `aws_s3_bucket` | Bucket name |
| `rds.db_instance` | `aws_db_instance` | DB instance identifier |
| `eks.cluster` | `aws_eks_cluster` | Cluster name |
| `ecs.cluster` | `aws_ecs_cluster` | Cluster name |

Azure, GCP, Kubernetes-agent, Docker/Compose, and VM inventory types are not importable through v0.8. They remain discoverable in Identify, but the API returns a reason when they are not supported for adoption.

## User workflow

1. Refresh discovery. v0.8 requires a resource to be present in a recent (less than 24-hour-old) cloud-account inventory.
2. Assess selected resources. The customer must select resources from one active AWS connection and account. The service rejects unknown resource types, malformed import IDs, duplicate import identities, stale inventory and resources already in an adoption bundle.
3. Choose the state backend. `existing` means the customer will run the bundle within an existing Terraform root/backend. `s3` generates a partial S3 backend configuration for a bucket owned by the customer.
4. Download the generated source ZIP. It contains import blocks, provider aliases, manifest, account preflight script, README and a minimal import-report helper.
5. Customer reviews the account, IDs, regions, source and state backend; runs the account preflight; initializes Terraform; generates resource configuration; reviews it; creates a saved plan; confirms **only imports** are planned; obtains a second reviewer; and applies that exact saved plan.
6. The customer may submit a minimal report. BYOC marks this `customer_reported_not_independently_verified`; the report is not proof from the platform that the customer's state backend contains the resources.

## Terraform generation caveat

Terraform's `-generate-config-out` capability is documented as experimental. It may generate configuration that needs manual cleanup or may report conflicting arguments. Review and normalize the generated `.tf` files before creating the final saved plan. Do not assume generated configuration is production-ready merely because Terraform emitted it.

The bundle intentionally emits **import blocks without empty resource stubs**. Terraform must create the initial resource configuration from the import blocks when the customer runs `terraform plan -generate-config-out=generated_resources.tf`.

## State backend controls

For the generated S3 backend option:

- The bucket must already exist and be owned/controlled by the customer.
- Enable S3 bucket versioning, public-access block, encryption and a restrictive bucket/IAM policy.
- The example turns on `use_lockfile = true`; this requires Terraform 1.10 or newer.
- Scope the customer's identity to the state object and its `.tflock` object. Do not embed credentials in `backend.hcl`.
- If a KMS key is supplied, it must be in the same region as the S3 backend and the customer identity must have the required KMS permissions.
- The customer is responsible for state backup, access reviews and recovery.

For an existing backend, the bundle does not replace or override the customer's backend configuration. The customer must place the bundle into the right Terraform root and use that root's established initialization procedure.

## Sensitive data handling

The API stores the generated text source and a sanitized manifest. It does not store raw state, provider credentials, raw `terraform show -json` output or binary plan files. The helper streams `terraform show -json` through a pipe and only emits the exact resource addresses, Terraform types, remote IDs and state serial required by the report API. It does not write raw state JSON to disk.

The source bundle can still reveal customer resource identifiers, regions, names and selected tags. Restrict access to the bundle, apply database/object-storage encryption and retention rules, and delete bundle metadata when it is no longer required. Deleting a BYOC bundle does not delete or modify customer infrastructure or customer Terraform state.

## Production database rollout

For local development, `INFRA_AUTO_CREATE_SCHEMA=true` keeps the existing metadata bootstrap behavior.

For production:

1. Set `APP_ENV=production` and `INFRA_AUTO_CREATE_SCHEMA=false`.
2. Back up the infrastructure database and verify a restore procedure.
3. Apply `services/infrastructure-service/migrations/0002_adoption.sql` using `scripts/migrate-infrastructure-v08.sh` (or an equivalent reviewed migration runner).
4. Start the new service version. Startup verifies that all required tables exist and fails closed if migrations are missing.

The SQL migration is additive and idempotent. It creates adoption metadata tables and indexes; it does not drop or rewrite the existing v0.7 discovery tables.

## Known limitations and production gates

- AWS import is the only provider-specific adoption adapter in v0.8.
- Only the eight resource types above are supported; expanding the allowlist requires testing each Terraform provider import format and resource schema.
- BYOC does not independently verify the customer's final Terraform state. Completion reports are customer-reported.
- Inventory fingerprint changes are not equivalent to Terraform drift or a Terraform plan. They only indicate that discovery metadata changed after the customer-reported import.
- Live AWS sandbox tests, generated HCL `terraform validate`/plan tests, IAM policy review, security testing, migration rehearsal, backup restore test, and operational alerting must pass before production customer onboarding.
