# BYOC v0.23.3 patch instructions

## Scope

Apply this additive patch on top of the v0.23.2 state. It fixes the reported Python test import paths, the entitlements Ruff F841 finding, Terraform formatting and the dashboard `/console/build` route. It also fixes the `.gitignore` exception needed to ensure the route page is actually committed.

## Apply

From the repository root in WSL:

```bash
unzip -o "/mnt/c/users/pawan/Downloads/byoc-v0.23.3-patch.zip" -d .

git diff --check
git status --short
git check-ignore -v web/dashboard/app/console/build/page.tsx
```

The final command should not report the page as ignored. Git should show the route file as a new file.

Stage only the patch files (avoid staging local CI logs, archives, `.env`, `.venv` or database files):

```bash
git add .gitignore \
  .github/workflows/architecture-advisor-service.yml \
  .github/workflows/catalog-service.yml \
  .github/workflows/entitlements-service.yml \
  .github/workflows/github-integration-service.yml \
  .github/workflows/pipeline-service.yml \
  services/entitlements-service/app/db.py \
  services/provisioning-service/app/templates/azure_container_registry.tf \
  services/provisioning-service/app/templates/secure_azure_storage_account.tf \
  services/provisioning-service/tests/test_azure_provisioning.py \
  web/dashboard/app/console/build/page.tsx \
  CHANGELOG.md CHANGELOG-v0.23.3.md \
  BUILD_STATUS.md BUILD_STATUS-v0.23.3.md \
  PATCH-INSTRUCTIONS.md PATCH-INSTRUCTIONS-v0.23.3.md \
  PATCH-FILES-v0.23.3.txt PATCH-MANIFEST-v0.23.3.txt

git diff --cached --check
git commit -m "fix: consolidate v0.23.3 CI and dashboard reliability"
git push origin main
```

## Expected CI behavior

The changed workflow files trigger the corresponding service workflows. The provisioning template change triggers provisioning validation; the dashboard route and workflow changes trigger dashboard lint/build. Container and publish jobs remain dependent on successful test jobs.

Do not bypass `ruff`, `terraform fmt -check`, route/product validation or dependent container jobs. Confirm that the new GitHub Actions run completes all test, container and publish jobs before treating the patch as released.

## Local validation

Run the affected suites using the same import roots as CI. From the repository root:

```bash
PYTHONPATH="services/architecture-advisor-service:packages/platform-common" python -m pytest -q services/architecture-advisor-service/tests packages/platform-common/tests
PYTHONPATH="services/catalog-service" python -m pytest -q services/catalog-service/tests
PYTHONPATH="services/entitlements-service:packages/platform-common" python -m pytest -q services/entitlements-service/tests
PYTHONPATH="services/github-integration-service:packages/platform-common" python -m pytest -q services/github-integration-service/tests
PYTHONPATH="services/pipeline-service:packages/platform-common" python -m pytest -q services/pipeline-service/tests
PYTHONPATH="services/provisioning-service:packages/platform-common" python -m pytest -q services/provisioning-service/tests

cd web/dashboard
npm ci
npm run lint
npm run build
```

The Python test totals and locally available checks are recorded in `BUILD_STATUS-v0.23.3.md`. Re-run Ruff and Terraform formatting in the pinned CI environment; the authoring environment did not contain those CLIs. Full dashboard TypeScript/build validation also requires the npm dependencies to be available.
