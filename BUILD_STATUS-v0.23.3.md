# BYOC v0.23.3 build status

## Source baseline

- Patch base: v0.23.2 (which includes the GHCR lowercase tag correction).
- This is an additive CI/CD and dashboard source-delivery hotfix.
- No database migration is required.

## Failure causes addressed

- Architecture-advisor, catalog, GitHub integration and pipeline tests could not import their respective `app` packages because the service roots were missing from `PYTHONPATH`.
- The entitlements lint step reported Ruff F841 for an unused `plan` assignment. The entitlements workflow also now installs and exposes `packages/platform-common`, which its application imports.
- Provisioning `terraform fmt -check` identified `azure_container_registry.tf` and `secure_azure_storage_account.tf` as not formatted. Their attribute alignment was corrected.
- The provisioning security-default test asserted exact spaces, so it now verifies the same boolean/string assignments independent of HCL formatting.
- Dashboard route validation could not find `/console/build`. The page supplied in the prior patch was hidden by the repository-wide `build/` ignore rule, so it was not included in the pushed commit. This patch adds targeted ignore exceptions and includes the route page.

## Validation performed in the authoring environment

| Check | Result |
|---|---:|
| Architecture advisor + platform-common tests | 38 passed |
| Catalog tests | 7 passed |
| Entitlements tests | 44 passed |
| GitHub integration tests | 20 passed |
| Pipeline tests | 24 passed |
| Provisioning tests | 80 passed |
| **Total affected Python tests** | **213 passed** |
| Dashboard route check | Passed; 22 destinations / 42 source files scanned |
| Dashboard product-surface check | Passed |
| Python compile check | Passed |
| Modified workflow YAML parsing | Passed (5 workflows) |
| Git ignore behavior for dashboard route | Passed; file is not ignored and is tracked in patch |

## Not verified here

- Ruff CLI was unavailable in the authoring environment. The reported F841 assignment was removed, but a fresh Ruff execution must be confirmed in GitHub Actions.
- Terraform CLI 1.10.5 was unavailable. The two files were reformatted to the Terraform attribute-alignment style indicated by the failed `fmt -check` output; the pinned CI formatter must confirm this.
- `npm ci --offline` could not complete because `undici-types@6.21.0` was not cached. The route and product scripts passed, but a fresh TypeScript check and Next.js production build must run in a network-enabled environment.
- No Docker builds or GHCR pushes were run in the authoring environment. Confirm the new hosted run publishes all expected images.

This is a tested CI reliability patch, not a claim that the hosted workflows or production deployment have already passed. Review the new GitHub Actions run before release.
