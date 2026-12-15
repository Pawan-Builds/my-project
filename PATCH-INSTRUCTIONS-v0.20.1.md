# BYOC v0.20.1 — Dashboard navigation and route hotfix

This is a dashboard source overlay for a repository already upgraded through v0.20.0. It includes the complete `web/dashboard` source tree so all existing pages and the corrected route definitions are deployed together. It does not replace backend services, databases, Terraform state, secrets or customer data.

## 1. Checkpoint

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before dashboard route hotfix v0.20.1"
```

## 2. Extract at the repository root

```bash
unzip -o byoc-dashboard-navigation-route-hotfix-v0.20.1.zip -d .
```

The archive overlays `web/dashboard/**` and adds this release's documentation. Do not extract it inside `web/dashboard`; extract it at the project root.

## 3. Validate and build the dashboard

```bash
cd web/dashboard
npm install
npm run check:routes
npm run lint
npm run build
cd ../..
```

`npm run check:routes` validates literal internal route destinations, public anchor IDs, relative imports, route aliases and use of Next.js links for internal console routes.

## 4. Rebuild the running dashboard image without cache

```bash
docker compose config --quiet
docker compose build --no-cache dashboard
docker compose up -d --force-recreate dashboard
docker compose logs --tail=150 dashboard
```

The no-cache rebuild is important: it prevents an older dashboard image from continuing to serve missing route files.

## 5. Verify every direct route

```bash
for path in \
  console/workspace console/build console/operate console/manage \
  console/overview console/clusters console/architectures \
  console/integrations console/pipelines console/deployments \
  console/infrastructure console/provisioning console/governance \
  console/compliance console/finops console/agents \
  console/audit-logs console/billing console/settings \
  console/workspaces console/operations console/administration \
  console/usage console/costs console/security console/audit \
  console/drift console/architecture console/deploy console/pipeline
 do
  code=$(curl -sS -o /dev/null -w '%{http_code}' "http://localhost:3000/$path") || exit 1
  printf '%-30s %s\n' "/$path" "$code"
  test "$code" = "200" || exit 1
done
```

These HTTP checks test that the Next.js app serves the route. Sign-in, organization membership and each page's API workflow must also be checked in a browser with the appropriate user role.

## Rollback

The hotfix has no schema migration. Revert the checkpoint commit or restore the dashboard source backup, then rebuild and recreate the dashboard container. Do not roll back backend database migrations as part of this frontend hotfix.
