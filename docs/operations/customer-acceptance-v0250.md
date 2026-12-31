# BYOC v0.25.0 — Browser and customer acceptance

## Purpose

v0.25.0 strengthens the existing read-only acceptance runner. It verifies that the dashboard's exact browser origin can make CORS preflight requests to every customer-facing API, and that an authenticated customer still resolves to the same OIDC subject, organization membership, preferred workspace and project list.

The checks are read-only. They do not create a workspace, change a workspace preference, create a project, provision infrastructure, run a build, deploy an application, modify a subscription or charge a payment method.

## Local stack preflight

Use the canonical local dashboard origin. `localhost` and `127.0.0.1` are different browser origins.

```bash
export BYOC_DASHBOARD_URL="http://localhost:3000"
export BYOC_BROWSER_ORIGIN="http://localhost:3000"
bash scripts/ci/smoke-compose-stack.sh
```

The smoke script checks the nine API health/readiness endpoints, Keycloak discovery and dashboard HTTP. It then runs the product acceptance preflight, which checks all nine browser CORS preflights, including authenticated POST requests that send Authorization and Content-Type, published OpenAPI route contracts, the public catalogue payload, four-plan INR pricing contract and public dashboard routes.

For a staging deployment, set `BYOC_DASHBOARD_URL`, `BYOC_BROWSER_ORIGIN` and the `BYOC_*_URL` service endpoints to the externally reachable HTTPS URLs. `BYOC_BROWSER_ORIGIN` must be the exact origin (scheme + host + port), without a path. It must match the explicit `CORS_ORIGINS` allowlist for every API that the browser calls.

## Authenticated Free-customer acceptance

Use an isolated Free test workspace and a short-lived access token from the same Keycloak identity that owns it. The command is GET-only. It validates the account subject, membership, expected workspace ID, server-side preferred workspace and projects response. Premium reads may be reported as `GATED`; they are not treated as successful feature execution.

```bash
read -rsp "Short-lived OIDC access token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
printf '\n'
export BYOC_ACCEPTANCE_ORG_ID="org_test_..."

python scripts/customer_acceptance_v0221.py \
  --mode customer \
  --browser-origin "$BYOC_BROWSER_ORIGIN" \
  --json-report artifacts/free-customer-v0250.json

unset BYOC_ACCEPTANCE_TOKEN
```

Do not pass tokens as command-line arguments. The tool does not print or serialize the token. Do not commit generated reports if they contain customer-identifying metadata.

## Authenticated paid-customer acceptance

Only use a separate staging workspace whose payment and subscription state has been verified through the configured Razorpay test integration or manually reconciled bank-transfer test procedure. The check requires a non-Free plan and an `active` or `trialing` subscription state, and premium read surfaces must return HTTP 200.

```bash
read -rsp "Short-lived OIDC access token: " BYOC_ACCEPTANCE_TOKEN
export BYOC_ACCEPTANCE_TOKEN
printf '\n'
export BYOC_ACCEPTANCE_ORG_ID="org_paid_test_..."

python scripts/customer_acceptance_v0221.py \
  --mode customer \
  --require-paid \
  --browser-origin "$BYOC_BROWSER_ORIGIN" \
  --json-report artifacts/paid-customer-v0250.json

unset BYOC_ACCEPTANCE_TOKEN
```

This verifies API authorization and entitlement views. It does not execute a real payment, run a cloud apply, prove a BuildKit build or verify a customer deployment agent.

## Evidence and go/no-go

Record the release commit SHA, image digests, environment, test identity (masked), organization ID (masked), time, result and sanitized evidence link. Never record tokens, secrets, raw Terraform state, private keys or payment credentials.

A passing local preflight is not a production launch approval. Before a design-partner pilot, separately prove tenant isolation with two identities, backups and restore, security review, production HTTPS topology, monitoring and incident response. For each capability enabled for the pilot, record the real provider/GitHub/BuildKit/agent/payment evidence described in the product capability matrix and production readiness assessment.
