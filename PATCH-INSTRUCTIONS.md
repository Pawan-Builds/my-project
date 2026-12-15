# BYOC incremental release instructions

The current release is **v0.18.0 — Continuous Compliance Monitoring & Security Posture**. Apply it as an additive overlay to your tested v0.17.0 `Startup.v2/startupV2` repository.

Follow [`PATCH-INSTRUCTIONS-v0.18.0.md`](PATCH-INSTRUCTIONS-v0.18.0.md) for backup, migration 0007, test, dashboard build and rollout steps. Review [`PRODUCTION_READINESS-v0.18.0.md`](PRODUCTION_READINESS-v0.18.0.md) before enabling scheduled scans for customer production environments.

Do not replace the project directory, overwrite `.env`, reset PostgreSQL, remove Docker volumes, or delete customer Terraform state. The feature uses read-only Terraform refresh-only drift checks and metadata-only posture controls; it never runs automatic remediation.

Historical release instructions remain in the versioned patch notes.
