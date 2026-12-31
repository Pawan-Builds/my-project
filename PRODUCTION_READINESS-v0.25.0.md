# BYOC v0.25.0 — Production readiness and launch gates

## Current engineering evidence

The founder reported that the v0.24.0 local release gate passed, the 341 backend/shared/scripts tests passed, dashboard lint and Next.js production build passed, Terraform validation passed, all 14 Compose application images built, the stack started and the runtime smoke checks passed after using the canonical `http://localhost:3000` origin. The user subsequently confirmed that the existing workspace and pricing catalogue loaded and that the hosted full-platform workflow had passed. Preserve the actual GitHub run URL, commit SHA and job result in the release evidence; this document is not a substitute for those records.

v0.25.0 adds automated checks for:

- exact-origin CORS preflight across all nine browser-facing APIs, including authenticated JSON POST requests;
- expected GET method and Authorization header allowance;
- the four-plan INR/GST/billing-period pricing contract and public catalogue contract (existing checks retained);
- authenticated OIDC subject, organization membership, preferred workspace, membership subject and project response consistency;
- propagation of functional acceptance failures into the Compose runtime smoke job.

The new checks are read-only and never create or modify customer data, trigger cloud changes, execute builds/deployments or charge payment methods.

## Implemented vs. not yet production-qualified

See `docs/releases/product-capability-matrix-v0.25.0.md` for the detailed feature inventory. The important distinction is that service code and APIs exist for architecture design, cloud discovery/provisioning, GitHub, pipelines, deployments, FinOps, governance, audit and billing, but several real integrations depend on customer/provider configuration and end-to-end staging evidence.

## Mandatory gates before a design-partner pilot

1. **Release provenance:** identify immutable Git commit, successful full-platform Actions run, container image digests, dependency lockfiles, vulnerability scan and SBOM/provenance. Deploy only that tested revision.
2. **Production topology:** deploy the control plane to a dedicated production-like environment with HTTPS, custom domain, DNS, secure cookies, explicit CORS origins, CSP/security headers, WAF/rate limits and private service networking. Do not expose internal/admin APIs publicly.
3. **Identity and tenancy:** test two independent OIDC users, multiple workspaces, owner/admin/developer/reader boundaries, expired-token refresh, logout/session revocation and attempts to read/write another tenant's identifiers. Verify restored workspace preference is bound to immutable OIDC `sub`, not email.
4. **Data durability:** apply versioned migrations to a database backup copy, configure encrypted automated backups, restore PostgreSQL and service data into an isolated environment, and record measured RPO/RTO. Verify Redis loss/rebuild behavior and Keycloak realm backup/recovery.
5. **Cloud safety:** use a dedicated disposable customer-owned AWS account first; validate least-privilege role assumption, short-lived credentials, region/resource allowlists, KMS, customer-owned remote state, state locking, plan-hash approval, stale-plan rejection, worker isolation, cancellation, partial failure reconciliation and cleanup. Expand Azure/GCP only after their separate acceptance runs pass.
6. **Application delivery:** configure a dedicated mTLS BuildKit worker and disposable registry; prove that a real run is not `SIMULATED`, and record image digest, scan, SBOM and build logs. Enroll a customer-side agent over public HTTPS; test heartbeat, job lease, deploy, health checks, rollback, revocation and offline recovery.
7. **Billing:** run Razorpay test-mode order, captured payment, signature verification, webhook replay/idempotency, cancellation/refund and entitlement reconciliation. Test NEFT/RTGS reconciliation against a controlled bank-credit fixture. Verify invoice/receipt, GST and accounting treatment with qualified finance/tax review before production charges.
8. **Security:** threat model and independent review of SSRF, command injection, JWT/JWKS handling, CORS, tenant isolation, secrets, worker escape, artifact access, webhook signatures, dependency/container vulnerabilities and rate limiting. Rotate all development secrets and remove local defaults.
9. **Operations:** structured logs, metrics, traces, SLOs, dashboards, alerts, queue/worker visibility, incident runbooks, on-call ownership, support channel, status communication and tested deploy/rollback procedures.
10. **Commercial/legal:** Terms of Service, Privacy Policy, DPA/shared-responsibility language, acceptable-use policy, data retention/deletion/export, refund/cancellation terms, incident notification policy and India GST/invoicing review.
11. **Customer proof:** choose one specific initial workload and one provider/runtime combination. Complete a controlled pilot with a customer-controlled cloud account and written acceptance evidence before broadening public claims.

## Recommended launch sequence

- **Now:** run v0.25.0 local smoke/functional preflight and authenticated acceptance on a dedicated test workspace. Keep local and staging secrets separate.
- **Next:** create a production-like staging control plane and complete the narrow AWS vertical slice from connection verification through plan approval, provision, application build, deploy, health check, rollback and audit evidence.
- **Then:** invite a small number of design partners with manual approval for every infrastructure mutation and a written list of supported features.
- **Paid/public launch:** only after billing, legal, security, monitoring, support and restore gates pass. A green CI pipeline is necessary but not sufficient.

## Explicit non-claims

A full-platform green CI run, 341 passing tests, healthy local containers, a successful Terraform validation, a pricing page or a `SIMULATED` pipeline does not certify production cloud execution, payment collection, security, regulatory compliance or an SLA. Do not call the platform production-certified until the above evidence is complete.
