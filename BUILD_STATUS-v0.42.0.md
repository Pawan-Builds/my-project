# BYOC v0.42.0 build status — FinOps cost allocation and showback

## Implemented

- Added authenticated, organization-scoped `GET /v1/finops/allocations`.
- Added service, account, region and exact resource-tag grouping.
- Preserved separation by provider and currency and retained negative credit values.
- Added actual observation total vs allocated line-item reconciliation per currency.
- Added explicit `(untagged)` groups; no tag inference or silent allocation.
- Added a configurable, hard-failing line-item limit (`FINOPS_ALLOCATION_MAX_LINE_ITEMS`, default 50000; clamped 1–100000).
- Added date, group and tag-key validation; bounded incoming tag key/value lengths and rejected control characters.
- Bounded display labels for oversized legacy tag values with a deterministic hash suffix.
- Added no-store response headers and `spend.allocation_reported` audit evidence without raw tag values.
- Added interactive showback controls to the FinOps console.
- Added source-contract validation for the new FinOps UI action.
- No schema migration or provider credential is required; no cloud resource is mutated.

## Validation performed in the build environment

- `services/architecture-advisor-service/tests`: **46 passed**.
- FinOps API tests (included above): **26 passed**.
- Dashboard route validation: passed (23 internal destinations checked).
- Dashboard product-surface validation: passed.
- Dashboard interactivity validation: passed, including the new allocation action contract.
- Python bytecode compilation: passed.
- ZIP integrity and SHA-256 verification: performed when packaging.

## Validation not performed here

The isolated build environment did not contain Ruff, Terraform, Docker, or the dashboard node_modules cache, and network access prevented installing missing packages. Therefore the changed-file Ruff invocation, TypeScript production compile, full inherited `make test-release-v042` (including Next production build/Terraform/Docker), and live database/browser/provider acceptance were not run here. Your v0.41 log shows those full release prerequisites passed on your machine before this incremental change; run `make test-release-v042` after applying this patch to validate the combined checkout. Do not treat the v0.41 success log as a v0.42 release result.

## Release status

Feature implementation and local API regression tests passed. Full v0.42 release acceptance remains pending the target environment's inherited release gate and live acceptance. No claim of production certification is made until those checks pass.
