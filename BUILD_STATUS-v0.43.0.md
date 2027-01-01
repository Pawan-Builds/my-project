# Build status — v0.43.0

Baseline: v0.42.0 (user-reported full chain passed through Terraform, Docker image build, dashboard production build and all service suites; its final mandatory PostgreSQL gate stopped because `BYOC_PROVISIONING_TEST_DATABASE_URL` was missing).

## Implemented

- New effective pricing catalogue, all checkout and tax values, catalogue-version metadata, audit quote locking and replay-safe idempotency.
- Updated customer-acceptance pricing contract and dashboard pricing-period label.
- Mandatory PostgreSQL release runner with local Compose temporary database mode and external disposable-URL mode.
- Regression tests and operational/apply documentation.

## Validation run in the isolated build environment

| Check | Result |
|---|---:|
| Entitlements service suite | 45 passed |
| Full scripts test suite | 169 passed |
| Focused acceptance + PostgreSQL runner tests | 26 passed |
| Python `compileall` | Passed |
| Dashboard route validation | Passed |
| Dashboard product-surface validation | Passed |
| Dashboard interactivity validation | Passed |
| Make release target dry-run | Passed; v0.42 mandatory PostgreSQL gate remains in the v0.43 dependency chain |
| Ruff | Not run: Ruff executable unavailable in this build environment |
| TypeScript/lint + Next.js production build | Not run: dashboard `node_modules` not present in this build environment |
| Docker Compose PostgreSQL setup and real PostgreSQL integration test | Not run: Docker executable unavailable in this build environment |

The focused PostgreSQL gate unit tests pass. They do not replace the real PostgreSQL integration test. The local release environment must run `make test-release-v043` with Docker Compose available; the PostgreSQL gate is mandatory and fails closed if its setup or real integration test fails.

## Release decision

Source changes and unit/integration-independent regressions are validated. Full production release certification is pending the target environment's Ruff, dashboard build, Docker/Compose and real PostgreSQL release gate. Do not label the complete v0.43 release as fully green until `make test-release-v043` exits successfully in that environment.
