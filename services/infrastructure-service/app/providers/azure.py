from __future__ import annotations

from typing import Any

from app.providers.common import resource


class AzureDiscoveryError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def discover(connection: dict[str, Any], *, max_resources: int = 10000) -> list[dict[str, Any]]:
    """Search Azure Resource Graph using the platform's managed/workload identity.

    Customer access is expected to be delegated to the platform service principal
    through Azure Lighthouse. No customer client secret is accepted or stored.
    """
    subscription_id = str(connection.get("scope_id") or "")
    tenant_id = str(connection.get("tenant_id") or "")
    if not subscription_id or not tenant_id:
        raise AzureDiscoveryError("azure_connection_incomplete", "Azure subscription and tenant IDs are required")
    try:
        from azure.identity import DefaultAzureCredential
        from azure.mgmt.resourcegraph import ResourceGraphClient
        from azure.mgmt.resourcegraph.models import QueryRequest, QueryRequestOptions
    except ImportError as exc:  # pragma: no cover - dependency installation failure
        raise AzureDiscoveryError("azure_sdk_unavailable", "Azure discovery SDK is not installed") from exc
    try:
        credential = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        client = ResourceGraphClient(credential)
        # Stable ordering and skip-token pagination avoid silently dropping resources
        # after Azure Resource Graph's 1,000-row response maximum.
        query = (
            "Resources | project id, name, type, location, resourceGroup, subscriptionId, tags "
            f"| where subscriptionId =~ '{subscription_id}' | order by id asc"
        )
        rows = []
        skip_token = None
        while len(rows) < max_resources:
            options = QueryRequestOptions(result_format="objectArray", top=min(1000, max_resources - len(rows)), skip_token=skip_token)
            request = QueryRequest(subscriptions=[subscription_id], query=query, options=options)
            response = client.resources(request)
            rows.extend(response.data or [])
            skip_token = getattr(response, "skip_token", None)
            if not skip_token:
                truncated = str(getattr(response, "result_truncated", "false")).lower() == "true"
                if truncated and len(rows) < max_resources:
                    raise AzureDiscoveryError("azure_results_truncated", "Azure Resource Graph returned a truncated result without a continuation token")
                break
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        code = getattr(exc, "error", None)
        if status in {401, 403}:
            raise AzureDiscoveryError("azure_access_denied", "Azure Resource Graph access was denied; verify Lighthouse delegation and reader permissions") from exc
        raise AzureDiscoveryError("azure_discovery_failed", f"Azure Resource Graph query failed ({code or status or type(exc).__name__})") from exc

    output = []
    for item in rows:
        tags = item.get("tags") if isinstance(item.get("tags"), dict) else {}
        output.append(resource(
            "azure", str(item.get("type", "azure.resource")), str(item.get("id", "unknown")), str(item.get("name", item.get("id", "Azure resource"))),
            location=item.get("location"), lifecycle_state="present", tags=tags,
            metadata={"resource_group": item.get("resourceGroup"), "subscription_id": item.get("subscriptionId")},
        ))
    return output[:max_resources]
