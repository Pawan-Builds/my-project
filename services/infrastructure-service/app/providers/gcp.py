from __future__ import annotations

from typing import Any

from app.providers.common import resource


class GcpDiscoveryError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def discover(connection: dict[str, Any], *, max_resources: int = 10000) -> list[dict[str, Any]]:
    """Search Google Cloud Asset Inventory using ADC / Workload Identity Federation."""
    project_id = str(connection.get("scope_id") or "")
    if not project_id:
        raise GcpDiscoveryError("gcp_connection_incomplete", "GCP project ID is required")
    try:
        import google.auth
        from google.api_core.exceptions import Forbidden, PermissionDenied, Unauthorized
        from google.cloud import asset_v1
        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        client = asset_v1.AssetServiceClient(credentials=credentials)
        pager = client.search_all_resources(
            request={"scope": f"projects/{project_id}", "page_size": min(max_resources, 500)}
        )
        rows = []
        for item in pager:
            rows.append(item)
            if len(rows) >= max_resources:
                break
    except ImportError as exc:  # pragma: no cover
        raise GcpDiscoveryError("gcp_sdk_unavailable", "Google Cloud Asset SDK is not installed") from exc
    except Exception as exc:
        name = type(exc).__name__
        if name in {"Forbidden", "PermissionDenied", "Unauthorized"}:
            raise GcpDiscoveryError("gcp_access_denied", "Cloud Asset Inventory access was denied; grant read-only searchAllResources permission") from exc
        raise GcpDiscoveryError("gcp_discovery_failed", f"Cloud Asset Inventory query failed ({name})") from exc

    output = []
    for item in rows:
        labels = dict(item.labels) if getattr(item, "labels", None) else {}
        output.append(resource(
            "gcp", str(getattr(item, "asset_type", "gcp.resource")), str(getattr(item, "name", "unknown")),
            str(getattr(item, "display_name", "") or getattr(item, "name", "GCP resource")),
            location=getattr(item, "location", None), lifecycle_state="present", tags=labels,
            metadata={"project": project_id, "folders": list(getattr(item, "folders", []) or [])[:10]},
        ))
    return output[:max_resources]
