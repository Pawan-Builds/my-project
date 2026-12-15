# BYOC Compliance Monitoring — v0.18.0

## Overview

v0.18.0 adds continuous compliance monitoring for managed BYOC stacks across the currently supported AWS, Azure and Google Cloud Terraform templates. A monitor is unique per organization/stack and runs on a configurable interval from 15 minutes to 7 days. Its first assessment is due immediately after enablement or resume.

The provisioning worker schedules due monitors as durable `compliance_scan` jobs. A scheduled job runs the existing Terraform refresh-only drift assessment when the target is verified and the stack is in an eligible lifecycle state, then evaluates a small fixed rule catalogue. On-demand assessments use the same worker path.

## Built-in controls

| Rule | Control | Signal |
|---|---|---|
| BYOC-IDENTITY-001 | Verified cloud identity | Target status |
| BYOC-PLATFORM-001 | Supported cloud provider | AWS/Azure/GCP provider adapter |
| BYOC-IAC-001 | Approved infrastructure template | Curated v0.18 template allowlist |
| BYOC-LIFECYCLE-001 | Healthy deployment lifecycle | Stack deployment/reconciliation state |
| BYOC-SECRETS-001 | No secret-shaped input fields | Input key names only; values are not inspected or returned |
| BYOC-DRIFT-001 | Terraform drift posture | Refresh-only drift result |

These rules only assess the BYOC-managed stack/control-plane scope. This feature is not a full cloud inventory scanner, CSPM replacement, policy-as-code engine, or regulatory certification. It does not assert CIS, SOC 2, ISO 27001 or PCI compliance.

## Score interpretation

Each passing check contributes 100 points, each warning 50 points and each failure 0 points. The published score is the rounded mean of the six checks. `compliant` indicates all checks passed, `attention_required` indicates warnings without failures, and `non_compliant` indicates one or more failures.

A completed assessment persists failed and warned controls as findings. A later passing assessment resolves the same rule's open/acknowledged findings for the stack. Acknowledgement only records that a person reviewed the finding.

## Safety boundary

The worker uses `terraform plan -refresh-only -detailed-exitcode` through the existing drift executor. It does not run `terraform apply`, mutate cloud resources, update Terraform remote state, or automatically remediate findings. A paused monitor can still have one previously queued job complete. No sensitive input values or Terraform before/after values are copied into compliance evidence.

## Operations

1. Apply migration 0007 after backing up the provisioning database.
2. Deploy the updated API, dashboard and provisioning worker.
3. Verify `/health` and `/ready` report service version `0.18.0`.
4. Open `/console/compliance` and select a managed stack.
5. Run an on-demand assessment or enable a schedule. A new monitor's first scan is due immediately.
6. Review score, assessment detail and findings; acknowledge findings only after investigation.
7. Pause schedules during planned maintenance if required; already queued jobs are not cancelled.

The worker queues at most 20 due monitors per polling iteration. If a worker is offline, due monitor rows remain in PostgreSQL and are considered after a worker resumes. See `PRODUCTION_READINESS-v0.18.0.md` for production gates.
