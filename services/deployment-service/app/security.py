from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx
from fastapi import HTTPException

from app.config import Settings


def hash_agent_token(token: str, pepper: str) -> str:
    return hmac.new(pepper.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def require_internal_key(received: str, configured: str) -> None:
    if not configured or not hmac.compare_digest(received, configured):
        raise HTTPException(status_code=403, detail="Internal service authentication failed")


def remote_membership_checker(settings: Settings, org_id: str, subject: str) -> dict[str, Any] | None:
    try:
        response = httpx.get(
            f"{settings.organization_service_url}/v1/internal/organizations/{org_id}/members/{subject}",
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
            f"{settings.entitlements_url}/v1/entitlements/{org_id}",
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


def remote_pipeline_artifact(settings: Settings, org_id: str, run_id: str) -> dict[str, Any]:
    try:
        response = httpx.get(
            f"{settings.pipeline_service_url}/v1/internal/organizations/{org_id}/pipeline-runs/{run_id}/artifact",
            headers={"X-Internal-Service-Key": settings.internal_service_key}, timeout=8.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Pipeline service is temporarily unavailable") from exc
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Successful build artifact was not found")
    if response.status_code == 409:
        raise HTTPException(status_code=409, detail="The selected pipeline run has not produced a deployable image")
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify the pipeline artifact")
    payload = response.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=502, detail="Pipeline service returned an invalid artifact")
    return payload
