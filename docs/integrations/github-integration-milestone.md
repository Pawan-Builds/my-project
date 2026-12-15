# GitHub integration milestone

## Delivered

- Separate FastAPI service and `github_integrations` database.
- Organization-scoped GitHub App installation initiated only by organization owners/admins with an active entitlement.
- Random one-time installation state with expiry and replay protection.
- Separate GitHub App Setup URL callback and OAuth callback. The Setup URL installation ID is verified with the App JWT; an OAuth authorization-code flow with PKCE then verifies that the authenticated GitHub user can access that installation.
- Short-lived PKCE verifier encrypted at rest until callback completion.
- App JWT verification of installation identity and app ID.
- Short-lived, read-only installation tokens; tokens are not persisted.
- Repository listing, selection, branch listing and repository-tree manifest scan.
- Signed, de-duplicated webhooks for installation lifecycle, push and pull-request events.
- Organization-scoped API authorization, independent tests and CI/CD.

## Not delivered yet

- Git clone/checkout of customer source.
- Secure build sandbox, Docker/BuildKit, SBOM generation or image signing.
- Registry push and deployment adapters.
- CI job scheduler, PR preview environment creation or pipeline execution from recorded webhook events.

Do not market webhook receipt as CI/CD execution.
