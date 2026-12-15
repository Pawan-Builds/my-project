# BYOC v0.21.0 — Production-readiness report

## Scope delivered

1. Persisted workspace preference keyed by immutable OIDC `sub`, with membership validation and a fallback that repairs a missing/stale preference from an already-authorized membership.
2. Duplicate-workspace prevention: if the same browser identity remembers a workspace but the API returns no memberships, the homepage and console pause workspace creation and show a recovery path.
3. Compose Postgres, Redis and Keycloak volumes are external and retain the v0.20.1 default names. A guard refuses to create an empty replacement if an old Compose-labelled or project-prefixed volume exists; a missing volume without a recoverable candidate requires an explicit fresh-install override.
4. Public website, catalogue, pricing and dashboard page previews are visible without payment. New workspaces are Free. Premium access is gated by service-side entitlements.
5. Free and legacy trial entitlement records do not unlock premium features. Only a currently active paid entitlement grants premium feature flags.
6. Premium API reads and writes are checked server-side across architecture advice, GitHub private metadata, pipeline configs/runs/logs/SBOMs, deployment records, infrastructure discovery, provisioning, governance, compliance and audit endpoints. Signed GitHub build webhooks also re-check subscription status before queueing billable work; preview-close cleanup remains permitted after cancellation.
7. Stripe Checkout, Customer Portal and signed/idempotent webhook processing. The server derives the paid plan from configured Stripe Price IDs. `checkout.session.completed` by itself does not unlock features.
8. Deployment-service compatibility migrations use SQLAlchemy schema inspection, making additive column upgrades idempotent across PostgreSQL and SQLite.
9. Additive migrations, operator diagnostics, route/volume and paywall regression tests, and release documentation.

## Validation executed in the reconstructed v0.20.1 workspace

Individual Python service suites completed successfully:

| Suite | Passed |
|---|---:|
| platform-common | 6 |
| catalog | 3 |
| entitlements | 28 |
| organizations | 9 |
| architecture-advisor | 32 |
| GitHub integration | 24 |
| pipeline | 24 |
| deployment | 23 |
| infrastructure | 43 |
| provisioning | 80 |
| volume guard | 4 |
| **Total** | **276** |

Additional checks:

- Python compilation: passed.
- Bash syntax for migration, volume and diagnostics scripts: passed.
- Compose YAML parsing: passed; Postgres, Redis and Keycloak volumes are configured as external volumes.
- Dashboard route audit: 21 internal destinations checked across 41 source files.
- TypeScript/TSX transpile syntax: 42 files passed.
- Focused organization restart/preference tests include recovery of an existing membership whose preference row was absent.
- Focused volume tests cover preserving expected volumes, refusing to mask a legacy volume, refusing silent empty replacement and fresh-install opt-in.
- Paywall regression tests prove that Free members cannot read private GitHub repository metadata, pipeline configuration/run data, infrastructure inventory, deployment targets or provisioning targets.
- Pipeline webhook regression test proves that subscription cancellation prevents a later GitHub event from queuing new billable build work.
- Deployment-service startup migration test coverage now runs with the SQLite test database and remains idempotent.

The aggregate `make test` invocation hit the execution limit while running the deployment suite. The deployment, infrastructure and provisioning suites were then run individually and passed. This is why the test report lists individual suite results rather than claiming the aggregate command completed in one run.

## Not independently verified in this environment

- `npm run lint` / semantic TypeScript type-check and `next build`: dependencies (`next`, React types and other `node_modules`) were not installed in this environment. Syntax transpilation is not a substitute for a full type-check or production build.
- Docker Compose validation with the Docker CLI, image builds, startup, container health and named-volume mount verification: Docker Compose was unavailable here.
- PostgreSQL migration execution against a live v0.20.1 database, dump/restore rehearsal and data durability after host restart.
- Live Keycloak login/logout/refresh in a browser and multi-user/multi-workspace acceptance tests.
- Live Stripe test-mode end-to-end checkout/webhook/portal, payment-failure and cancellation scenarios.
- Independent penetration testing, tenant-isolation audit, load testing, disaster recovery, backups, observability and production incident procedures.
- Actual service-by-service usage event instrumentation and hard quota enforcement for every workload. Current usage records and quotas must be treated according to the individual service readiness notes.

## Release gate before customer production

Do not call v0.21.0 production-certified until all of the following pass in the target environment:

1. Confirm the existing Docker volume names and run the migration with a verified database backup.
2. Create one workspace, restart all containers and the host, sign out/in, open a second browser session and confirm the same membership and preferred workspace are returned without creating another organization.
3. Test two separate OIDC users and multiple workspaces to prove membership isolation and workspace switching.
4. Test that Free and legacy trial accounts can browse previews but receive server-side denial for premium reads and writes; test that a paid account only unlocks after a signed webhook with the configured Price ID. Test webhook-triggered pipeline runs after subscription cancellation.
5. Run Next.js production build and browser tests on all routes at desktop/mobile widths.
6. Test Stripe in test mode including payment succeeded/failed, cancellation, out-of-order/duplicate webhook delivery and forged signatures.
7. Rehearse PostgreSQL and Terraform-state recovery, enable production monitoring/alerting, rotate local placeholder secrets and complete an independent security review.

This patch is an implementation candidate with 276 passing individual unit tests across 11 suites, including explicit paywall regressions. It is not a production certification and it cannot guarantee zero errors in an environment that was not available for live validation.
