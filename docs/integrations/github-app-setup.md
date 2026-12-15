# GitHub App integration — local development setup

This document configures the GitHub App used by `github-integration-service`. The service is a separate microservice and stores installation/repository metadata in its own `github_integrations` database.

## 1. Create a GitHub App

Create a GitHub App in a GitHub developer account. Use a distinct development app rather than your eventual production app.

Configure these values:

- App name/slug: choose a unique name; copy the slug into `GITHUB_APP_SLUG`.
- Homepage URL: your local product URL for development or the production marketing URL later.
- **Callback URL:** set this to the exact public HTTPS URL for `GITHUB_CALLBACK_URL`, ending in `/v1/github/callback`. This is the OAuth authorization-code callback.
- **Setup URL:** set this separately to the public HTTPS URL ending in `/v1/github/setup-callback`. GitHub redirects here after app installation and supplies `installation_id`, `setup_action` and the original `state`.
- **Do not enable “Request user authorization (OAuth) during installation”** for this integration flow. The service starts a separate OAuth authorization-code flow with PKCE after it receives and verifies the installation Setup URL callback. This keeps the installation Setup URL and OAuth callback as two explicit steps.
- Webhook URL: the exact public HTTPS URL ending in `/v1/github/webhooks`.
- Webhook secret: generate a strong random value and place it in `GITHUB_WEBHOOK_SECRET`.

The Setup URL's `installation_id` is untrusted input. The service first verifies that ID against the GitHub App using an App JWT, then sends the browser through OAuth with a random PKCE challenge. The OAuth callback exchanges the code using the encrypted, short-lived PKCE verifier and checks the authenticated GitHub user's accessible installations before linking the installation to the BYOC organization. Do not remove either verification step.

For local development, GitHub cannot call `localhost`. Use a temporary HTTPS tunnel (for example, a Cloudflare Tunnel or ngrok development endpoint) to expose port `8005`. Register the same tunnel origin for the Setup URL, OAuth callback URL and webhook URL, using their respective paths. Set `GITHUB_CALLBACK_URL` to `<tunnel-origin>/v1/github/callback`. Set the GitHub App Setup URL to `<tunnel-origin>/v1/github/setup-callback`, and the webhook URL to `<tunnel-origin>/v1/github/webhooks`. Keep the dashboard callback as `http://localhost:3000/console/integrations`.

When the tunnel URL changes, update both GitHub App URLs, webhook URL and `.env` together.

## 2. Request minimal permissions

Set repository permissions:

- **Metadata: Read-only** (GitHub requires this permission for repository metadata access).
- **Contents: Read-only** (repository tree and build-source discovery; no write access).
- **Pull requests: Read-only** (future PR preview/event workflows; no write access).

Subscribe to these events:

- `push`
- `pull_request`
- `installation` (GitHub sends installation lifecycle events to GitHub Apps)
- `installation_repositories`

Do not request Contents write, Administration, Actions write, Secrets write or broad organization permissions for this milestone. Add permissions only when a later feature has a documented need and security review.

## 3. Add local configuration

Copy the app ID, slug, client ID and client secret from GitHub App settings. Generate a GitHub App private key and encode it as one line of base64 for local Docker Compose:

```bash
base64 -w0 < path/to/your-github-app.private-key.pem
```

Paste the output into your ignored `.env` file as `GITHUB_APP_PRIVATE_KEY_B64`. Do not commit the PEM, base64 value, client secret or webhook secret. For production, load these values from a managed secret store/KMS-backed secret integration instead of environment text.

Set:

```dotenv
GITHUB_APP_ID=your-app-id
GITHUB_APP_SLUG=your-app-slug
GITHUB_CLIENT_ID=your-client-id
GITHUB_CLIENT_SECRET=your-client-secret
GITHUB_APP_PRIVATE_KEY_B64=one-line-base64-private-key
GITHUB_WEBHOOK_SECRET=your-webhook-secret
GITHUB_STATE_ENCRYPTION_KEY=your-generated-fernet-key
GITHUB_CALLBACK_URL=https://your-tunnel.example/v1/github/callback
GITHUB_DASHBOARD_CALLBACK_URL=http://localhost:3000/console/integrations
GITHUB_API_BASE_URL=https://api.github.com
GITHUB_STATE_TTL_SECONDS=600
GITHUB_OAUTH_AUTHORIZE_URL=https://github.com/login/oauth/authorize
NEXT_PUBLIC_GITHUB_API=http://localhost:8005
```

Generate `GITHUB_STATE_ENCRYPTION_KEY` with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The service never persists the GitHub user access token or installation access token. It exchanges and uses them transiently. The short-lived PKCE verifier is encrypted in the state record until the OAuth callback completes. Installation access tokens are minted with explicit read-only permissions for `metadata`, `contents` and `pull_requests`.

## 4. Database upgrade for an existing local PostgreSQL volume

The new database init script runs automatically only when PostgreSQL initializes a fresh data volume. Existing development volumes do not re-run init scripts.

Keep your current data. Create the additional database once if it is missing:

```bash
docker compose up -d postgres

docker compose exec postgres sh -lc '\
  if ! psql -U "$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '\''github_integrations'\''" | grep -q 1; then \
    createdb -U "$POSTGRES_USER" github_integrations; \
  fi'
```

Do not run `docker compose down -v`; that deletes your local database volumes.

If you already started the previous GitHub integration service and its `github_install_states` table exists, apply the additive schema migration once:

```bash
docker compose exec -T postgres psql -U byoc -d github_integrations < infra/local/migrations/001-github-oauth-pkce.sql
```

Replace `byoc` if you use a different `POSTGRES_USER`. The migration adds only the installation ID and encrypted PKCE-verifier columns; it does not delete existing installation or repository records.

## 5. Start and test

```bash
python -m pip install -r requirements-dev.txt
make test

docker compose up --build -d github-integration-service dashboard
docker compose ps github-integration-service
curl http://localhost:8005/health
```

Then sign in to the dashboard, select the intended organization, open **Integrations**, and choose **Connect GitHub**. Install the GitHub App on a test GitHub account or organization and select only test repositories.

## 6. Implemented API surface

- `POST /v1/organizations/{org_id}/github/install-url` — owner/admin starts installation; organization must have an active entitlement with `github_integration`.
- `GET /v1/github/setup-callback` — validates one-time state, verifies the installation belongs to this GitHub App, stores an encrypted PKCE verifier and redirects to GitHub OAuth.
- `GET /v1/github/callback` — validates and burns the state, exchanges the OAuth code using PKCE, verifies that the authenticated GitHub user can access the installation and syncs repository metadata.
- `GET /v1/organizations/{org_id}/github/installations` — list workspace installations.
- `GET /v1/organizations/{org_id}/github/repositories` — list repositories the app can access.
- `POST /v1/organizations/{org_id}/github/repositories/{repository_id}/selection` — enable/disable repository for future pipelines.
- `GET /v1/organizations/{org_id}/github/repositories/{repository_id}/branches` — list branches.
- `POST /v1/organizations/{org_id}/github/repositories/{repository_id}/scan` — inspect repository tree names for common build/deployment manifests.
- `POST /v1/organizations/{org_id}/github/installations/{installation_id}/disconnect` — disconnect installation from the BYOC organization without uninstalling the GitHub App from GitHub.
- `POST /v1/github/webhooks` — verify HMAC-SHA256 signature and persist de-duplicated installation, push and pull-request events.

## 7. Explicit milestone boundary

This milestone connects and verifies the GitHub App, lists repositories, lists branches, scans repository file names and records signed webhook deliveries. It does **not** clone customer source, run customer code, execute GitHub Actions, build Docker images, push to registries or deploy an application. Those tasks require the isolated build-runner and pipeline orchestration milestone.

The first webhook implementation records push/pull-request events for selected repositories with status `received`; it does not trigger execution yet. Do not treat a recorded webhook as a successful CI build.

## 8. Before production

- Add Alembic migrations; this local service currently uses SQLAlchemy `create_all` to match the existing development services.
- Move app secrets to a managed secret store with rotation and audited access.
- Configure production HTTPS, trusted reverse proxy headers, rate limits and webhook size limits at the edge.
- Add webhook replay/age policy and asynchronous event queue/outbox processing.
- Add service-to-service workload identity/mTLS rather than the local shared internal key.
- Add GitHub Enterprise Server support only after base GitHub.com flow is stable.
- Conduct security review for installation linking, repo access, tenant isolation and webhook processing.
