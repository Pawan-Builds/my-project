# v0.17.0 — Governance & Drift Detection readiness

## Implemented in this release

- Multi-provider Terraform refresh-only scans for AWS, Azure and GCP managed stacks.
- Refresh-only plan execution accepts Terraform's detailed exit codes 0 (no drift) and 2 (drift); other codes fail the assessment.
- Isolated temporary workspaces with cleanup in normal completion/failure paths.
- Only resource address/type/action metadata and version metadata are persisted. Terraform before/after values, raw JSON and temporary plan binaries are not stored in governance records.
- Workspace-scoped versioned policy, tenant-scoped assessments/findings, audit events and idempotent scan jobs.
- Severity classification for destroy, replacement, sensitive-resource and ordinary drift.
- Finding acknowledgement, later clean-scan resolution, and manual remediation proposal workflow.
- Owner/admin acknowledgement gate before accepting a remediation proposal.
- No automated cloud writes or automatic Terraform apply from governance endpoints.

## Automated validation performed in the reconstruction environment

- Provisioning service tests: 62 passed, including 6 governance tests and the existing AWS/Azure/GCP tests.
- All backend service suites were run individually: 220 passed (shared auth 6, catalog 3, entitlements 3, organizations 5, Architecture Advisor/FinOps 32, GitHub 23, pipeline 22, deployment 22, infrastructure 42, provisioning 62).
- Python compilation passed for changed provisioning code.
- Governance page and navigation TSX syntax transpilation passed.
- Docker Compose and GitHub Actions YAML parsing passed.
- v0.17 migration structure and migration shell syntax checks passed.

The all-in-one `make test` command was terminated by the tool time limit after the pipeline suite output; pipeline, deployment and infrastructure suites were then run individually and passed. All suite counts above represent successful individual service-suite runs, not one uninterrupted make target.

## Not validated here

- Docker image build and Compose startup; Docker is unavailable in the authoring environment.
- Full Next.js lint/build; dashboard node_modules are not installed in the authoring environment. TSX syntax transpilation was performed, but this is not a type-check or production build.
- Terraform CLI execution and real AWS/Azure/GCP provider refresh-only operations; Terraform and cloud credentials are unavailable in this environment.
- Real state backend lock-contention/recovery testing for S3, Azure Blob and GCS.
- Load, concurrency, penetration, cross-tenant security and disaster-recovery tests.

## Mandatory gates before production customer use

1. Apply migration 0006 to a production-like copy and verify database backup/restore.
2. Execute drift scans in isolated AWS, Azure and GCP sandbox accounts for all six supported BYOC templates.
3. Verify Terraform refresh-only behavior does not persist state changes and that remote state locking is released on timeout and cancellation.
4. Confirm cloud permissions are read-only for drift assessment beyond the required state backend read/lock calls; verify no resource write APIs are called.
5. Test large stacks, provider throttling, expired credentials, partial provider failures and worker lease expiry.
6. Review metadata retention and finding deletion policy; resource names/addresses may still be customer-sensitive operational data.
7. Independently test tenant isolation across assessments, policies, findings, proposals and audit logs.
8. Verify owner/admin policy changes and proposal acknowledgement gate under concurrent requests.
9. Confirm alert routing, runbooks and customer communication for detected critical/high findings.

**Status:** Implemented and unit-tested feature milestone. Not production-certified until live provider, infrastructure, security and recovery gates pass.
