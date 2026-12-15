# Changelog — v0.21.0

## Persistent workspaces and freemium access

- Persist the preferred workspace in PostgreSQL under the immutable OIDC subject.
- Resolve existing memberships on each authenticated dashboard load and automatically repair a missing/stale preference from a valid membership.
- Pause organization creation when a browser remembers a workspace but the server returns no membership, preventing silent duplicate workspaces.
- Add `make diagnose-workspace-persistence` to report Compose service/volume presence and organization/membership/preference counts without printing customer data.
- Keep Postgres, Redis and Keycloak data volumes external while retaining v0.20.1 default volume names.
- Refuse to silently create a blank replacement volume if an older Compose-labelled or project-prefixed volume is found. Require explicit fresh-install opt-in before creating a missing volume.
- Make the Free plan the only default workspace creation plan.
- Make public marketing, catalogue, pricing and dashboard previews browseable without payment.
- Keep premium page shells visible but gate premium reads and writes using server-side service entitlements. Enforce paid access for private GitHub metadata, pipeline configs/runs/logs/SBOMs, deployment records, infrastructure discovery and provisioning.
- Re-check paid entitlement on incoming GitHub build webhooks so an already-installed webhook cannot queue new build work after cancellation; continue allowing PR-close cleanup.
- Make Free and legacy trial records browse-only; only active paid entitlements unlock premium feature flags.
- Add Stripe checkout/portal readiness and signed, timestamp-checked, idempotent webhook handling; configured Stripe Price IDs determine the paid plan.
- Add additive organization and entitlements migrations, persistence/volume/paywall tests and updated operator documentation.
- Make deployment-service additive compatibility migrations work idempotently on both PostgreSQL and SQLite.
- Correct the overview page's access-status wording and disable project creation when no workspace is selected.
