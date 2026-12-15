# BYOC v0.22.1 — Customer acceptance and evidence runbook

## Purpose

This release changes the focus from adding dashboard surface area to verifying the product against a real staging organization. Acceptance results must be evidence-backed. A unit test, HTTP 200, empty inventory, or successful local simulation is not proof that a real cloud deployment/build works.

The included `scripts/customer_acceptance_v0221.py` is a read-only probe. It does not create organizations, modify cloud resources, run Terraform, start builds, deploy applications, change subscriptions, or make payments.

## 1. Automated local release gate

From the repository root:

```bash
make test-release-v0221
```

This runs all backend service suites, persistent-volume tests, dashboard route/product checks, customer-acceptance script unit tests, TypeScript checks and the Next.js production build. It is successful only when the command exits zero.

## 2. Configure staging service URLs

The default URLs target the local Compose ports. For staging, set the actual externally reachable URLs. Do not point public acceptance probes at unauthenticated internal admin endpoints.

```bash
export BYOC_DASHBOARD_URL="https://staging.example.com"
export BYOC_CATALOG_URL="https://catalog.staging.example.com"
export BYOC_ADVISOR_URL="https://advisor.staging.example.com"
export BYOC_ENTITLEMENTS_URL="https://entitlements.staging.example.com"
export BYOC_ORGANIZATIONS_URL="https://organizations.staging.example.com"
export BYOC_GITHUB_URL="https://github.staging.example.com"
export BYOC_PIPELINES_URL="https://pipelines.staging.example.com"
export BYOC_DEPLOYMENTS_URL="https://deployments.staging.example.com"
export BYOC_INFRASTRUCTURE_URL="https://infrastructure.staging.example.com"
export BYOC_PROVISIONING_URL="https://provisioning.staging.example.com"
```

Set only the services that are actually routed by your staging topology. If OpenAPI routes are intentionally disabled by security policy, use `--skip-openapi`; the route check is then unverified and must be replaced by your internal contract test.

## 3. Platform preflight (no customer token)

```bash
python scripts/customer_acceptance_v0221.py \
  --mode preflight \
  --json-report artifacts/preflight-v0221.json
```

This checks:

- `/health` for catalogue, advisor, entitlements, organizations, GitHub, pipeline, deployment, infrastructure and provisioning services;
- the published read-only route contract for each service;
- public homepage, pricing and capability pages;
- catalogue response shape, unique IDs, `reference`/`limited` maturity and per-item capability notes.

A failed service health or missing route is a release blocker, not a warning.

## 4. Free-customer acceptance (read-only)

Use a newly created Free test organization. Supply a short-lived OIDC access token through the environment, never as a command-line argument.

```bash
read -rsp "Short-lived OIDC access token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
echo
export BYOC_ACCEPTANCE_ORG_ID="org_test_..."

python scripts/customer_acceptance_v0221.py \
  --mode customer \
  --json-report artifacts/free-customer-v0221.json
unset BYOC_ACCEPTANCE_TOKEN
```

Expected behavior:

- `/v1/me`, organizations, preferred workspace, membership and projects return success;
- usage and billing views return success;
- paid feature reads return success only where the Free plan is explicitly permitted, or `402`/`403` where the paid entitlement is required;
- a `401`, `404`, `5xx`, timeout or service connection error fails acceptance.

`GATED` results are reported separately and are not the same as feature success. Review them against the active plan contract.

## 5. Paid-customer acceptance (read-only)

Use a separate staging organization with a verified Razorpay test-mode captured payment. For bank transfer, use the operator reconciliation workflow only after verifying a controlled test credit in the bank account. Never activate access from a submitted UTR alone. Supply a short-lived OIDC token.

```bash
read -rsp "Short-lived OIDC access token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
echo
export BYOC_ACCEPTANCE_ORG_ID="org_paid_test_..."

python scripts/customer_acceptance_v0221.py \
  --mode customer \
  --require-paid \
  --json-report artifacts/paid-customer-v0221.json
unset BYOC_ACCEPTANCE_TOKEN
```

All listed premium read surfaces must return HTTP 200 and billing must report a non-Free plan with `active` or `trialing` subscription status. This verifies API availability for the test organization; it does not by itself prove that a cloud provider, GitHub, BuildKit, registry or customer agent is configured correctly.

## 6. Real-customer feature evidence matrix

Run these checks only in isolated staging accounts, repositories and disposable resources. Assign an operator and record evidence for every enabled product claim.

| Capability advertised | Customer proof required | Pass condition | Safety boundary |
|---|---|---|---|
| Account, organization and workspace | Login, logout, restart browser, switch workspace, invite a second test identity | Same organization restored; correct memberships and role restrictions persist | No cross-tenant reads or writes |
| Public catalogue and architecture advisor | Load all catalogue categories; submit representative design inputs; save/read back an architecture | Every item has accurate maturity/limitation notes; recommendation is deterministic and does not provision resources | No cloud mutation from advisor |
| AWS discovery | Connect a dedicated read-only role and run inventory | Inventory reconciles to a provider console sample; no write API permissions | Read-only IAM policy |
| Azure discovery | Connect a least-privilege service principal/workload identity and run inventory | Resource sample reconciles; permissions and skipped resources are reported | No resource mutation |
| GCP discovery | Connect workload identity/ADC test identity and run inventory | Resource sample reconciles; permissions and skipped resources are reported | No key file committed; no write permissions |
| Infrastructure adoption | Generate an adoption assessment/bundle for a supported AWS resource fixture | Bundle lists exact resources, constraints and required approvals; no state is changed automatically | Do not execute unsupported Azure/GCP imports |
| Managed provisioning | Use a disposable account/project, supported template and customer-owned state backend | Plan is reviewable, approval is recorded, apply affects only approved resources, state locking and audit entries work | Never use production customer resources for first acceptance |
| GitHub integration | Install BYOC GitHub App on a test repository; deliver signed webhook and revoke installation | Webhook signature validated, event deduplicated, repository scope enforced, revocation blocks new work | Least-privilege GitHub permissions |
| Build pipeline | Configure isolated mTLS BuildKit and disposable registry; run build/test/scan/push | Run is not `SIMULATED`; digest, scan result, SBOM and logs match registry artifact | No shared privileged builder or plaintext secrets |
| Customer deployment agent | Enroll agent over public HTTPS; heartbeat, claim one canary job, deploy and rollback | Signed/authorized job lifecycle, heartbeat freshness and rollback evidence recorded | Agent scoped to one customer and environment |
| FinOps | Import provider billing export for a known period | Totals reconcile to source billing export within documented rounding/timing variance | Do not represent estimates as invoices |
| Governance and compliance | Run refresh-only drift assessment and scheduled controls on an isolated stack | Findings are repeatable, scoped and linked to assessment evidence | No automatic Terraform apply/remediation |
| Audit evidence | Verify audit chain and export a bounded evidence package | Export manifest and checksums verify; tamper test is detected | Hash chain is not independent WORM certification |
| Usage metering and quotas | Submit the same event idempotency key twice; query monthly usage; test quota preflight | Duplicate is not double-counted; quantity and period reconcile; blocked request is visible | Advisory quota is not hard enforcement until every caller integrates preflight |
| Subscription and billing | Razorpay test-mode order/captured payment, signed webhook replay/duplicate delivery, failed/abandoned payment, bank UTR submission and operator reconciliation, expiry and refund-policy handling | Only verified captured Razorpay payment or exact-credit bank reconciliation updates entitlement; replay is idempotent; UTR-only submission remains pending | No live payment or customer-bank movement during staging acceptance |
| Backup, restore and operations | Restore database and state backup into isolated recovery environment; test alert routing | RPO/RTO measured and documented; service recovers without cross-tenant data loss | Retain encrypted backups and access logs |

## 7. Evidence recording rules

Use `docs/operations/customer-acceptance-evidence-template.csv`. Record:

- release commit SHA and deployment image digests;
- environment and test date/time (UTC);
- masked organization/customer identifier;
- test operator and reviewer;
- exact capability and test case;
- result: `PASS`, `FAIL`, `BLOCKED_EXTERNAL`, or `NOT_SUPPORTED`;
- evidence links (sanitized logs, API response IDs, screenshots, cloud change IDs);
- known limitations and rollback result.

Never attach access tokens, client secrets, private keys, raw Terraform state, unredacted customer data or payment details to the evidence package.

## 8. Go/no-go criteria

A design-partner pilot may proceed only when account/workspace isolation, identity, backup/restore, incident response and the exact pilot capability set are `PASS`. Any capability marked `BLOCKED_EXTERNAL` must be disabled in product messaging for that customer. A public paid launch additionally requires verified billing lifecycle, support/on-call coverage, security review, legal/privacy terms, monitoring, recovery objectives and the full production build.

Never mark a capability passed only because its route exists, its page renders, a unit test passes, or a simulated run completed.


## v0.23.0 payment acceptance addendum

The public pricing catalogue must contain exactly Free, Base, Professional and Enterprise. Yearly is the default toggle state; yearly checkout charges 12 months upfront at the annual monthly-equivalent, monthly checkout charges one month at 1.30 times that rate. The UI displays pre-GST rates; checkout shows the 18% GST amount and final total. For staging, verify Base/Professional/Enterprise for both periods and both payment methods. Verify that Razorpay amounts are server-derived in paise, browser signature verification is followed by a server fetch showing `captured`, webhook HMAC uses the raw body, and duplicate events do not double-activate. For NEFT/RTGS, verify a submitted UTR remains pending and that only an operator matching the actual bank credit and exact amount activates the plan. The app does not automate live refunds; record refund workflow as `BLOCKED_EXTERNAL` until a documented and tested operator process is available.
