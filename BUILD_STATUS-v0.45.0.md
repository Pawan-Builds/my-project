# Build status — v0.45.0

Baseline: v0.44.0.

## Implemented

- Added `/console/onboarding` as a workspace navigation item.
- Added live tenant-scoped readiness queries for billing entitlement, cloud targets, provisioning stacks, GitHub installations/repositories, pipeline configurations/runs, infrastructure inventory, FinOps observations/budgets, compliance posture and audit-chain integrity.
- Added token refresh handling, no-store API requests, stale-workspace response fencing and a timestamped JSON export.
- Added dashboard source-contract and Python route-contract tests; added v0.45 target to the cumulative v0.45 release chain.
- Added 2027 commercial/customer plan, product comparison references, pilot outline and production launch checklist.

## Validation performed in the build environment

| Check | Result |
|---|---:|
| Full Architecture Advisor service suite | 47 passed |
| Full provisioning service suite | 134 passed, 1 skipped |
| v0.44 migration/PostgreSQL runner regression + v0.45 route-contract tests | 14 passed |
| Full scripts test suite | 177 passed
| Python compileall | Passed |
| Dashboard route validation | 24 destinations passed; 44 source files scanned |
| Dashboard product validation | Passed |
| Dashboard interactivity validation | Passed |
| Customer onboarding validator | 17 API/auth/read-only contracts passed |

The actual Next.js TypeScript/production build, Ruff, Docker, Terraform and real migration-0010 PostgreSQL execution must be run with the local project environment. The inherited v0.43 log is green, but that does not certify the new releases.
