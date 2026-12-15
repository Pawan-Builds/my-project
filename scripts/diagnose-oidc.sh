#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker CLI is not installed or is not on PATH." >&2
  exit 2
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose plugin is not available." >&2
  exit 2
fi

echo "== Relevant container status =="
docker compose ps keycloak organization-service dashboard

echo
echo "== OIDC configuration and endpoint checks (inside organization-service) =="
docker compose exec -T organization-service python - <<'PY'
import json
import os
import sys
import urllib.error
import urllib.request

issuer = os.getenv("OIDC_ISSUER", "")
jwks_url = os.getenv("OIDC_JWKS_URL", "")
client_id = os.getenv("OIDC_CLIENT_ID", "")
print(f"Configured issuer: {issuer or '<missing>'}")
print(f"Expected client ID: {client_id or '<missing>'}")
print(f"Configured JWKS URL: {jwks_url or '<missing>'}")

if not issuer or not client_id or not jwks_url:
    print("RESULT: one or more OIDC settings are missing")
    sys.exit(1)

suffix = "/protocol/openid-connect/certs"
if not jwks_url.endswith(suffix):
    print("RESULT: OIDC_JWKS_URL does not end with the expected Keycloak JWKS path")
    sys.exit(1)
discovery_url = jwks_url[:-len(suffix)] + "/.well-known/openid-configuration"
try:
    with urllib.request.urlopen(discovery_url, timeout=5) as response:
        discovery = json.load(response)
    actual_issuer = discovery.get("issuer", "")
    print(f"Keycloak discovery issuer: {actual_issuer or '<missing>'}")
    if actual_issuer != issuer:
        print("RESULT: ISSUER MISMATCH — OIDC_ISSUER must exactly match Keycloak discovery issuer")
        sys.exit(1)
    print("Issuer comparison: MATCH")
except Exception as exc:
    print(f"Discovery endpoint: FAILED ({type(exc).__name__})")
    sys.exit(1)

try:
    with urllib.request.urlopen(jwks_url, timeout=5) as response:
        jwks = json.load(response)
    key_count = len(jwks.get("keys", []))
    if key_count < 1:
        print("JWKS endpoint: reachable, but no signing keys were returned")
        sys.exit(1)
    print(f"JWKS endpoint: reachable ({key_count} signing key(s))")
except Exception as exc:
    print(f"JWKS endpoint: FAILED ({type(exc).__name__})")
    sys.exit(1)

print("RESULT: OIDC discovery and JWKS endpoint checks passed.")
print("This does not validate a specific browser token; check organization-service logs for its rejection category.")
PY

STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  echo
  echo "OIDC endpoint check failed. Review the values above and the service logs."
  exit "$STATUS"
fi

echo
echo "== Recent identity-service logs (review before sharing) =="
docker compose logs --tail=80 organization-service keycloak
