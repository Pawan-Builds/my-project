# BYOC v0.20.0

Usage metering, monthly advisory quotas, authenticated workspace usage visibility and an append-only usage ledger. See `PATCH-INSTRUCTIONS-v0.20.0.md` for installation and `PRODUCTION_READINESS-v0.20.0.md` for required staging gates.

This release does not process payments or enforce hard quotas across all workloads. Do not treat the usage ledger as chargeable until service producers are instrumented with durable event reporting and product quotas are approved.
