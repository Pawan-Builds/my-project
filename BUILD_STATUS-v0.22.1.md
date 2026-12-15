# BYOC v0.22.1 build and validation status

## Passed in the reconstructed v0.22.0 source tree

### Backend service suites — 279 tests reported passing

| Suite | Result |
|---|---:|
| Platform common | 6 passed |
| Catalogue | 7 passed |
| Entitlements | 28 passed |
| Organizations | 12 passed |
| Architecture advisor | 32 passed |
| GitHub integration | 24 passed |
| Pipeline | 24 passed |
| Deployment | 23 passed |
| Infrastructure | 43 passed |
| Provisioning | 80 passed |
| **Total** | **279 passed** |

The catalog suite was run after replacing the stale catalogue data and passed 7/7. The provisioning suite was also run separately and passed 80/80. The full Make test recipe printed all service-suite pass results, but the execution harness terminated the parent `make` process after the provisioning suite completed; therefore this report does not claim a clean aggregate `make test` exit code from this environment. Re-run the release target in the actual WSL repository and require exit code 0.

### Additional focused tests and checks

- Volume persistence tests: 4 passed.
- Customer acceptance runner unit tests: 8 passed.
- Dashboard route validation: 22 internal destinations checked; passed.
- Product-surface validation: passed, including actual discovery enrollment, infrastructure inventory API reference, Agents-page capability boundary and Clusters redirect.
- TypeScript/TSX syntax transpilation: 43 source files, 0 syntax errors.
- Python compilation: passed for changed Python files.

## Not completed here

- Full `tsc --noEmit` and Next.js production build were not run because this reconstructed workspace does not contain installed dashboard dependencies. Install with `npm ci` from the committed lockfile and run `make test-release-v0221` in the actual repository.
- Docker image build, PostgreSQL integration/restore, browser E2E, live Keycloak, cloud provider credentials, GitHub App/webhook, BuildKit, registry, customer-side agent, and Stripe test-mode workflows were not available here.
- The live customer acceptance runner was not executed against a running customer-like staging environment. Its unit tests passed; operator-run evidence is still required.

Passing unit tests, API route checks or static pages is not evidence that a live customer integration works. See `docs/operations/customer-acceptance-v0.22.1.md`.
