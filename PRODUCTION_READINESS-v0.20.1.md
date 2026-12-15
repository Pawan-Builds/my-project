# v0.20.1 production-readiness report

## Scope

Dashboard navigation and route-resolution correction only. No database or backend behavior is changed.

## Defects corrected

1. `web/dashboard/app/console/integrations/page.tsx` imported components from a path outside the dashboard package.
2. `web/dashboard/app/console/infrastructure/page.tsx` had the same broken relative import depth.
3. Top-level navigation group labels had only dropdown behavior and no corresponding group landing route.
4. Common historic/short route names did not resolve to canonical pages.
5. A few in-console page transitions used raw anchors rather than Next.js client navigation.
6. A static route/import validation check was absent.

## Validation performed in the available workspace

- Dashboard route validator: passed; 20 unique static internal destinations inspected.
- Relative-import resolution: passed across dashboard TypeScript/TSX sources.
- TypeScript/TSX syntax transpilation: passed for 40 source files.
- Internal raw `/console` anchors: none remaining.
- Alias redirects: included in route validation.
- ZIP archive integrity: checked after packaging.
- SHA-256 checksum: generated from the final archive.

## Not verified here

- Full `npm install`, `npm run lint` or `next build`: npm dependency installation did not complete in this environment.
- Docker image build/startup and live HTTP route responses: require the user's Docker host.
- Authenticated browser navigation, role-based access, and page-specific API operations: require the user's OIDC provider and backend services.

Do not treat source-level route validation as a substitute for running the prescribed npm build and live route smoke tests. The hotfix is ready for staging validation, not independently production-certified.
