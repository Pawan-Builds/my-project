from __future__ import annotations

from typing import Any

DEFAULT_POLICY: dict[str, Any] = {
    "critical_on_destroy_drift": True,
    "critical_on_replace_drift": True,
    "require_review_for_sensitive_resources": True,
    "require_acknowledgement_for_drift": True,
}

# Static classification avoids evaluating customer-provided regex or executable policy code.
SENSITIVE_RESOURCE_MARKERS = (
    "iam", "role", "policy", "permission", "firewall", "network", "security_group",
    "security_rule", "kms", "key_vault", "keyvault", "service_account", "project_iam",
    "rbac", "role_assignment", "storage_account", "bucket_iam",
)


def normalize_policy(value: dict[str, Any] | None) -> dict[str, Any]:
    value = value or {}
    if not isinstance(value, dict):
        raise ValueError("Governance policy must be an object")
    unknown = set(value) - set(DEFAULT_POLICY)
    if unknown:
        raise ValueError("Unsupported governance policy keys: " + ", ".join(sorted(unknown)))
    result = dict(DEFAULT_POLICY)
    for key, flag in value.items():
        if not isinstance(flag, bool):
            raise ValueError(f"Governance policy setting {key} must be a boolean")
        result[key] = flag
    return result


def _resource_severity(resource_type: str, actions: list[str], policy: dict[str, Any]) -> tuple[str, str, str]:
    action_set = set(actions)
    sensitive = any(marker in resource_type.lower() for marker in SENSITIVE_RESOURCE_MARKERS)
    if {"create", "delete"}.issubset(action_set):
        return ("critical" if policy["critical_on_replace_drift"] else "high", "replacement_drift", "A managed resource appears to require replacement outside the approved BYOC lifecycle.")
    if "delete" in action_set or "destroy" in action_set:
        return ("critical" if policy["critical_on_destroy_drift"] else "high", "destroy_drift", "A managed resource appears to have been deleted outside the approved BYOC lifecycle.")
    if sensitive and policy["require_review_for_sensitive_resources"]:
        return ("high", "sensitive_resource_drift", "A security-sensitive resource changed outside the approved BYOC lifecycle and requires administrator review.")
    return ("medium", "configuration_drift", "A managed resource differs from the last recorded Terraform state.")


def evaluate_drift(resource_drift: list[dict[str, Any]], policy_value: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], str]:
    policy = normalize_policy(policy_value)
    findings: list[dict[str, Any]] = []
    for item in resource_drift:
        address = str(item.get("address") or "unknown")[:512]
        resource_type = str(item.get("type") or "unknown")[:128]
        raw_actions = item.get("actions") or []
        actions = [str(action)[:24] for action in raw_actions if isinstance(action, str)][:8]
        severity, policy_key, description = _resource_severity(resource_type, actions, policy)
        findings.append({
            "policy_key": policy_key,
            "severity": severity,
            "resource_address": address,
            "resource_type": resource_type,
            "actions": actions,
            "summary": description,
        })
    rank = {"none": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    risk = max((item["severity"] for item in findings), key=lambda item: rank[item], default="none")
    return findings, risk


def safe_drift_items(terraform_json: dict[str, Any]) -> list[dict[str, Any]]:
    """Return metadata-only drift records; never persist before/after values from Terraform JSON."""
    source = terraform_json.get("resource_drift")
    if not isinstance(source, list):
        source = []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in source:
        if not isinstance(item, dict):
            continue
        change = item.get("change") if isinstance(item.get("change"), dict) else {}
        actions = change.get("actions") if isinstance(change.get("actions"), list) else []
        actions = [str(action)[:24] for action in actions if isinstance(action, str)]
        if not actions or actions in ([], ["no-op"]):
            continue
        address = str(item.get("address") or "")[:512]
        if not address or address in seen:
            continue
        seen.add(address)
        result.append({
            "address": address,
            "type": str(item.get("type") or "unknown")[:128],
            "actions": actions[:8],
        })
    return result
