# v0.20.1 — Dashboard navigation and route hotfix

## Fixed
- Corrected invalid relative imports in Integrations and Infrastructure routes.
- Added navigable Workspace, Build, Operate and Manage landing pages.
- Added compatibility redirects for common grouped-page and legacy route names.
- Converted all internal console page anchors to Next.js `Link` navigation.
- Added route-aware not-found recovery links.

## Added
- Canonical dashboard route registry.
- Static route/import validator (`npm run check:routes`).
- Validation included in `npm run lint` and therefore the dashboard CI workflow.

## Operational note
- Rebuild the dashboard image with `--no-cache` and recreate the dashboard container to avoid stale route manifests/images.
- No database migration is required.
