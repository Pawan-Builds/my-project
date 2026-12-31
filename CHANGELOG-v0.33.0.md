# Changelog — v0.33.0

- Added authenticated Prometheus metrics for deployment, target and preview states, recent agent connectivity and oldest queued/reconciliation operation age.
- Readiness now verifies the database and the required reconciliation-evidence schema.
- Added PostgreSQL custom-format backup tooling with archive-catalogue verification, SHA-256 manifests, restrictive file permissions and optional/required `age` encryption.
- Added restore-test tooling that refuses non-empty target databases, verifies the backup digest, restores in one transaction, checks SQL connectivity and compares restored user-table count with the backup manifest; successful runs emit restore evidence.
- Added Cilium egress apply preflight that checks explicit cluster context, Cilium CRD/API discovery, DaemonSet readiness and L7 proxy status before server-side dry-run and apply.
- Added focused backup/restore and operational control tests; no existing test coverage is removed or weakened.
