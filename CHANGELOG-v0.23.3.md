# v0.23.3 — Consolidated CI/CD reliability hotfix

This additive hotfix addresses the failures shown in the v0.23.2 GitHub Actions run and makes the `/console/build` route source committable.

- Set the service-specific `PYTHONPATH` for architecture-advisor, catalog, GitHub integration and pipeline test steps so imports resolve from the correct service package. Kept pipeline and GitHub integration test paths separate to prevent the two services' `app` packages from shadowing one another.
- Added the `packages/platform-common` dependency and explicit import path to entitlements CI; include shared-package changes in the workflow path filters.
- Removed the unused `plan` local reported by Ruff F841 in entitlements `app/db.py` without changing entitlement behavior.
- Applied Terraform attribute alignment to the two Azure templates reported by `terraform fmt -check` and changed security-template tests to assert semantic assignments without depending on formatter whitespace.
- Added the `/console/build` App Router landing page and explicit `.gitignore` exceptions. The generic `build/` ignore rule previously prevented that source page from being committed, which is why route validation still failed after the prior page overlay.
- Retains the lowercase GHCR namespace normalization introduced in v0.23.2. No container publishing dependencies, lint rules or route checks are disabled.
- No database migration, billing change, entitlement-policy change, customer-data change or cloud-resource mutation is introduced.
