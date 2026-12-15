# BYOC v0.23.1 changelog

## v0.23.1 — CI/CD reliability hotfix

- Corrected 80 Ruff findings reported across architecture-advisor, catalog, deployment, entitlements, GitHub integration, infrastructure, pipeline and provisioning services without disabling lint rules.
- Fixed organization-service test collection by setting the service and shared-package import paths in its GitHub Actions test step.
- Added the missing `/console/build` App Router landing page using the existing `ConsoleSectionPage` component.
- Preserved downstream container/publish job dependencies; skipped jobs are expected to run only after their test jobs pass.
- No database migration, billing behavior change, customer-data change or cloud-resource mutation is introduced.
- Validation evidence and remaining CI gates are recorded in `BUILD_STATUS-v0.23.1.md`. Ruff itself and full dashboard lint/build still require a network-enabled CI/WSL rerun.
