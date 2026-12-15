# BYOC Infrastructure Service

Version 0.8 includes the v0.7 read-only Identify workflow and adds **customer-controlled AWS Terraform adoption bundles**.

## v0.8 adoption scope

The customer may assess eligible discovered AWS resources, download a Terraform import source bundle, and perform the actual import within a customer-controlled Terraform workspace and state backend. Supported types: EC2 instance, VPC, subnet, security group, S3 bucket, RDS DB instance, EKS cluster and ECS cluster.

BYOC does not execute Terraform for adoption and does not store customer state, credentials, raw state JSON or binary plan files. The optional import report is explicitly customer-reported, not independently verified. Azure/GCP and agent-discovered resources remain Identify-only in v0.8.

See `docs/infrastructure/terraform-adoption-v08.md` and `PRODUCTION_READINESS.md` for workflow, limits, migration and production gates.

## Local development

1. Keep the existing `.env` and PostgreSQL volume.
2. Local `INFRA_AUTO_CREATE_SCHEMA=true` lets SQLAlchemy create the new tables for development.
3. Run `make test-infrastructure` and the full `make test`.
4. Rebuild the infrastructure service and dashboard after applying the incremental patch.

## Production migration

Set `APP_ENV=production` and `INFRA_AUTO_CREATE_SCHEMA=false`. Back up the existing `infrastructure` database, apply `services/infrastructure-service/migrations/0002_adoption.sql` using `scripts/migrate-infrastructure-v08.sh`, and then deploy the service. Production startup verifies schema presence rather than silently creating tables.

## Safety

For S3 state mode, the customer must create and secure the state bucket, enable bucket versioning and encryption, restrict state/lock-file permissions and supply credentials only through the customer's approved identity mechanism. The bundle uses `use_lockfile = true` and requires Terraform 1.10 or newer.
