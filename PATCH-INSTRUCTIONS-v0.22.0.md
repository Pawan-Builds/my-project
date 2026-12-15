# BYOC v0.22.0 — Installation instructions

This is an incremental overlay for the tested v0.21.0 repository. It does not replace the project and requires no database migration.

## 1. Checkpoint the current installation

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.22.0"
```

Back up the organization database and the normal platform databases according to your existing backup procedure. Do not remove or recreate Postgres, Redis, Keycloak or Terraform state volumes.

## 2. Extract the archive

Extract `byoc-product-surface-completion-patch-v0.22.0.zip` into the existing repository root, preserving the directory structure. Allow files to overwrite their corresponding tracked versions. Do not extract it into `web/dashboard` alone.

## 3. Install frontend dependencies

```bash
cd web/dashboard
npm ci
cd ../..
```

Use the committed `package-lock.json`. Do not use `npm install` to silently update dependency versions during this release upgrade.

## 4. Run the release test gate

```bash
make test-release-v022
```

This runs the full backend service suites, volume-persistence tests, dashboard route checks, product-surface checks, TypeScript type-check and the Next.js production build. It must complete successfully in your repository before promoting the release.

For faster focused checks:

```bash
make test-organizations test-catalog test-volume-persistence
cd web/dashboard
npm run check:routes
npm run check:product
npm run lint
npm run build
```

## 5. Rebuild and restart

```bash
docker compose config --quiet
docker compose build organization-service dashboard
docker compose up -d --force-recreate organization-service dashboard
```

The organization service accepts `PATCH /v1/organizations/{org_id}` for workspace profile edits. No SQL migration is required. Existing workspace IDs, memberships, plan entitlements and selected-workspace preference records remain unchanged.

## 6. Verify in the browser

1. Sign in using the same OIDC identity and confirm the prior workspace is restored.
2. Open Manage → Settings.
3. As owner/admin, change the workspace display name or slug and save.
4. Refresh the browser and confirm the updated profile remains.
5. As developer/viewer, confirm profile controls are disabled and the API rejects direct PATCH attempts.
6. Open the public `/capabilities` page without signing in.
7. Open the home page and click Delivery workflow; it should scroll to the workflow section.
8. Open Operate → Discovery agents and confirm the feature gate matches the infrastructure discovery entitlement.
9. Confirm pipeline runs labelled `SIMULATED` are not reported as successful image builds.

## 7. Safety

- Never run `docker compose down -v` or prune data volumes as part of this upgrade.
- Do not enable mock/simulation pipeline execution in production. Real builds require an isolated mTLS BuildKit service, registry credentials and production KMS.
- Do not enrol customer-side agents with a localhost control-plane URL; use a publicly reachable HTTPS endpoint.
- Do not enable Stripe live mode until products/prices, webhook signatures, HTTPS callbacks, refund/cancellation behavior and entitlement reconciliation are verified.

## Rollback

Restore the committed v0.21.0 application files and rebuild the organization-service/dashboard images. The release adds no database schema and does not rewrite existing organization records, so application rollback does not require a database restore unless you separately changed production data.
