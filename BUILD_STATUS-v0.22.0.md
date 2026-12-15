# v0.22.0 build and validation status

## Passed in this environment

### Backend test suites — 280 passed

| Suite | Result |
|---|---:|
| Platform common | 6 passed |
| Catalogue | 4 passed |
| Entitlements | 28 passed |
| Organizations (including new workspace profile tests) | 12 passed |
| Architecture advisor | 32 passed |
| GitHub integration | 24 passed |
| Pipeline | 24 passed |
| Deployment | 23 passed |
| Infrastructure | 43 passed |
| Provisioning | 80 passed |
| Volume persistence scripts | 4 passed |
| **Total** | **280 passed** |

The suites were executed individually with their repository `PYTHONPATH` settings. The aggregate `make test` command was attempted but the execution environment terminated it at the organization target due to its command time limit. Each service suite subsequently completed and passed on its own.

### Dashboard/source checks

- Route and relative-import checker: passed; 22 internal destinations checked and 42 source files scanned.
- Product-surface regression check: passed.
- Same-page fragment links: validated; the homepage Delivery workflow link now resolves to `#delivery-workflow`.
- TypeScript/TSX syntax transpilation: 42 files passed using TypeScript 5.8.3.
- Python compile checks for the changed organization and catalogue modules: passed.
- ZIP integrity and SHA-256: see release archive/checksum.

## Not completed in this environment

- `npm ci` could not complete offline because `undici-types@6.21.0` was not present in the local npm cache (`ENOTCACHED`). Therefore `tsc --noEmit`, the full Next.js production build and browser E2E tests were not run here.
- Docker image build/startup, PostgreSQL integration/migration rehearsal, live Keycloak, real cloud provider API calls, live BuildKit, Stripe test-mode checkout/webhooks and customer agent installation were not run here.
- Ruff was not installed in the execution environment.

Do not interpret the 280 passing backend tests or syntax checks as an end-to-end production certification. Run `make test-release-v022` in the actual installation after `npm ci` and complete the staging acceptance checklist before release promotion.
