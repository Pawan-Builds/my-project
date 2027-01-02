# Build status — v0.43.0

Baseline: v0.42.0. The user subsequently supplied the complete `make test-release-v043` output, including a successful disposable PostgreSQL 16 integration run.

## Implemented

- New effective pricing catalogue, all checkout and tax values, catalogue-version metadata, audit quote locking and replay-safe idempotency.
- Updated customer-acceptance pricing contract and dashboard pricing-period label.
- Mandatory PostgreSQL release runner with local Compose temporary database mode and external disposable-URL mode.
- Regression tests and operational/apply documentation.

## Validation recorded from the user's WSL release run

| Check | Result |
|---|---:|
| Entitlements service suite | 45 passed |
| Full scripts test suite | 169 passed |
| Focused acceptance + PostgreSQL runner tests | 26 passed |
| Python `compileall` | Passed |
| Dashboard route validation | Passed |
| Dashboard product-surface validation | Passed |
| Dashboard interactivity validation | Passed |
| Ruff | Passed |
| TypeScript, dashboard lint and Next.js production build | Passed; 37 routes generated |
| Terraform provider template formatting/validation | Passed for AWS, Azure and GCP templates |
| Docker Compose config and build | Passed; all 14 images built |
| Worker sandbox policy | Passed for all four background workers |
| Disposable PostgreSQL 16 provisioning migration gate | Passed; migrations 0001–0009 applied, 1 real integration test passed, temporary database dropped |
| Provisioning security/restore/migration tests | Passed as shown in the supplied log |

The supplied log confirms the real PostgreSQL integration test ran successfully against a disposable PostgreSQL 16 database and that the runner dropped only its temporary database. The provisioning suite also reported one intentional skip and deprecation warnings; no test failures were shown.

## Release decision

The supplied target-environment `make test-release-v043` log is green across the listed release gates. This is release-test evidence, not independent production certification: live customer-account acceptance, penetration testing, operational readiness and legal/customer contract review remain separate launch gates.
