from __future__ import annotations

from typing import Any


def resource(
    provider: str, resource_type: str, resource_id: str, name: str, *,
    region: str | None = None, location: str | None = None,
    lifecycle_state: str | None = None, tags: dict[str, str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "provider": provider,
        "resource_type": resource_type[:160],
        "resource_id": resource_id[:1024],
        "name": (name or resource_id)[:255],
        "region": (region or "")[:128] or None,
        "location": (location or "")[:255] or None,
        "lifecycle_state": (lifecycle_state or "")[:64] or None,
        "tags": _safe_tags(tags or {}),
        "metadata": _safe_metadata(metadata or {}),
    }


def _safe_tags(tags: dict[str, Any]) -> dict[str, str]:
    output: dict[str, str] = {}
    for key, value in list(tags.items())[:40]:
        k = str(key)[:128]
        if any(part in k.lower() for part in ("secret", "password", "token", "credential", "private", "key-material")):
            continue
        if isinstance(value, (str, int, float, bool)):
            output[k] = str(value)[:256]
    return output


def _safe_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    output: dict[str, Any] = {}
    for key, value in list(metadata.items())[:24]:
        k = str(key)[:128]
        lower = k.lower()
        if any(part in lower for part in ("secret", "password", "token", "credential", "private", "user_data", "environment", "env_vars", "access_key")):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            output[k] = str(value)[:512] if isinstance(value, str) else value
        elif isinstance(value, list):
            output[k] = [str(x)[:128] for x in value[:20] if isinstance(x, (str, int, float, bool))]
    return output
