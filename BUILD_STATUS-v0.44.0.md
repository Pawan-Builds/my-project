# Build status — v0.44.0

Baseline: v0.43.0, whose complete release log was supplied by the user and showed the mandatory PostgreSQL 16 gate, dashboard production build, Terraform validation and Docker image builds passing.

## Implemented

- FinOps change-impact endpoint protected by `X-Internal-Service-Key`.
- Owner/admin plan cost review, immutable audit evidence, saved-plan/configuration binding, approval-time recheck and worker-side pre-apply recheck.
- Additive migration 0010, structural validator, and an explicit-target persistent PostgreSQL migration command with post-apply schema verification.
- Dashboard inputs for monthly cost delta, currency, rationale and explicit customer confirmation.

## Validation performed in the build environment

| Check | Result |
|---|---:|
| Full Architecture Advisor service suite | 47 passed |
| Full provisioning service suite | 134 passed, 1 skipped |
| Targeted cost-impact endpoint test | 1 passed |
| Cost-review migration validator and runner regression tests | 11 passed |
| Python compilation | Passed |

The provisioning suite emitted SQLite datetime adapter deprecation warnings; those are not test failures. The one skipped provisioning test is inherited and was not disabled by this patch.

## Target-environment release gate

`make test-release-v044` runs `test-release-v043`, the cost-review tests and migration validator, applies the migration to a disposable PostgreSQL 16 database with `BYOC_PROVISIONING_MIGRATION_MAX=10`, then runs Ruff, compileall and the dashboard lint/build. The persistent migration command itself was not run against customer data. The complete v0.44 release gate has not been run in this isolated environment because Docker, Ruff and the dashboard `node_modules` are unavailable here. Do not mark it fully released until the command exits successfully in the target WSL environment.
