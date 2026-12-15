#!/usr/bin/env python3
"""Idempotently attach Keycloak's built-in `basic` scope to the BYOC dashboard client.

Uses only Python's standard library. Reads credentials from environment variables;
never prints or persists the admin token or password.
"""
from __future__ import annotations

import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def request_json(url: str, *, method: str = "GET", data: bytes | None = None,
                 token: str | None = None) -> tuple[int, object | None]:
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15) as response:
            raw = response.read()
            if not raw:
                return response.status, None
            return response.status, json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        body = exc.read(1024).decode("utf-8", "replace")
        raise RuntimeError(f"Keycloak API returned HTTP {exc.code}: {body}") from None
    except URLError as exc:
        raise RuntimeError(f"Could not reach Keycloak: {exc.reason}") from None


def main() -> int:
    base = os.getenv("KEYCLOAK_BASE_URL", "http://localhost:8088").rstrip("/")
    realm = os.getenv("KEYCLOAK_REALM", "byoc-local")
    client_id = os.getenv("OIDC_CLIENT_ID", "byoc-dashboard")
    admin_user = os.getenv("KEYCLOAK_ADMIN")
    admin_password = os.getenv("KEYCLOAK_ADMIN_PASSWORD")

    if not admin_user or not admin_password:
        print("Set KEYCLOAK_ADMIN and KEYCLOAK_ADMIN_PASSWORD (for example, source your local .env).", file=sys.stderr)
        return 2

    token_url = f"{base}/realms/master/protocol/openid-connect/token"
    form = urlencode({
        "grant_type": "password",
        "client_id": "admin-cli",
        "username": admin_user,
        "password": admin_password,
    }).encode()
    _, token_payload = request_json(token_url, method="POST", data=form)
    if not isinstance(token_payload, dict) or not token_payload.get("access_token"):
        raise RuntimeError("Keycloak did not return an admin access token. Check local bootstrap admin credentials.")
    token = str(token_payload["access_token"])

    realm_url = f"{base}/admin/realms/{realm}"
    _, scope_payload = request_json(f"{realm_url}/client-scopes", token=token)
    scopes = scope_payload if isinstance(scope_payload, list) else []
    basic_scope = next((s for s in scopes if s.get("name") == "basic"), None)
    if not basic_scope or not basic_scope.get("id"):
        raise RuntimeError("The realm has no built-in 'basic' client scope. Do not change JWT validation; inspect Keycloak realm/client-scope setup.")

    _, clients_payload = request_json(
        f"{realm_url}/clients?{urlencode({'clientId': client_id})}", token=token
    )
    clients = clients_payload if isinstance(clients_payload, list) else []
    client = next((c for c in clients if c.get("clientId") == client_id), None)
    if not client or not client.get("id"):
        raise RuntimeError(f"OIDC client '{client_id}' was not found in realm '{realm}'.")

    scopes_url = f"{realm_url}/clients/{client['id']}/default-client-scopes"
    _, current_payload = request_json(scopes_url, token=token)
    current = current_payload if isinstance(current_payload, list) else []
    if any(s.get("id") == basic_scope["id"] for s in current):
        print(f"The 'basic' default client scope is already attached to '{client_id}'. No change needed.")
        return 0

    request_json(
        f"{scopes_url}/{basic_scope['id']}", method="PUT", token=token
    )
    _, verify_payload = request_json(scopes_url, token=token)
    verified = isinstance(verify_payload, list) and any(s.get("id") == basic_scope["id"] for s in verify_payload)
    if not verified:
        raise RuntimeError("Keycloak did not confirm the 'basic' scope assignment.")

    print(f"Successfully attached 'basic' as a default client scope to '{client_id}' in realm '{realm}'.")
    print("Next: sign out of BYOC, sign in again, and verify the new access token includes the 'sub' claim.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
