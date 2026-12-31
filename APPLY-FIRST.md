# BYOC v0.32.0 + v0.33.0 — implementation ZIP

This is the actual incremental implementation overlay for the supplied v0.31 source tree. The ZIP contains updated source files directly at their repository paths, not just a README or a diff. It changes 25 files, including deployment-service Python code, the customer-side deployment agent, SQL migration, tests, backup/restore scripts, Make targets and rollout documentation.

## Apply safely

1. Make a source-control commit or a separate full project copy. Back up all PostgreSQL databases and preserve `.env`, Keycloak state, named Docker volumes, Terraform state, and customer agent credentials. Never run `docker compose down -v`.
2. Confirm the project is the supplied v0.31 baseline: `test -f BUILD_STATUS-v0.31.0.md` and `grep -q 'test-release-v031' Makefile`.
3. From the project root, extract this ZIP with paths preserved:

   ```bash
   unzip -o byoc-v0.32-v0.33-implementation.zip -d .
   ```

4. Review `git diff --stat` and read `PATCH-INSTRUCTIONS-v0.32-v0.33.md` before restarting services.
5. Run the source checks and release gate in that file. Use the project's `.venv`, not system Python. Do not fake or skip the disposable PostgreSQL integration database.
6. Build and roll out `deployment-service` and `deployment-preview-sweeper`. Rebuild the customer-side agent from `services/deployment-service/Dockerfile.agent` and roll it out to customer targets as agent version `0.2.0`.
7. Confirm `/ready`, run a staging deployment, test reconciliation under agent loss/partial apply, and only enable production after the live cluster/cloud/backup acceptance gates pass.

The ZIP contains `PATCHES/byoc-v0.32-v0.33-implementation.patch` as an alternate review/apply artifact. Do not `git apply` it after extracting the direct-file ZIP, because the same changes would then already be present.

## Validation boundary

In the authoring runner, the new backup/restore tests passed 7/7, the runtime adapter tests passed 8/8 in an isolated run, and the recovery sweeper tests passed 3/3 in an isolated run. Two deployment API recovery tests also returned 2 passed, but the pytest process did not terminate cleanly afterward, so the full deployment-service suite is not claimed as passed. Python compileall, shell syntax and static v0.31 execution-manifest validation passed. Ruff and the aggregate release gate were not verified here. No live PostgreSQL restore, Docker build, Terraform validation, dashboard build, Cilium dataplane test or customer-cloud apply was performed.

This implementation does not certify production readiness. See `PRODUCTION_READINESS-v0.33.0.md` for the remaining external acceptance gates.
