# BYOC v0.40.0 build status — FinOps signal lifecycle

## Scope

- Corrected the two v0.39 test failures by freezing the FinOps reporting date in regression tests. This preserves the production rule that monthly spend excludes prior-month observations.
- Added an injectable reporting-date provider used by FinOps routes, allowing deterministic period tests without changing the default runtime clock.
- Added budget signal refresh, stale-signal resolution and automatic reopening when a condition is triggered again.
- Preserved acknowledgement while a signal remains active, but reset acknowledgement when a resolved signal is reopened.
- Added savepoint-protected signal insertions to isolate fingerprint uniqueness races from spend-ledger transactions.
- Updated signal filtering and the console status label to support `resolved`.

## Validation

Run `make test-finops-signal-lifecycle-v040` for the targeted service tests and `make test-release-v040` for the full inherited release gate plus v0.40 checks.

## Release boundary

This patch does not claim live AWS/Azure/GCP billing acceptance, a production database concurrency test, a live browser deployment, or production rollout. Validate those in the customer's staging environment before enabling the workflow.
