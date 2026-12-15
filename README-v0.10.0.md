# BYOC v0.10.0 — Provisioning reliability and AWS sandbox integration

v0.10.0 builds incrementally on v0.9.0. It addresses the reported provisioning-worker DNS/connection startup failure and adds a safer AWS sandbox bootstrap path.

## Main changes

- Dedicated shared Compose network and stable `provisioning-postgres` DNS alias.
- Bounded DB retry/backoff in the worker, DB readiness endpoint and worker DB health check.
- Additive verification metadata migration for stack outputs and completion timestamp.
- State backend security preflight and post-apply resource verification for the two supported create-only AWS templates.
- CloudFormation sandbox bootstrap template and local AWS SSO → temporary STS role helper.
- Diagnostic and automated tests.

## Downloads and install

Use the incremental patch ZIP and its `PATCH-INSTRUCTIONS-v0.10.0.md` file. Extract over the existing repository root. Preserve `.env` and all database/Keycloak volumes.

AWS account setup is documented in `docs/provisioning/aws-account-bootstrap-v0.10.md`.

## Scope

AWS only, `private_s3_bucket` and `private_ecr_repository` create-only stacks. Azure/GCP, arbitrary Terraform, update/destroy, drift remediation, full deployment workflow, enterprise billing/SSO and production isolation remain future milestones.

## Release status

This is a sandbox engineering release, not production certification. Do not connect critical production customer accounts until the gates in `services/provisioning-service/PRODUCTION_READINESS.md` have passed and independent security review is complete.
