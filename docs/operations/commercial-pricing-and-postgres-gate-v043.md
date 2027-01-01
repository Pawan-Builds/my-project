# BYOC v0.43.0 — commercial pricing and release PostgreSQL gate

Effective date: 1 January 2027  
Pricing catalogue version: `2027-01-01`

## Commercial catalogue

All amounts are INR platform fees before GST. The annual column is the monthly equivalent when twelve months are prepaid. The monthly column is the charge for one prepaid month and retains the existing 30% uplift.

| Plan | Annual billing, monthly equivalent | Annual taxable total | GST on annual total | Annual payable | Monthly taxable | Monthly GST | Monthly payable |
|---|---:|---:|---:|---:|---:|---:|---:|
| Free | ₹0 | ₹0 | ₹0 | ₹0 | ₹0 | ₹0 | ₹0 |
| Base | ₹35,000 | ₹4,20,000 | ₹75,600 | ₹4,95,600 | ₹45,500 | ₹8,190 | ₹53,690 |
| Professional | ₹95,000 | ₹11,40,000 | ₹2,05,200 | ₹13,45,200 | ₹1,23,500 | ₹22,230 | ₹1,45,730 |
| Enterprise | ₹1,75,000 | ₹21,00,000 | ₹3,78,000 | ₹24,78,000 | ₹2,27,500 | ₹40,950 | ₹2,68,450 |

The default selector remains yearly. Because monthly pricing is 1.30 times the annual monthly equivalent, the mathematically correct yearly saving compared with paying monthly for twelve months is 23.08%. GST remains 18%; the final CGST/SGST or IGST split is calculated from the configured seller identity and customer billing state at checkout.

### Existing orders and customers

- Existing orders, invoices, receipts, bank-transfer references and payment-provider orders retain their stored amounts and tax snapshots.
- No paid customer is silently repriced by this catalogue update. BYOC subscriptions are prepaid and do not auto-renew in the current billing model.
- A retry with the same organization and idempotency key returns the original order and amount. It does not recalculate or replace the original checkout quote using the new catalogue.
- A different request reusing an idempotency key is rejected with HTTP 409, including when two requests race to create an order.
- New checkout orders use the v0.43 catalogue and persist a `checkout_price_locked` audit record with the catalogue version, plan, billing period, rate, taxable amount, tax split and final total.

The server-side catalogue, pricing endpoint, checkout calculation, Razorpay amount, bank-transfer amount, GST display and customer-acceptance contract all use paise as the integer source of truth. The dashboard does not hardcode commercial prices.

## Mandatory PostgreSQL release gate

The existing release chain contains a real PostgreSQL integration test for the provisioning execution-safety migration. It must not be skipped or silently replaced with SQLite.

### Local Compose mode

When `BYOC_PROVISIONING_TEST_DATABASE_URL` is not set, `scripts/run_provisioning_postgres_gate_v043.py`:

1. Starts only the existing Compose `postgres` service (it does not run `down`, remove volumes or reset the application databases).
2. Waits for PostgreSQL readiness and reads the container's configured role credentials without printing them.
3. Creates a uniquely named `byoc_prov_test_<20 hex characters>` database.
4. Applies the ordered provisioning SQL migrations to that new database only.
5. Checks connectivity and PostgreSQL version, then runs the real `test_postgres_execution_safety_v028.py` test.
6. Drops only the generated temporary test database in a `finally` cleanup path.

If setup, migration, connectivity or the integration test fails, the release target fails. Cleanup failure is also reported as a failure; the script does not suppress it.

### CI or externally managed test database mode

When `BYOC_PROVISIONING_TEST_DATABASE_URL` is explicitly supplied, it is treated as the caller-owned, already-migrated disposable PostgreSQL test database. The script rejects non-PostgreSQL URLs and never drops that externally supplied database. Configure the CI service to create and migrate a fresh database for each job. Never point this variable at production or a shared customer database.

### Local prerequisites

- Docker Engine and Docker Compose plugin available to the shell running `make`.
- Compose `postgres` service defined by the repository and a reachable published PostgreSQL port.
- The configured Compose PostgreSQL role must be allowed to create and drop databases (the repository's local Compose role is the expected administrative role).
- Python dependencies from the provisioning service requirements must be installed, including the PostgreSQL driver.

Run `docker compose up -d postgres` before the release gate when not already running. The helper also issues this start command itself.

If the configured host port is occupied, change `POSTGRES_PORT` in the local environment to an unused port, restart only the postgres service with `docker compose up -d postgres`, and rerun the gate. Do not delete the Compose volume to solve a port conflict.

To use an externally provisioned test DB instead, supply a throwaway, migrated PostgreSQL URL for the command invocation only, for example:

```bash
BYOC_PROVISIONING_TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:PORT/DISPOSABLE_DB' make test-provisioning-postgres-v028
```

The URL is not logged by the helper. Avoid placing real credentials into shell history; use a protected CI secret or an environment file with restrictive permissions.

## Validation commands

```bash
source .venv/bin/activate
make test-commercial-pricing-v043
make test-release-v043
```

`test-release-v043` depends on `test-release-v042`, which retains all earlier release gates, including the mandatory PostgreSQL integration test. The v0.43 target adds billing, commercial-catalogue, dashboard and source-quality checks; it does not remove earlier tests.

## Operational release checklist

Before publishing the new prices:

- Confirm Razorpay and bank-transfer configurations independently in the production environment.
- Confirm the seller GST identity and state code are correct; checkout remains disabled when tax identity is incomplete.
- Publish updated pricing terms and notify existing customers according to their contracts; the software does not retroactively change old orders.
- Reconcile any previously created unpaid orders at their locked amounts before asking customers to create new orders.
- Review the `checkout_price_locked` audit records and verify test and production gateway keys are not mixed.
