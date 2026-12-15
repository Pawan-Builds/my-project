# BYOC v0.21.0 — Upgrade instructions

This is an incremental overlay for a repository already updated through **v0.20.1** (v0.20.0 plus the v0.20.1 dashboard navigation hotfix). Do not extract it into a blank directory and do not replace the repository.

## 1. Back up before changing anything

From the repository root, make a source checkpoint and back up the complete PostgreSQL cluster:

```bash
git status --short
git add -A
git commit -m "Checkpoint before BYOC v0.21.0"

docker compose up -d postgres
docker compose exec -T postgres sh -lc \
  'pg_dumpall -U "$POSTGRES_USER"' > byoc-before-v021.sql
```

Store the SQL backup somewhere outside the repository and protect it as sensitive data. Do not commit it.

## 2. Confirm the existing persistent volume names

```bash
docker volume ls
```

The defaults in `.env.example` preserve the Compose volume names from the v0.20.1 baseline:

```dotenv
BYOC_POSTGRES_VOLUME=byoc-platform-local_postgres_data
BYOC_REDIS_VOLUME=byoc-platform-local_redis_data
BYOC_KEYCLOAK_VOLUME=byoc-platform-local_keycloak_data
BYOC_ALLOW_EMPTY_DATA_VOLUMES=false
```

Keep your current `.env`; merge these settings rather than replacing the file. If your existing volumes have different names, put the exact existing names into the three `BYOC_*_VOLUME` settings. The startup guard checks Compose labels and conventional project-prefixed volume names. If it finds an old volume under another name, it stops instead of silently creating a new empty database.

**Do not set `BYOC_ALLOW_EMPTY_DATA_VOLUMES=true` for an existing installation.** That override is only for a confirmed fresh installation with no prior data. If the volume guard reports a missing volume, stop and identify/restore the original volume before proceeding.

Do not use `docker compose down -v`, `docker volume prune`, or manually delete the Postgres/Keycloak volumes. Use `make down` for ordinary shutdown.

## 3. Apply the patch

Extract the ZIP into the existing repository root, preserving paths:

```bash
unzip -o byoc-freemium-workspace-persistence-patch-v0.21.0.zip -d .
```

Check the expected volume mapping before starting the stack:

```bash
make ensure-local-volumes
```

Start Postgres, then apply the additive organization and entitlements migrations:

```bash
docker compose up -d postgres
make migrate-v021
```

Build and restart the services:

```bash
make up
```

`make up` checks persistent volumes before it builds/starts the stack. If the volume guard stops, do not bypass it on an existing installation; correct the volume mapping first.

## 4. Verify workspaces and freemium access

Run the focused regression tests:

```bash
make test-workspace-persistence
make test-volume-persistence
make test-freemium-billing
```

Then run the full service test target:

```bash
make test
```

Check service readiness:

```bash
docker compose ps
curl -fsS http://localhost:8004/ready
curl -fsS http://localhost:8003/health
```

Sign in with the same Keycloak account that owns the existing workspace. The Organizations API returns memberships and the server-side preferred workspace keyed by the immutable OIDC `sub`. The browser's local-storage value is only a convenience fallback.

If a browser remembers a previously selected workspace but the API returns no memberships, the dashboard now pauses workspace creation to prevent duplicate organizations. Run:

```bash
make diagnose-workspace-persistence
```

If the database counts are non-zero, verify that the same Keycloak account is being used and inspect the OIDC subject returned by `GET http://localhost:8004/v1/me` with that account's bearer token. Do not match organizations by email and do not create another workspace as a workaround.

## 5. Freemium and paid unlock behavior

- Visitors can browse the marketing homepage, public catalogue, pricing page and dashboard page previews without paying.
- Signed-in users can create a Free workspace. Workspace membership and selected workspace persist in PostgreSQL.
- Free and legacy trial entitlements are browse-only. Legacy trial rows are retained for audit/history but do not unlock premium capabilities.
- Premium pages remain visible in preview mode; personalized data and paid actions must pass backend entitlement checks.
- A browser redirect from Stripe never grants access. The entitlements service activates a paid plan only after a valid signed Stripe subscription webhook whose Stripe Price ID maps to a configured BYOC paid plan.
- Some capabilities remain intentionally disabled even for paid plans until the corresponding production service/control is implemented and enabled. See `PRODUCTION_READINESS-v0.21.0.md`.

## 6. Enable real payments only when ready

Keep Stripe configuration blank until the platform operator has created and reviewed Stripe products/prices, legal terms, tax settings, cancellation/refund terms and webhook delivery. Then configure server-side `.env` values:

```dotenv
STRIPE_SECRET_KEY=sk_test_...                 # use test mode first
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_PRICE_IDS_JSON={"Launch":"price_...","Growth":"price_...","Business":"price_...","Enterprise":"price_..."}
STRIPE_SUCCESS_URL=https://your-domain.example/billing/success
STRIPE_CANCEL_URL=https://your-domain.example/pricing
STRIPE_PORTAL_RETURN_URL=https://your-domain.example/console/billing
STRIPE_API_BASE=https://api.stripe.com
```

Replace every example value with the real operator-approved value. Configure a Stripe webhook to the entitlements service endpoint `/v1/webhooks/stripe` for at least:

- `checkout.session.completed`
- `customer.subscription.created`
- `customer.subscription.updated`
- `customer.subscription.deleted`
- `invoice.payment_failed`

Use Stripe test mode and verify successful payment, failed payment, cancellation, duplicate webhook delivery, wrong Price ID and invalid signature before enabling live mode. Never put Stripe secret or webhook keys in `NEXT_PUBLIC_*` variables or browser code.

## Rollback

Keep the source checkpoint and PostgreSQL backup. Revert the source overlay if needed, but do not delete external volumes. Database migrations are additive; roll-forward repair is preferred over dropping tables. Restore the PostgreSQL backup only through a reviewed recovery procedure because it replaces database state created after the backup.
