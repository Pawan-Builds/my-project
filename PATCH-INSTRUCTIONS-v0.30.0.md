# Apply BYOC v0.30.0

Base release: v0.29.0. No database migration.

1. Confirm the v0.29 full release gate passed, including the PostgreSQL lease/fencing test.
2. Create a feature branch and run `git apply --check byoc-v0.30.0-kubernetes-execution.patch` before applying the patch.
3. Install the Kubernetes execution namespace/RBAC/quota foundation in a dedicated staging cluster. Customize the PVC and RuntimeClass examples; do not apply placeholders unchanged.
4. Use a digest-pinned execution image. Configure the worker for `APP_ENV=staging`, `PROVISIONING_EXECUTION_BACKEND=kubernetes`, and `PROVISIONING_EXECUTION_EGRESS_POLICY=deny_all`.
5. Run `make test-provisioning-isolated-runtime-v030`, then `make test-release-v030` with a migrated disposable PostgreSQL test database configured as required by v0.28.
6. Build/deploy the provisioning API and worker using the normal release process. Inspect actual Pod security context, RuntimeClass, token mounts, PVC subPath, RBAC and credential Secret owner reference.
7. Perform offline and fault-injection acceptance in staging. Do not use this release for customer cloud applies and do not set the worker to production; startup intentionally rejects that mode until v0.31 is installed.

The ZIP is an overlay. The Git patch is preferred because it preserves file modes. Do not force-apply on conflicts. Do not add secrets, state, `.env`, customer data or cloud credentials to Git.
