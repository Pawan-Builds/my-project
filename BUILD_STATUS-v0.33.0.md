# BYOC build status — v0.33.0

## Scope

Authenticated internal service metrics, PostgreSQL backup/restore evidence and a safe Cilium FQDN policy preflight.

## Implementation included

- `/internal/metrics` requires the configured `X-Internal-Service-Key` and exports bounded deployment/target/agent metrics without tenant/user labels.
- PostgreSQL custom-format backup verifies the archive catalogue with `pg_restore --list`, counts user tables, computes SHA-256 and writes a restrictive manifest.
- Optional `age` encryption is fail-closed when required; temporary plaintext is removed after encryption.
- Restore testing verifies manifest/checksum, refuses non-empty targets, restores in one transaction without `--clean`, checks SQL access/table count and writes restore evidence.
- Cilium policy application requires an explicit expected Kubernetes context, the Cilium CRD and `cilium.io/v2` API discovery, a ready Cilium DaemonSet, and an enabled L7 proxy. It does not bootstrap or install Cilium.

## Validation performed in this authoring environment

- Backup/restore script unit tests: **7 passed**.
- `bash -n scripts/apply_execution_egress_v033.sh`: passed.
- Static v0.31 execution manifest validator: passed.
- Python compileall for changed Python modules: passed.
- Ruff is unavailable in this runner. The full legacy scripts suite and aggregate `make test-release-v033` have not been completed here.

## Operator acceptance still required

No live PostgreSQL server, age binary/key pair, Cilium cluster, offsite backup destination or Prometheus scraper was available. Run an encrypted backup and restore drill against a dedicated empty test database; replicate backups to a separate failure domain; configure retention/object-lock and secret-managed age identities; and complete provider endpoint allow/deny tests. API-visible Cilium policy is not proof of data-plane enforcement. Unit tests are not evidence of these live controls.
