# Console authentication and repeated-route error

## What the screenshot means

The screenshot shows the browser authenticated with Keycloak (the user identity is visible in the header), but the Organizations API rejected the bearer token with `401 Invalid or expired access token`.

That response is produced by `platform_common.auth.verify_access_token`. The API verifies the JWT signature against the configured JWKS endpoint, checks the exact issuer, checks token expiry, and verifies the authorized party (`azp`) against `OIDC_CLIENT_ID`.

The screenshot alone does not identify which check failed. The updated auth module logs a safe rejection category (`expired_signature`, `issuer_mismatch`, `jwks_lookup_failed`, `authorized_party_mismatch`, or a generic verifier exception) without logging the JWT itself. A JWKS/network failure is returned as HTTP 503 rather than being misreported as an expired user session.

## Why every console route showed the same card

The previous `ConsoleShell` replaced `{children}` with one generic "Couldn't load your workspaces" card whenever the Organizations API failed and no organization had loaded. Because the shell wraps `/console/overview`, `/console/clusters`, `/console/integrations`, `/console/pipelines`, `/console/audit-logs`, `/console/agents`, and `/console/settings`, that single conditional hid every route's own page content.

The updated shell changes this behavior:

- A real successful response containing zero organizations still shows the first-time organization setup form.
- A workspace API error now shows a retry/sign-out banner and renders the active route's own content underneath it.
- A 401 causes one forced Keycloak token refresh and one retry. It does not retry indefinitely.

This means a Clusters route shows Clusters content, Pipelines shows Pipelines content, etc. Some of those capabilities remain labelled as not yet implemented; the page content is no longer replaced by the same shell error.

## Expected local OIDC settings

For the supplied local Docker Compose / Keycloak realm configuration, these should agree:

```dotenv
OIDC_ISSUER=http://localhost:8088/realms/byoc-local
OIDC_JWKS_URL=http://keycloak:8080/realms/byoc-local/protocol/openid-connect/certs
OIDC_CLIENT_ID=byoc-dashboard
NEXT_PUBLIC_OIDC_URL=http://localhost:8088
NEXT_PUBLIC_OIDC_REALM=byoc-local
NEXT_PUBLIC_OIDC_CLIENT_ID=byoc-dashboard
```

The browser-visible issuer and the issuer claim returned by Keycloak must match exactly. The JWKS URL is intentionally the Docker-network address used by backend containers; it is not the browser URL.

## Apply and verify

From the repository root:

```bash
docker compose up --build -d organization-service dashboard
./scripts/diagnose-oidc.sh
```

Then sign out from the console, sign in again, and hard-refresh the page. If the diagnostic script passes but the API still returns 401, inspect the safe reason category in:

```bash
docker compose logs --tail=120 organization-service
```

Do not share access tokens, refresh tokens, GitHub App private keys, `.env` contents, passwords, or Authorization headers. If asking for assistance, share only the safe rejection category and the redacted OIDC setting values.

## Production note

This local Keycloak configuration is for development. Production must use the organization's real OIDC issuer, trusted JWKS discovery, TLS, production client configuration, secure redirect URIs, session policy and enforced MFA for privileged users.
