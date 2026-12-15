# v0.18.0 — Compliance Monitoring readiness

## Feature boundary

v0.18.0 adds durable recurring compliance assessments for BYOC-managed Terraform stacks. Each monitor is scoped to one organization and one stack. Owner/admins can create, update, pause and resume schedules. The provisioning worker converts due monitors into queued jobs using deterministic idempotency keys. On-demand assessments remain available to authorized developers and workspace administrators.

For a verified target and a deployed/reconciliation-required/plan-ready stack, a compliance job obtains the target identity and runs the existing Terraform refresh-only drift assessment. It then evaluates metadata-only controls for target verification, provider support, curated template use, lifecycle health, secret-shaped input key names and drift. For stacks that are not in a state suitable for a refresh-only scan, the metadata controls still run and drift status is reported as unavailable/warn. Provider or Terraform errors fail the assessment rather than being reported as a pass.

## Scoring and findings

- Each pass contributes 100 points, each warning 50, and each failure 0; the score is the rounded arithmetic mean.
- `compliant` means no warnings or failures; `attention_required` means warnings and no failures; `non_compliant` means at least one failed control.
- Only failed/warned rule results become persisted findings. Evidence is limited to bounded metadata such as provider, lifecycle status, drift count and suspicious-key count. Input values and Terraform before/after values are not copied to findings.
- Existing open/acknowledged findings for the same stack/rule are resolved after a later assessment no longer reports that rule as a warning/failure. Acknowledgement records review; it does not remediate.

## Scheduled execution behavior

- Interval bounds: 15 to 10,080 minutes (7 days).
- A newly enabled or resumed monitor is due immediately.
- The worker enqueues at most 20 due monitors per `run_once` iteration. Each job/assessment and the monitor's next deadline are persisted in the same database transaction.
- The scheduler advances the next deadline from the current time, avoiding a burst of historical catch-up scans after downtime.
- Pausing a monitor prevents future schedule enqueueing. A job already queued before the pause is not cancelled and may still run.
- If the worker service is stopped, deadlines remain durable in PostgreSQL; scheduling resumes when a worker starts.

## API routes

All routes require the normal verified bearer token, organization membership and the infrastructure-provisioning entitlement for mutation operations.

- `GET /v1/organizations/{org_id}/governance/compliance/rules`
- `GET /v1/organizations/{org_id}/governance/compliance/monitors`
- `POST /v1/organizations/{org_id}/governance/compliance/monitors` — upsert a stack monitor; owner/admin only
- `PUT /v1/organizations/{org_id}/governance/compliance/monitors/{monitor_id}` — update interval or enabled state; owner/admin only
- `POST /v1/organizations/{org_id}/governance/compliance/assessments` — queue an on-demand assessment with `Idempotency-Key`
- `GET /v1/organizations/{org_id}/governance/compliance/assessments`
- `GET /v1/organizations/{org_id}/governance/compliance/assessments/{assessment_id}`
- `POST /v1/organizations/{org_id}/governance/compliance/findings/{finding_id}/acknowledge`
- `GET /v1/organizations/{org_id}/governance/compliance/posture`

## Database

Additive migration: `services/provisioning-service/migrations/0007_compliance_monitoring.sql`.

It adds `provisioning_compliance_monitors`, `provisioning_compliance_assessments`, and `provisioning_compliance_findings`. The migration does not modify previous tables, cloud resources, customer Terraform state, or secrets. Back up the provisioning database before applying.

## Mandatory production gates

1. Apply migration 0007 to a PostgreSQL staging copy and verify rollback/restore from a real backup.
2. Run multi-worker concurrency tests with two or more provisioning-worker replicas; prove `FOR UPDATE SKIP LOCKED`, unique idempotency and scheduler transaction behavior under races.
3. Verify pause/resume, queue backlog, worker downtime, lease expiry and failed provider scans against the production queue/deployment configuration.
4. Run AWS, Azure and GCP refresh-only scans in disposable customer-owned test accounts; confirm backend state locks are released on failure and cancellation.
5. Verify IAM roles used by scheduled assessments are limited to provider read operations plus required state-backend read/lock operations.
6. Review retention and access controls for resource addresses, account metadata, evidence and audit history.
7. Test cross-tenant isolation for monitor, assessment, finding and posture endpoints with real OIDC identities.
8. Run dashboard lint/type-check/build using the repository's locked Node version and package lock.
9. Complete independent security review, dependency/image scans, load testing, alerting/runbooks and disaster-recovery rehearsal.

**Status:** Implemented and service-tested. Not production-certified until the live PostgreSQL, multi-worker, cloud provider, security and recovery gates above pass.
