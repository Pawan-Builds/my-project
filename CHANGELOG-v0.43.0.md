# Changelog — v0.43.0

Release date: 1 January 2027

## Changed

- Updated published INR plan pricing: Base ₹35,000, Professional ₹95,000 and Enterprise ₹1,75,000 on the annual monthly-equivalent display; Free remains ₹0.
- Retained the existing 30% monthly uplift, 18% GST, annual prepayment, yearly default and no-auto-renew terms.
- Versioned the pricing catalogue as `2027-01-01` and exposed that version in the public plans payload and checkout-price audit evidence.
- Changed idempotent checkout replay to use the original persisted quote, not the current catalogue. Conflicting requests with a reused idempotency key return HTTP 409.
- Clarified that the pricing card amount is a per-month equivalent for the selected billing period.
- Replaced the missing PostgreSQL test URL hard-stop with a mandatory runner that uses either a caller-provided disposable PostgreSQL URL or an isolated temporary DB created from local Compose PostgreSQL.

## Added

- Full pricing/GST calculation assertions for all four plans.
- Checkout quote-lock and catalogue-change idempotency tests.
- PostgreSQL gate unit tests for generated database identifiers, port parsing, URL credential encoding, migration ordering and fail-safe cleanup.
- Operational instructions covering PostgreSQL release testing, price publication, existing order handling and rollback.

## Compatibility and data safety

- No database schema migration is required for billing; quote evidence uses the existing billing payment audit table.
- Existing orders and invoices remain unchanged.
- The PostgreSQL gate does not delete Compose volumes or application databases. It drops only the uniquely generated test database that it created itself. Externally supplied test databases are never dropped by the helper.
