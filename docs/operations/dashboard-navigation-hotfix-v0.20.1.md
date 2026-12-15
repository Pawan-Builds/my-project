# Dashboard navigation and route hotfix v0.20.1

## What this corrects

- Fixes broken relative component imports in the Integrations and Infrastructure routes. Both pages previously resolved `../../../../components/...`, which points outside `web/dashboard`; the correct path is `../../../components/...`.
- Adds actual landing pages for the four top-level console navigation groups: Workspace, Build, Operate and Manage.
- Makes each group label a normal route link and gives its dropdown a separate accessible disclosure button.
- Adds redirects for common route aliases so older or intuitive deep links resolve to the canonical page.
- Replaces internal `/console/...` raw anchors with Next.js links.
- Adds a console-specific fallback page and a root not-found page with working recovery links.
- Adds a route and relative-import validation script to `npm run check:routes`; `npm run lint` runs it after TypeScript checking.

## Canonical routes

| Navigation group | Landing page | Destinations |
|---|---|---|
| Workspace | `/console/workspace` | `/console/overview`, `/console/clusters` |
| Build | `/console/build` | `/console/architectures`, `/#catalogue`, `/#advisor`, `/console/integrations`, `/console/pipelines` |
| Operate | `/console/operate` | `/console/deployments`, `/console/infrastructure`, `/console/provisioning`, `/console/governance`, `/console/compliance`, `/console/finops`, `/console/agents` |
| Manage | `/console/manage` | `/console/audit-logs`, `/console/billing`, `/console/settings` |

## Compatibility aliases

`/console/workspaces` → `/console/workspace`; `/console/operations` → `/console/operate`; `/console/administration` → `/console/manage`; `/console/usage` → `/console/billing`; `/console/costs` → `/console/finops`; `/console/security` → `/console/compliance`; `/console/audit` → `/console/audit-logs`; `/console/drift` → `/console/governance`; `/console/architecture` → `/console/architectures`; `/console/deploy` → `/console/deployments`; `/console/pipeline` → `/console/pipelines`.

No database migration or data mutation is included.
