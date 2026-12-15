# Authentication and tenant model (v0.2.0)

## Identity provider

Keycloak is used as the local OpenID Connect identity provider. The dashboard uses Authorization Code Flow with PKCE (S256). User passwords are entered only on the IdP-hosted screen and are never received by the BYOC API services.

The browser issuer is `OIDC_ISSUER`. Services fetch signing keys from `OIDC_JWKS_URL`; these are intentionally different addresses in Docker Compose because the browser and containers use different network names.

The shared `platform_common.auth` dependency validates the RS256 signature through the configured JWKS, issuer, expiry, issued-at, subject and authorized-party (`azp`) client ID. It rejects requests without a bearer token. Production must additionally configure a dedicated API audience claim and validate it, rather than relying only on `azp`, and must define token revocation/session termination behaviour for privileged actions.

## Organization and membership ownership

- Keycloak owns identity subjects and authentication credentials.
- organization-service owns organizations, memberships and projects.
- Entitlements-service owns plan/trial/payment entitlement state.
- No service reads another service's database directly.
- organization-service creates an `owner` membership for the user who creates an organization.
- Organization/project queries are always scoped using the verified token subject and membership record.
- Internal membership checks use a separate service credential in local development; replace with workload identity/mTLS or equivalent production service authentication.

## Trial assignment

On organization creation, organization-service calls the internal idempotent trial endpoint. If the entitlement service is unavailable, the organization persists with `trial_status=pending`. An owner/admin can retry activation. Trial creation must never be performed from an unauthenticated browser request.

## Required production hardening

- Enable email verification and configure verified domains where appropriate.
- Require MFA for administrators and privileged roles.
- Enforce HTTPS, secure cookies, strict redirect URIs and appropriate token lifetimes.
- Add a dedicated API audience to access tokens and validate it in every resource service.
- Implement user invitation, acceptance and membership lifecycle workflows.
- Implement role/permission checks for every organization, project, saved architecture, plan, artifact, log and billing endpoint.
- Add login throttling, abuse protection, security event monitoring and session revocation.
- Store secrets in a managed secrets service; rotate service-to-service credentials.
- Back up Keycloak and service databases and test restoration.
- Conduct an independent security assessment before production customer cloud access.

The local realm has registration enabled and email verification disabled for convenience. It must not be reused as the production realm.
