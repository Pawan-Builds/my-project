# Apply BYOC v0.43.0

This is an incremental source overlay for the v0.42.0 baseline. It is not a full repository replacement.

## What changes

- Publishes the new INR price catalogue effective 1 January 2027: Free ₹0; Base ₹35,000/yearly monthly equivalent; Professional ₹95,000; Enterprise ₹1,75,000.
- Retains the existing 30% monthly uplift, 18% GST, yearly default, Razorpay/NEFT-RTGS billing availability and non-auto-renewing prepaid terms.
- Keeps existing order amounts locked; adds a catalogue-versioned `checkout_price_locked` audit event and safe idempotent checkout replay.
- Replaces the v0.42 release's missing-URL-only PostgreSQL guard with a mandatory PostgreSQL runner. Local runs provision a uniquely named temporary DB from the repository's Compose postgres service, run the real integration test, and drop only that DB.
- Adds pricing and PostgreSQL gate regression tests and product operations documentation.

## Apply

From the repository root, back up/commit your current working tree, then extract this ZIP without changing directory structure:

```bash
unzip -o byoc-v0.43.0-commercial-pricing-postgres-gate.zip -d .
```

Check the archive checksum against `byoc-v0.43.0-commercial-pricing-postgres-gate.zip.sha256` (the checksum file is included in the release download separately).

## Validate

```bash
source .venv/bin/activate
make test-commercial-pricing-v043
make test-release-v043
```

`make test-release-v043` runs the complete inherited v0.42 release chain plus v0.43 validation. If `BYOC_PROVISIONING_TEST_DATABASE_URL` is unset, the mandatory PostgreSQL check uses the local Compose `postgres` service and a temporary database. It never uses SQLite for that release gate.

For local automatic PostgreSQL setup, Docker Compose and a reachable mapped `POSTGRES_PORT` are required. For CI, set `BYOC_PROVISIONING_TEST_DATABASE_URL` to a fresh, migrated, disposable PostgreSQL database. Do not point it at production or a shared database.

## Important billing behavior

Previously created orders and invoices are not rewritten. Existing idempotency keys continue to return the original order and price. New checkout orders use the v0.43 catalogue. Notify existing customers of price changes according to their agreements before applying them to commercial operations.

## Rollback

Revert the v0.43 overlay in source control and deploy the previous application release. Do not edit or delete billing orders, invoices, audit rows, payment-provider orders or customer data to roll back application code. A v0.43-created order remains stored with its original server-calculated amount and audit evidence.
