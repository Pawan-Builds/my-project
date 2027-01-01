# BYOC v0.39.0 build status — interactive console and diagnostics

## Problem corrected

The console shell previously wrapped every route requiring a paid feature in an HTML `inert` container whenever the active workspace did not have the relevant paid entitlement. The CSS also disabled form submit buttons in that locked container. This unintentionally disabled text entry, selects, checkboxes, page navigation controls inside the content area and all forms at once. It made feature pages appear as static read-only mockups even though the pages already contained API-backed handlers.

## Scope delivered

- Removed the page-wide `inert` lock and blanket CSS pointer-event blocking from paid-feature preview pages.
- Kept the paid-feature notice visible, now explicitly describing that fields, dropdowns, option selection and local form validation remain interactive.
- Preserved API-side entitlement checks for Architecture Advisor, FinOps, GitHub, pipelines, deployment, provisioning, infrastructure, governance, compliance and audit functions. The dashboard does not grant entitlements or fake successful actions.
- Kept form inputs editable when a workspace is not yet selected on the Overview project form; submitting without a workspace now reaches the existing validation message instead of being silently disabled.
- Enabled Architecture Studio preview buttons to return their existing workspace/authentication validation errors when no workspace is selected.
- Enabled the GitHub connect button to return an explicit workspace-selection error instead of silently doing nothing.
- Added stable `data-testid` attributes to important navigation and workspace controls.
- Added `/console/diagnostics`, linked under Manage. It runs a local control test (text input, cloud dropdown, region, notes textarea, checkbox and submit) and checks the `/ready` endpoints for all nine API services using bounded five-second requests.
- Added a dashboard interactivity source-contract validator and made it part of the dashboard lint command.

## Validation performed in this authoring environment

| Check | Result |
|---|---|
| `node web/dashboard/scripts/check-console-interactivity.mjs` | Passed |
| Dashboard route validation | Passed: 23 internal destinations, 43 source files |
| Dashboard product-surface validation | Passed |
| `package.json` JSON parse | Passed |
| `git diff --check` | Passed |
| TypeScript TSX syntax transpilation for changed dashboard files | Passed (syntax-only; dependencies unavailable for full semantic typecheck) |

## Checks not performed here

- `npm ci` did not complete before the authoring runner timeout, so `npm run lint` and `npm run build` could not be completed in this environment.
- No live browser session against the user's Keycloak, Docker Compose services or production host was available.
- The nine-service readiness button is implemented but was not run against live service endpoints here.
- No paid customer workflow was executed; server-side entitlement checks remain authoritative.

## Release interpretation

This release fixes the root UI interaction lock in source and adds a diagnostics surface. It does not establish that external integrations are configured, that every customer action is available on a Free plan, or that all live API/browser workflows are accepted. A protected action may correctly return HTTP 402/403 until the workspace has an active entitlement and the user's role permits the operation.
