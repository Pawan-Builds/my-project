# BYOC v0.23.1 installation and verification

**Base version:** v0.23.0. Apply this as an additive overlay to the existing `Startup.v2/startupV2` repository.

## 1. Back up and checkpoint

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.23.1 CI hotfix"
```

Keep your existing `.env`, database volumes, customer Terraform state, credentials and secrets. Do not run `docker compose down -v`, `docker volume prune`, or reset databases.

## 2. Apply the patch

Extract `byoc-v0.23.1-patch.zip` at the repository root, preserving the folder structure. Review the changed-file list in `PATCH-FILES-v0.23.1.txt`.

This patch requires no database migration and no new environment variables.

## 3. Run targeted checks

```bash
python -m compileall -q services packages
node web/dashboard/scripts/check-routes.mjs
```

Run the service tests with the corresponding import paths:

```bash
PYTHONPATH=services/architecture-advisor-service:packages/platform-common python -m pytest -q services/architecture-advisor-service/tests
PYTHONPATH=services/catalog-service python -m pytest -q services/catalog-service/tests
PYTHONPATH=services/deployment-service:packages/platform-common python -m pytest -q services/deployment-service/tests
PYTHONPATH=services/entitlements-service:packages/platform-common python -m pytest -q services/entitlements-service/tests
PYTHONPATH=services/github-integration-service:packages/platform-common python -m pytest -q services/github-integration-service/tests
PYTHONPATH=services/infrastructure-service:packages/platform-common python -m pytest -q services/infrastructure-service/tests
PYTHONPATH=services/pipeline-service:services/github-integration-service:packages/platform-common python -m pytest -q services/pipeline-service/tests
PYTHONPATH=services/provisioning-service:packages/platform-common python -m pytest -q services/provisioning-service/tests
PYTHONPATH=services/organization-service:packages/platform-common python -m pytest -q packages/platform-common/tests services/organization-service/tests
```

Run the same Ruff commands as the GitHub Actions workflows. At minimum, check each workflow's exact scope; do not remove or relax lint rules to make the build pass.

For the dashboard:

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

Then validate Compose and Docker images using the normal CI commands.

## 4. Commit and verify GitHub Actions

```bash
git status --short
git add -A
git commit -m "fix: stabilize v0.23.1 CI and dashboard routes"
git push origin main
```

Confirm all test jobs pass, then confirm the dependent container and publish jobs actually execute and publish the expected image tags. A green lint/test job alone does not prove that images were built or published.

## Safety

The patch changes lint compliance, test import configuration and one dashboard route. It does not change billing, entitlements, payment processing, migrations, cloud provisioning behavior or customer infrastructure. Review `BUILD_STATUS-v0.23.1.md` for the exact validation boundary.
