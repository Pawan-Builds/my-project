# Production readiness — BYOC Platform v0.14.0

v0.14.0 adds FinOps visibility and budgets. Passing the local automated suite is necessary but is not a production certification.

## Capability boundaries

- FinOps operates on imported daily cost observations; it does not directly hold AWS/Azure/GCP billing credentials.
- AWS Cost Explorer export is a customer/operator-run helper using an AWS CLI/Identity Center profile and the `ce:GetCostAndUsage` read permission.
- Azure and GCP normalized reports can be imported, but native billing API ingestion is not implemented in this version.
- Forecasts are simple observed-day run-rate projections, not a prediction of the final invoice. Missing days do not count as zero.
- The app stores budget signals and audit events. Email, SNS and Slack alert delivery are not implemented.
- Optimization recommendations are investigation prompts. No automatic stop, resize, delete, rightsizing or cloud-resource mutation is performed.
- All figures are grouped by currency; no implicit currency conversion occurs.

## Required gates before production customer use

1. Rehearse `make migrate-finops-v014` against a restored copy of a v0.13 `architecture_advisor` database; verify rollback/restore and indexes.
2. Run end-to-end Cost Explorer export from the dedicated customer IAM Identity Center profile, verify the returned STS account ID, `ce:GetCostAndUsage` permission, dates, unit/currency and service totals against AWS billing records.
3. Confirm IAM access is restricted to the customer billing account and the Cost Explorer read action; do not use root access keys or store AWS credentials in BYOC.
4. Test duplicate imports, corrections, concurrent same-day imports, currency changes and line-item reconciliation against PostgreSQL, including transaction rollback on conflict.
5. Verify org membership, roles, feature entitlements and tenant isolation for budgets, observations, line items, signals and audit records.
6. Define data retention/deletion policy for cost observations, tags, budget and audit history; protect database backups and restrict operator access.
7. Validate currency/credits/refunds/tax/discount semantics. Current AWS exporter uses daily `UnblendedCost`; it is not the final payable invoice.
8. Configure alert routing and on-call ownership before relying on budget/anomaly signals for operations.
9. Run full Next.js production build, browser e2e, Docker image build, staging rollout, load/concurrency tests and independent security review.
10. Replace development entitlement defaults with billing-backed plan/feature assignment and enforce customer plan quotas before commercial launch.

## Operational commands

- Apply migration: `make migrate-finops-v014`
- FinOps tests: `make test-finops`
- Full backend regression: `make test`
- AWS export: `python scripts/export-aws-cost-explorer.py --profile byoc-admin --days 30 --output byoc-aws-daily-spend.json`

See `PATCH-INSTRUCTIONS-v0.14.0.md` and `docs/pricing/finops-v0.14.md`.

---

# Production readiness — BYOC platform v0.11.0

The v0.11.0 incremental delivery-mode implementation is **not production-certified**. Passing local automated tests and a successful disposable AWS run do not replace the release gates below.

## Capability boundaries

- Read-only multi-cloud inventory and the v0.8 customer-controlled AWS adoption workflow are separate capabilities.
- Managed provisioning in v0.9/v0.10 remains limited to two fixed AWS create-only templates.
- v0.11 adds customer-owned source export and customer-owned GitHub PR execution. The platform does not execute Terraform in those two modes.
- The supported templates remain `private_s3_bucket` and `private_ecr_repository`; Azure/GCP provisioning, arbitrary HCL, resource updates/deletes, drift remediation, Kubernetes provisioning and customer app runtime deployment are not included in this release.

## Mandatory launch gates

1. Live AWS sandbox validation for S3 and ECR templates, state locking, IAM denial boundaries, target account verification and revocation during queued/in-flight jobs.
2. Live GitHub App permission update and installation verification with only Metadata read, Contents read/write and Pull requests read/write; verify repository allowlisting and PR creation in the selected repo only.
3. Real customer AWS GitHub OIDC plan/apply roles with exact `aud`/`sub` conditions, least-privilege resource permissions, state-bucket scope and `.tflock` access.
4. Execute generated GitHub PR plan/apply workflows on GitHub-hosted runners; verify plan-only behavior, merged PR requirement, same commit SHA, artifact digest, environment approval and exact saved-plan apply.
5. Validate that state and saved plans are encrypted, isolated, locked and audited; callback credentials and customer delivery metadata are tenant-isolated and retained/deleted under policy.
6. Rehearse all additive migrations from a real backup, test restore, KMS key recovery/rotation and database-at-rest encryption.
7. Run cross-tenant authorization, API abuse, idempotency/concurrency, stale callback, worker crash, partial apply, queue replay and provider throttle tests.
8. Provision isolated Terraform execution sandboxes with quotas, restricted egress, short-lived credentials, workload identity and worker fencing. Do not expose control-plane databases, secret stores or metadata endpoints to customer code.
9. Enable production ingress with TLS, WAF, rate limits, service identity/mTLS or equivalent, secret management, log redaction, retention and deletion controls.
10. Complete metrics, traces, alerts, SLOs, incident/on-call ownership, backup/restore drills, customer status communication and escalation runbooks.
11. Replace development entitlement overrides with verified billing-backed entitlements, signed webhook verification, idempotent ledger and reconciliation.
12. Complete customer terms, privacy policy/DPA, cloud bill separation, consent/authorization wording, support boundaries and independent penetration/security review.

## Required v0.11 rollout settings

- Run `make migrate-provisioning-v011` after a backup rehearsal.
- Production must use `APP_ENV=production` and `PROVISIONING_AUTO_CREATE_SCHEMA=false`.
- Update the GitHub App installation after changing the specific repository permissions.
- Never use root credentials or long-lived AWS access keys in the BYOC platform, repository secrets or GitHub workflows.
- Source export and creating a GitHub PR do not create resources; apply is a separate customer-approved workflow.

See `PATCH-INSTRUCTIONS-v0.11.0.md` and `services/provisioning-service/PRODUCTION_READINESS.md` for deployment-specific runbooks.

---

# Current production-readiness assessment

Use `PRODUCTION_READINESS-v0.25.0.md` and `docs/releases/product-capability-matrix-v0.25.0.md` as the current assessment. Earlier version sections below are historical and do not supersede the v0.25.0 capability boundaries and required staging/customer acceptance gates.

## v0.26.0 worker hardening status

The four Compose background workers have a defense-in-depth baseline: non-root identity, read-only root filesystem, no Linux capabilities, no-new-privileges, PID/CPU/memory limits, ephemeral secure tmpfs and read-only runtime secret/certificate mounts. The Compose smoke checks the actual running container settings. This does not constitute hostile-code isolation or a production certification. Per-job VM/microVM or reviewed equivalent isolation, network egress controls, workload identity, restore testing and independent security review remain launch gates. See `PRODUCTION_READINESS-v0.26.0.md`.

## v0.27.0 AWS target and state-backend assurance

The latest release hardens the AWS cross-account target verification and S3 state backend checks. See `PRODUCTION_READINESS-v0.27.0.md` and `docs/provisioning/aws-staging-acceptance-v0.27.0.md`. This remains a staging-assurance release, not a production certification; a live disposable-account AssumeRole/plan/approval/apply/lock/revocation/cleanup exercise is required before enabling a customer pilot.

## v0.28.0 durable provisioning execution

v0.28.0 adds PostgreSQL per-stack operation serialization and worker lease fencing. It is suitable for controlled staging only after migration 0009 has been applied and the hosted PostgreSQL 16 integration gate has passed. It does not provide hostile-code VM isolation, exactly-once provider side effects, or disaster-recovery certification. Review `PRODUCTION_READINESS-v0.28.0.md` and `docs/provisioning/durable-execution-v0.28.0.md` before enabling provisioning for a pilot.

## v0.44.0 — FinOps-aware approval

See `PRODUCTION_READINESS-v0.44.0.md`. The new saved-plan review is bound to the exact Terraform plan and configuration and is checked at API approval and worker apply. This feature is not a provider quote and must be staged with real imported spend, budget and customer-account data before production use.

## v0.45.0 — Customer launch readiness

See `PRODUCTION_READINESS-v0.45.0.md` and `docs/releases/product-capability-matrix-v0.45.0.md`. The workspace checklist reads live tenant-scoped APIs and exports point-in-time evidence; it is not a compliance certificate. The overall platform remains subject to the customer/provider, security, backup/restore, commercial/legal and operational gates in the current capability matrix.
