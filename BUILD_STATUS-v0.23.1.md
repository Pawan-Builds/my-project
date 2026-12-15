# BYOC v0.23.1 build status

## Source baseline

- Base release: v0.23.0.
- Source commit supplied for this hotfix: `d7a46937d02af994940201bc903231d334c5b6d3` on `main`.
- The patch is additive and does not contain `.env`, credentials, customer data, database files, Terraform state, Docker volumes or secrets.
- No database migration is required.

## CI failures addressed

The supplied GitHub Actions logs reported:
- 80 Ruff diagnostics across eight services.
- Organization-service test collection failed because `app` was not on `PYTHONPATH`.
- Dashboard route validation failed because `/console/build` had no App Router page.
- Nine downstream container/publish jobs were skipped because their prerequisite test jobs failed.

The source changes address the reported lint locations, add the organization-service import path, and add the missing dashboard route. The lint rules and downstream job dependencies were not weakened.

## Validation performed in this environment

| Suite | Passed |
|---|---:|
| Architecture advisor | 32 |
| Catalog | 7 |
| Deployment | 23 |
| Entitlements | 44 |
| GitHub integration | 20 |
| Infrastructure | 43 |
| Pipeline | 24 |
| Provisioning | 80 |
| Organization + platform-common | 18 |
| **Total** | **291** |

Additional checks:
- Python `compileall` over the repository: passed.
- Dashboard route validation: passed; 22 internal destinations checked and 42 source files scanned.
- The pipeline suite was rerun independently after correcting an intermediate edit and passed 24/24.
- Organization service and shared platform package tests passed 18/18 with the corrected `PYTHONPATH`.

## Checks not completed — required before merge/release

- Ruff was not installed in the authoring environment and package downloads were unavailable. Although the 80 reported diagnostics were addressed in source, a fresh `ruff check` against the complete CI scopes has not been run here. GitHub Actions must confirm this.
- Full dashboard `npm run lint` and `npm run build` were not run. Run them in the normal network-enabled environment.
- Docker Compose validation and all Docker image builds/pushes were not run here.
- Terraform formatting/initialization/validation in provisioning CI was not run here.
- GitHub Actions has not yet been rerun on the resulting patch. The nine downstream container/publish jobs will only run if their prerequisite jobs pass and the workflow event/conditions permit them.

These are source-level corrections with passing targeted Python and route checks, not a claim that the GitHub Actions run is green or that the release is production-certified.
