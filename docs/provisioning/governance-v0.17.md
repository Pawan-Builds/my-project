# BYOC Governance & Drift Detection — v0.17.0

## Purpose

v0.17.0 adds workspace-scoped governance policy, provider-aware Terraform drift assessments, findings, acknowledgement, and manual remediation proposals for existing AWS, Azure and Google Cloud managed stacks.

Drift detection is read-only. The worker uses `terraform plan -refresh-only -detailed-exitcode`, followed by `terraform show -json`. The refresh-only plan file exists only in the isolated temporary job workspace and is deleted when the scan completes. BYOC does not run `terraform apply -refresh-only`, so the remote state is not updated by a drift assessment.

Only resource address, resource type, action names, Terraform version metadata and policy findings are persisted. Terraform `before`/`after` values, raw plan JSON and the temporary plan file are not stored in the governance tables.

## Default policy

- `critical_on_destroy_drift`: deleted resources are classified as critical.
- `critical_on_replace_drift`: replacement drift is classified as critical.
- `require_review_for_sensitive_resources`: IAM, network, firewall, key-management, storage and access-control resource drift is classified as high severity.
- `require_acknowledgement_for_drift`: an owner/admin cannot accept a remediation proposal until every finding in its assessment is acknowledged.

Policies are workspace-scoped and versioned. Only owners/admins can change policy. Findings are observations, not proof of malicious activity; out-of-band approved changes may also produce drift.

## API routes

All endpoints require the normal verified OIDC bearer token, organization membership and infrastructure-provisioning entitlement.

- `GET /v1/organizations/{org_id}/governance/policies`
- `PUT /v1/organizations/{org_id}/governance/policies`
- `POST /v1/organizations/{org_id}/governance/drift-scans` with `Idempotency-Key` and `{ "stack_id": "..." }`
- `GET /v1/organizations/{org_id}/governance/assessments`
- `GET /v1/organizations/{org_id}/governance/assessments/{assessment_id}`
- `POST /v1/organizations/{org_id}/governance/findings/{finding_id}/acknowledge`
- `POST /v1/organizations/{org_id}/governance/remediation-proposals` with `Idempotency-Key`
- `GET /v1/organizations/{org_id}/governance/remediation-proposals`
- `POST /v1/organizations/{org_id}/governance/remediation-proposals/{proposal_id}/decision`

A later successful clean assessment resolves previously open/acknowledged findings for the same stack when their resource address is no longer reported as drifted.

## Remediation boundary

A proposal is a human workflow record only. Accepting a proposal does not change a cloud resource, create a Terraform plan, or apply anything. Operators must investigate and correct the cause through the customer's approved change process. Any BYOC-managed change must use a separately generated Terraform plan and the existing exact-hash approval/apply workflow. The current create-only provisioning policy still prevents update, replace and destroy operations.

Automated remediation, continuous scheduled scans, cloud-native policy engines, resource-level exception windows and multi-party approval are not part of v0.17.0.

## Database

Additive migration: `services/provisioning-service/migrations/0006_governance_drift.sql`.

It adds `provisioning_jobs.context_json` and four governance tables. It does not modify cloud resources, Terraform state, existing AWS/Azure/GCP targets, stack definitions or plan artifacts.

## Operator notes

- Drift scans need a verified target, a deployed (or reconciliation-required/plan-ready) stack, valid provider credentials and a reachable customer Terraform backend.
- Provider APIs may be eventually consistent; a one-time scan is a point-in-time observation, not continuous monitoring.
- State locking may briefly serialize concurrent Terraform operations while the refresh-only plan runs.
- A refresh-only plan against missing/unavailable resources can fail. Such an assessment is recorded as failed and should be retried after the provider/backend issue is resolved.
- Never execute arbitrary HCL or change customer resources as part of a governance scan.
