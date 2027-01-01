# Apply BYOC v0.39.0 — interactive console and diagnostics

## Baseline

Apply on top of the v0.38.0 source tree after v0.36.0, v0.37.0 and v0.38.0 have been applied. Start from a clean Git working tree and keep `.env`, cloud credentials, access tokens and generated exports out of Git.

## Apply

Copy `byoc-v0.39.0-interactive-console.patch` into the repository root, then run:

```bash
git status --short
git apply --check byoc-v0.39.0-interactive-console.patch
git apply byoc-v0.39.0-interactive-console.patch
```

Alternatively, extract `byoc-v0.39.0-interactive-console.zip` from the repository root. Use the patch OR the ZIP, not both.

## Install and verify dashboard dependencies

```bash
cd web/dashboard
npm ci
npm run lint
npm run build
cd ../..
```

The lint command now includes route, product-surface and console-interactivity checks.

## Run tests

```bash
make test-console-ui-v039
make test-release-v038
make test-release-v039
```

The final release target includes the prior release gates. Do not skip them or substitute a source-only pass for a successful dashboard build.

## Test the website

1. Start the full platform using the repository's normal Compose instructions.
2. Open `http://localhost:3000/console/diagnostics` (or the configured public dashboard origin).
3. Run **Run control test**. Change the name, provider dropdown, region, notes and confirmation checkbox, then submit. It must report that all controls responded.
4. Run **Test all 9 services**. Each row reports readiness, HTTP status/message and latency. A browser CORS failure must be checked against the service from the host before concluding the container is unhealthy.
5. Visit the functional routes through the Build, Operate and Manage dropdown menus. Form fields should accept typing and select changes in preview mode.
6. Protected operations must still be rejected by the backend when entitlements or organization roles are missing. A clear 402/403 response is an expected authorization result, not a broken button.

## Expected free-plan behavior

Fields, dropdowns, local option selection and local form validation remain usable. Safe API requests may still require a selected workspace. Creating cloud resources, enabling paid integrations, running builds, deployment and provisioning operations remain subject to verified entitlements and backend role enforcement. No successful operation is simulated by the UI.
