# BYOC v0.22.1 — Installation and customer acceptance

This is an additive maintenance patch for a repository already running v0.22.0. No SQL migration is required.

## 1. Checkpoint

From the repository root:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.22.1"
```

## 2. Extract

Extract `byoc-customer-acceptance-and-catalog-fix-v0.22.1.zip` into the existing repository root and allow the listed files to overwrite their existing versions. Do not extract under `web/dashboard` only.

## 3. Confirm the specific catalogue failure is fixed

```bash
make test-catalog
```

Expected: `7 passed`, including `test_catalog_maturity_never_claims_unqualified_implementation`.

Run the focused new checks:

```bash
make test-customer-acceptance-unit
make test-volume-persistence
cd web/dashboard
npm run check:routes
npm run check:product
cd ../..
```

## 4. Install frontend dependencies and run the full release gate

Use the committed lockfile:

```bash
cd web/dashboard
npm ci
cd ../..

make test-release-v0221
```

`test-release-v0221` delegates to the full `test-release-v022` gate, including all backend services, volume persistence, route/product-surface checks, acceptance-runner unit tests, dashboard type-check and Next.js build. Require exit code zero before promoting.

## 5. Deploy

No database migration is needed. Rebuild the affected dashboard and catalogue service:

```bash
docker compose config --quiet
docker compose build catalog-service dashboard
docker compose up -d --force-recreate catalog-service dashboard
```

Verify:

- `/v1/catalog` contains only `reference` or `limited` maturity values and a capability note on every item;
- `/console/clusters` redirects to `/console/infrastructure`;
- `/console/agents` clearly distinguishes live customer-side discovery from autonomous AI/MCP which is not shipped.

## 6. Run read-only staging preflight

After the stack is up, run:

```bash
make customer-acceptance-preflight
```

By default the script checks local Compose URLs on ports 8001–8009 and the dashboard at port 3000. For staging, set `BYOC_DASHBOARD_URL`, `BYOC_CATALOG_URL`, `BYOC_ADVISOR_URL`, `BYOC_ENTITLEMENTS_URL`, `BYOC_ORGANIZATIONS_URL`, `BYOC_GITHUB_URL`, `BYOC_PIPELINES_URL`, `BYOC_DEPLOYMENTS_URL`, `BYOC_INFRASTRUCTURE_URL` and `BYOC_PROVISIONING_URL` to the deployed service base URLs. Use `--skip-openapi` only where OpenAPI is intentionally disabled; route contract validation is then unverified.

## 7. Run a Free customer acceptance check

Use a dedicated staging Free organization. Never use a production customer token.

```bash
read -rsp "Short-lived OIDC token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
echo
export BYOC_ACCEPTANCE_ORG_ID="org_staging_free_..."
make customer-acceptance-customer
unset BYOC_ACCEPTANCE_TOKEN
```

Core identity, membership, workspace, projects, usage and billing reads must succeed. Premium feature reads may be reported as `GATED` when the Free plan correctly returns 402/403. GATED is not a successful feature execution.

## 8. Run a paid customer acceptance check

Use a separate test organization with a verified Stripe test-mode subscription:

```bash
read -rsp "Short-lived OIDC token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
echo
export BYOC_ACCEPTANCE_ORG_ID="org_staging_paid_..."
make customer-acceptance-paid
unset BYOC_ACCEPTANCE_TOKEN
```

All premium read endpoints in the acceptance list must return HTTP 200, and billing must report a non-Free plan with `active` or `trialing` status.

## 9. Validate real operations

Follow `docs/operations/customer-acceptance-v0.22.1.md` and record each feature as `PASS`, `FAIL`, `BLOCKED_EXTERNAL` or `NOT_SUPPORTED`. Run cloud/provider and BuildKit operations only in disposable staging accounts, repositories, registries and resources. The automated acceptance runner is read-only and does not prove real provisioning, image build/publish, deployment, provider billing reconciliation or Stripe payment lifecycle by itself.

## Rollback

Restore the checkpointed v0.22.0 application files and rebuild catalog/dashboard. No schema migration is introduced by this patch, so database rollback is not required.
