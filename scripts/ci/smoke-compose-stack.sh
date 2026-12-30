#!/usr/bin/env bash
set -Eeuo pipefail

# Read-only HTTP smoke checks for the local Compose stack. This script never
# authenticates, creates customer data, provisions cloud resources, or charges a payment method.
probe() {
  local name="$1"
  local url="$2"

  if ! curl \
    --fail \
    --silent \
    --show-error \
    --retry 10 \
    --retry-connrefused \
    --retry-delay 2 \
    --max-time 10 \
    "$url" >/dev/null; then
    echo "ERROR: ${name} did not become healthy at ${url}" >&2
    return 1
  fi

  printf 'OK: %s\n' "$name"
}

probe "Catalog API" "http://127.0.0.1:8001/health"
probe "Architecture Advisor API" "http://127.0.0.1:8002/ready"
probe "Entitlements API" "http://127.0.0.1:8003/health"
probe "Organization API" "http://127.0.0.1:8004/ready"
probe "GitHub Integration API" "http://127.0.0.1:8005/health"
probe "Pipeline API" "http://127.0.0.1:8006/ready"
probe "Deployment API" "http://127.0.0.1:8007/ready"
probe "Infrastructure API" "http://127.0.0.1:8008/health"
probe "Provisioning API" "http://127.0.0.1:8009/ready"
probe "Keycloak realm discovery" "http://127.0.0.1:8088/realms/byoc-local/.well-known/openid-configuration"
probe "Dashboard HTTP" "http://127.0.0.1:3000/"


# Extend health probes into read-only product/API contract and browser CORS
# checks. The canonical local origin matches the dashboard's default API config.
export BYOC_DASHBOARD_URL="${BYOC_DASHBOARD_URL:-http://localhost:3000}"
export BYOC_BROWSER_ORIGIN="${BYOC_BROWSER_ORIGIN:-http://localhost:3000}"
python scripts/customer_acceptance_v0221.py \
  --mode preflight \
  --browser-origin "$BYOC_BROWSER_ORIGIN"

# Verify the actual running background worker containers, not only their HTTP APIs.
python scripts/provisioning_worker_sandbox_check.py --runtime
