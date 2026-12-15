from __future__ import annotations

import hashlib
import hmac
import re
from urllib.parse import quote
from typing import Any

import httpx
from fastapi import HTTPException

from app.config import Settings


def remote_membership_checker(settings: Settings, org_id: str, subject: str) -> dict[str, Any] | None:
    try:
        response = httpx.get(
            f"{settings.organization_service_url}/v1/internal/organizations/{quote(org_id, safe='')}/members/{quote(subject, safe='')}",
            headers={"X-Internal-Service-Key": settings.internal_service_key}, timeout=4.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Organization service is temporarily unavailable") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify organization membership")
    payload = response.json()
    return payload if isinstance(payload, dict) else None


def remote_entitlement_checker(settings: Settings, org_id: str) -> dict[str, Any]:
    try:
        response = httpx.get(
            f"{settings.entitlements_url}/v1/entitlements/{quote(org_id, safe='')}",
            headers={"X-Internal-Service-Key": settings.internal_service_key}, timeout=4.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Entitlements service is temporarily unavailable") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    payload = response.json()
    if not isinstance(payload, dict) or not payload.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    return payload


def require_feature(settings: Settings, org_id: str, checker=None) -> dict[str, Any]:
    value = checker(org_id) if checker else remote_entitlement_checker(settings, org_id)
    if not value.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if not value.get("features", {}).get("infrastructure_provisioning", False):
        raise HTTPException(status_code=403, detail="Infrastructure provisioning is not included in this entitlement")
    return value


def request_fingerprint(payload: dict) -> str:
    import json
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def hash_lease(value: str, pepper: str) -> str:
    return hmac.new(pepper.encode(), value.encode(), hashlib.sha256).hexdigest()


def safe_error(value: str | None, limit: int = 1000) -> str | None:
    if not value:
        return None
    text = re.sub(r"(?i)(authorization|password|secret|token|private[_ -]?key)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", str(value))
    text = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", text)
    return text.replace("\x00", "")[:limit]
