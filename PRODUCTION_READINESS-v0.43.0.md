# Production readiness — v0.43.0

## Scope

Commercial price update, checkout quote immutability and safe mandatory PostgreSQL release-gate provisioning.

## Implemented safeguards

- Integer paise is the source of truth for every published rate and checkout amount.
- GST is calculated server-side; seller/buyer state tax split remains server-side.
- Public plans expose a versioned catalogue. The checkout persists the calculated rate, taxable amount, tax split and total on the order and in an audit event.
- Existing invoices/orders are not rewritten. A repeated idempotency key returns the original quote; a conflicting request is rejected.
- The PostgreSQL runner rejects non-PostgreSQL URLs, uses a random allow-listed database identifier in local mode, only drops the exact database it created, and preserves the Compose volume and all application databases.
- The PostgreSQL integration test remains mandatory; errors do not convert to skips.

## Deployment cautions

- Verify production Razorpay/bank-transfer configuration and seller GST details before enabling checkout.
- Publish the pricing terms and notify existing customers as required by their contracts.
- Keep customer-cloud bills separate from BYOC platform subscription charges.
- Do not point the PostgreSQL test URL at production or a shared database.

## Certification status

The entitlements suite, scripts suite, Python compilation, dashboard static validators and package-integrity checks are run as recorded in `BUILD_STATUS-v0.43.0.md`. The user supplied a complete target-environment `make test-release-v043` run with Ruff, Python checks, service suites, dashboard lint/build, Terraform formatting/validation, all 14 Docker image builds and the mandatory disposable PostgreSQL 16 integration test passing. One existing provisioning test was skipped and deprecation warnings were emitted. This does not replace live customer-account acceptance, independent penetration testing, incident/backup drills or legal/customer contract review; it is not a blanket production certification.
