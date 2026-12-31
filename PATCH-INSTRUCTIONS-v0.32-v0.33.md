# BYOC combined v0.32.0 + v0.33.0 implementation patch

This release ZIP contains the changed implementation files directly under their repository paths (including Python service code, the migration, worker/agent code, tests and backup scripts). Extract the ZIP into the existing v0.31 repository root with paths preserved. It is not a replacement project archive and must not be extracted over a different release.

This patch is based on the supplied archive whose filename is `byoc-v029-source.tar.gz` but whose contents include the v0.30.0 and v0.31.0 source, tests and release documentation. Apply it to that exact v0.31 source tree; do not apply it to an older v0.29 checkout.

## 1. Preserve a rollback point

From the project root, create a source backup and a database backup using your existing approved backup process. Keep `.env`, Keycloak state, PostgreSQL volumes and customer-side target agent credentials secure. Do not upload secrets with the source archive.

```bash
git status --short
# Commit/stash any local work before patching.
```

If your extracted source is not a Git working tree, make a separate copy of the full project directory before applying the patch.

## 2. Apply the implementation ZIP

From the existing project root (not inside a newly created nested folder), extract the ZIP:

```bash
unzip -o byoc-v0.32-v0.33-implementation.zip -d .
```

The ZIP preserves the repository paths. Review the changes before continuing:

```bash
git status --short
git diff --stat
```

The ZIP also contains the exact unified patch at `PATCHES/byoc-v0.32-v0.33-implementation.patch` for source-control review or an alternative `git apply` workflow. Do not apply that patch after extracting the direct-file overlay; use one method or the other, not both.

If you prefer the patch workflow instead of extracting the implementation files directly, use:

```bash
unzip -p byoc-v0.32-v0.33-implementation.zip PATCHES/byoc-v0.32-v0.33-implementation.patch > /tmp/byoc-v0.32-v0.33-implementation.patch
git apply --check /tmp/byoc-v0.32-v0.33-implementation.patch
git apply /tmp/byoc-v0.32-v0.33-implementation.patch
```

Review `git diff` or compare the changed files listed in `PATCH-FILES-v0.32-v0.33.txt` before building.

## 3. Validate source and tests

Use the project's virtual environment (do not install packages into Debian's system Python):

```bash
source .venv/bin/activate
ruff check services packages scripts
python -m compileall -q services packages scripts
make test-deployment-recovery-v032
make test-backup-restore-v033
make validate-cilium-egress-v033
make test-release-v033
```

`make test-release-v033` deliberately retains earlier v0.31 and PostgreSQL-backed v0.28 release requirements. It is not safe to set a fake or empty PostgreSQL test URL. Set `BYOC_PROVISIONING_TEST_DATABASE_URL` to a dedicated disposable, migrated PostgreSQL test database. The integration test must execute against that database, not be skipped.

Run the dashboard checks in an environment where dashboard dependencies are installed:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

Run Terraform validation and Docker Compose validation/build on a host that has the pinned Terraform CLI and a working Docker Engine:

```bash
make validate-terraform-v024
make validate-compose-v024
make build-containers-v024
```

## 4. Database migration and service rollout

The deployment service startup migration calls `Base.metadata.create_all()` and creates `deployment_reconciliation_evidence`. If your production deployment uses externally managed migrations, review and apply `services/deployment-service/migrations/0003_reconciliation_evidence.sql` through the normal migration process before starting the new deployment service. Verify:

```bash
curl --fail http://localhost:8007/ready
```

Update the deployment service, preview sweeper and customer-side deployment agent together. The updated agent reports version `0.2.0`. Then inspect logs and a test deployment's `reconciliation_evidence` response before enabling production apply.

## 5. Resolve the Cilium prerequisite from the prior v0.31 cluster apply

The previous deployment log showed that the cluster did not expose `cilium.io/v2`, so `CiliumNetworkPolicy` could not be applied. The regular Kubernetes NetworkPolicy does not provide the Cilium FQDN policy behavior. Do not install Cilium blindly or simply rerun the failing manifest.

Confirm that the cluster is actually using Cilium as its CNI and that the Cilium CRD/API, all scheduled Cilium agents and L7 proxy are ready. Then use the safety-gated helper with the exact cluster context:

```bash
export EXPECTED_KUBE_CONTEXT="$(kubectl config current-context)"
bash scripts/apply_execution_egress_v033.sh
```

Only set that variable after independently checking that the active context is the intended staging/customer cluster. The helper verifies preconditions and applies the existing reviewed Cilium policy; it does not install Cilium. If the cluster uses another CNI, stop and design/validate an equivalent supported egress control rather than treating a standard NetworkPolicy as equivalent.

After applying, run real provider endpoint allow/deny connectivity tests from the isolated execution namespace. API visibility alone does not prove that DNS/FQDN policy is enforced by the data plane.

## 6. Backup/restore operations and launch gate

Follow `docs/operations/v0.32-v0.33-rollout.md` for per-database backup, encrypted restore drill, internal metrics scraping, offsite replication and recovery runbook. Back up every stateful database, including Keycloak's backing database/volume as applicable. Store age private identities separately from backup objects. Configure offsite replication, retention and immutable/object-lock policy independently; the included script does not upload backups.

Do not declare the product production-ready from unit tests alone. Complete PostgreSQL-backed tests, real encrypted backup/restore, Docker builds/runtime, Terraform validation, dashboard production build, live Kubernetes/Cilium enforcement and customer-owned cloud acceptance before enabling production deployment.
