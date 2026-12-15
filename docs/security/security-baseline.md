# Security baseline and production blockers

This local scaffold is not approved for real customer cloud accounts.

## Current v0.2 status

- Local sign-in/sign-up uses Keycloak OIDC Authorization Code + PKCE.
- Organization-service validates access-token signatures through JWKS and enforces organization membership on its endpoints.
- The Architecture Advisor requires a valid token, organization membership and active entitlement.
- The local realm has self-registration enabled and email verification disabled for development convenience.
- No cloud provider credentials or privileged infrastructure execution are enabled.

## Before any provider credentials or privileged operation are enabled

- Harden production authentication with OIDC, secure sessions, verified email and MFA for privileged users. Add a dedicated API audience claim and validate it in every resource server.
- Tenant context derived from a signed identity, not a browser-supplied org ID.
- Authorization checks in every service for org/project/environment/resource scope.
- SAML/OIDC SSO and custom RBAC for enterprise; add SCIM lifecycle management when ready.
- Cloud federation/delegated identity and temporary credentials only; customer-side revocation.
- Separate workload identities for workers and services; mTLS or signed short-lived service tokens.
- Dedicated isolated ephemeral workers for Terraform and customer builds. No customer code executes alongside control-plane secrets.
- Restricted egress, non-root containers, read-only filesystems where possible, CPU/memory/time/process limits.
- Tenant-scoped encrypted object storage for source bundles, Terraform state and plans. Enable versioning, access logs, retention and state locking.
- Approval is cryptographically bound to plan hash, tenant, cloud connection, account/subscription/project, environment, template version and configuration revision.
- Policy checks for public exposure, encryption, IAM privileges, backup/retention, region and budget constraints.
- Idempotency keys, durable job states, retry classification, timeouts, partial-apply reconciliation and manual recovery path.
- Append-only audit event pipeline with export and retention controls.
- Signed payment webhooks, replay protection, idempotent billing ledger and periodic reconciliation.
- Backups with verified restore drills, incident runbooks, alert ownership, vulnerability management and independent penetration test.
- Privacy policy, DPA, terms, subprocessor list, data retention/export/deletion, incident notification and support boundaries.

## Failure safety

- Notification/analytics failure must not block unrelated operations.
- Cost estimate or policy uncertainty blocks new privileged provisioning; it must not invent safe defaults.
- Existing customer workloads continue to run if our control plane is temporarily unavailable; avoid requiring continuous control-plane connectivity for basic workload serving.
- A worker crash during apply enters `reconciling`; never blindly repeat apply/destroy.
- Destroy requires separate impact display and approval, including data retention/export consequences.

## Enterprise controls

Plan for SAML 2.0/OIDC, SCIM, custom RBAC, separation of duties, organization policies, policy-as-code, audit log export, SIEM integration, IP restrictions/private connectivity, customer-managed encryption keys where supported, regional data controls, self-hosted control plane and documented upgrades/backups.
