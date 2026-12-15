# BYOC v0.23.0 build status

## Validation performed

All backend service suites were run individually with the repository's `packages/platform-common` path configured:

| Suite | Passed |
|---|---:|
| Platform common | 6 |
| Catalogue | 7 |
| Entitlements (billing, metering and legacy entitlement tests) | 44 |
| Organization | 12 |
| Architecture advisor | 32 |
| GitHub integration | 24 |
| Pipeline | 24 |
| Deployment | 23 |
| Infrastructure | 43 |
| Provisioning | 80 |
| **Backend service tests** | **295** |

Additional script suites:

| Suite | Passed |
|---|---:|
| Volume persistence | 4 |
| Customer acceptance runner | 10 |
| Billing reconciliation CLI | 11 |
| **Additional script tests** | **25** |

**Total individually executed Python tests: 320 passed.** The focused billing/meters/entitlement/acceptance/CLI invocation also completed with 65 passing tests (overlapping the suite totals above).

Other checks:

- Dashboard route audit: 22 internal destinations passed.
- Dashboard product-surface contract: passed, including four plans, INR amounts, GST and Razorpay/NEFT/RTGS copy.
- TypeScript/TSX syntax transpilation: 42 files passed.
- Python `compileall`: passed.
- Bash syntax for both v0.23 migration scripts: passed.
- ZIP archive integrity: passed (`unzip -t` reports no compressed-data errors).
- SHA-256 generated for the exact release archive.

## Checks not completed in this environment

- The aggregate `make test`/`make test-release-v023` command did not complete within the execution limit. Every backend service suite and the additional script suites listed above were subsequently run individually and passed.
- Full Next.js `npm run lint` and `npm run build` were not completed in this environment because the reconstructed worktree does not contain installed dashboard dependencies. Run `npm ci`, `npm run lint` and `npm run build` in your normal WSL project environment.
- Docker Compose validation/build/start and execution of the PostgreSQL migrations were not possible because Docker/PostgreSQL are unavailable in this environment.
- Razorpay API requests were mocked in automated tests. No real Razorpay Test Mode payment/webhook or actual NEFT/RTGS bank credit was performed.

These results describe the checks actually run. They do not constitute independent production certification or a live-payment acceptance result.
