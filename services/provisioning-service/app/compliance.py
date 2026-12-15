from __future__ import annotations

from typing import Any

SUPPORTED_PROVIDERS = frozenset({"aws", "azure", "gcp"})
SUPPORTED_TEMPLATES = frozenset({
    "private_s3_bucket",
    "private_ecr_repository",
    "secure_azure_storage_account",
    "azure_container_registry",
    "secure_gcp_storage_bucket",
    "gcp_artifact_registry",
})

RULE_CATALOG: tuple[dict[str, str], ...] = (
    {
        "rule_id": "BYOC-IDENTITY-001",
        "title": "Verified cloud identity",
        "category": "identity",
        "severity": "high",
        "description": "The registered cloud target must remain verified before managed operations are considered healthy.",
    },
    {
        "rule_id": "BYOC-PLATFORM-001",
        "title": "Supported cloud provider",
        "category": "platform",
        "severity": "critical",
        "description": "The target must use a supported AWS, Azure or Google Cloud provider adapter.",
    },
    {
        "rule_id": "BYOC-IAC-001",
        "title": "Approved infrastructure template",
        "category": "configuration",
        "severity": "high",
        "description": "Managed stacks must use a curated, versioned BYOC template.",
    },
    {
        "rule_id": "BYOC-LIFECYCLE-001",
        "title": "Healthy deployment lifecycle",
        "category": "operations",
        "severity": "high",
        "description": "A managed stack should be deployed and not awaiting reconciliation.",
    },
    {
        "rule_id": "BYOC-SECRETS-001",
        "title": "No secret-shaped input fields",
        "category": "secrets",
        "severity": "critical",
        "description": "Secret material must not be placed in ordinary stack input JSON.",
    },
    {
        "rule_id": "BYOC-DRIFT-001",
        "title": "Terraform drift posture",
        "category": "configuration",
        "severity": "high",
        "description": "A completed refresh-only drift assessment should report no unmanaged changes.",
    },
)

_SECRET_KEY_MARKERS = (
    "password", "passwd", "secret", "token", "private_key", "privatekey",
    "client_secret", "access_key", "credential", "api_key", "apikey",
)
_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def _count_secret_shaped_keys(value: Any, *, max_nodes: int = 500, max_depth: int = 8) -> int:
    """Count suspicious *key names* only; never inspect or return their values."""
    count = 0
    visited = 0

    def walk(node: Any, depth: int) -> None:
        nonlocal count, visited
        if depth > max_depth or visited >= max_nodes:
            return
        if isinstance(node, dict):
            for key, child in node.items():
                visited += 1
                key_text = str(key).lower()
                if any(marker in key_text for marker in _SECRET_KEY_MARKERS):
                    count += 1
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
                if visited >= max_nodes:
                    break
        elif isinstance(node, list):
            for child in node[:max_nodes - visited]:
                visited += 1
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
                if visited >= max_nodes:
                    break

    walk(value, 0)
    return count


def evaluate_compliance(
    *,
    target: Any,
    stack: Any,
    drift_status: str | None,
    drift_risk: str | None,
    drift_count: int | None,
) -> dict[str, Any]:
    """Evaluate deterministic control-plane checks using metadata only.

    This is not a cloud-native CSPM scan or a regulatory certification. Provider
    configuration evidence comes from the existing read-only Terraform refresh-only
    assessment; other checks inspect registered BYOC metadata and template inputs.
    """
    provider = str(getattr(target, "provider", "unknown")).lower()
    template_key = str(getattr(stack, "template_key", "unknown"))
    stack_status = str(getattr(stack, "status", "unknown"))
    target_status = str(getattr(target, "status", "unknown"))
    inputs = getattr(stack, "inputs_json", {}) or {}
    secret_key_count = _count_secret_shaped_keys(inputs)

    checks: list[dict[str, Any]] = []

    def add(rule_id: str, status: str, severity: str, summary: str, evidence: dict[str, Any] | None = None) -> None:
        checks.append({
            "rule_id": rule_id,
            "status": status,
            "severity": severity,
            "summary": summary,
            "evidence": evidence or {},
        })

    add(
        "BYOC-IDENTITY-001",
        "pass" if target_status == "verified" else "fail",
        "high",
        "Cloud target identity is verified." if target_status == "verified" else "Cloud target is not currently verified.",
        {"target_status": target_status},
    )
    add(
        "BYOC-PLATFORM-001",
        "pass" if provider in SUPPORTED_PROVIDERS else "fail",
        "critical",
        "Cloud provider is supported." if provider in SUPPORTED_PROVIDERS else "Cloud provider is not supported by this release.",
        {"provider": provider},
    )
    add(
        "BYOC-IAC-001",
        "pass" if template_key in SUPPORTED_TEMPLATES else "fail",
        "high",
        "Stack uses a curated BYOC template." if template_key in SUPPORTED_TEMPLATES else "Stack template is not in the approved v0.18.0 template set.",
        {"template_key": template_key},
    )
    lifecycle_status = "pass" if stack_status == "deployed" else "fail"
    lifecycle_severity = "critical" if stack_status == "reconciliation_required" else "high"
    add(
        "BYOC-LIFECYCLE-001",
        lifecycle_status,
        lifecycle_severity,
        "Stack lifecycle is deployed." if stack_status == "deployed" else "Stack is not in the healthy deployed state.",
        {"stack_status": stack_status},
    )
    add(
        "BYOC-SECRETS-001",
        "pass" if secret_key_count == 0 else "fail",
        "critical",
        "No secret-shaped keys were found in stack inputs." if secret_key_count == 0 else "Potential secret-bearing input keys were found; values were not inspected or stored.",
        {"suspicious_key_count": secret_key_count},
    )

    if drift_status is None:
        drift_check_status = "warn"
        drift_severity = "medium"
        drift_summary = "A fresh Terraform refresh-only drift assessment was not available for this stack."
    elif int(drift_count or 0) == 0 and drift_status in {"no_drift", "succeeded"}:
        drift_check_status = "pass"
        drift_severity = "high"
        drift_summary = "The latest refresh-only assessment reported no drift."
    elif int(drift_count or 0) > 0:
        drift_risk = str(drift_risk or "medium").lower()
        drift_severity = drift_risk if drift_risk in _SEVERITY_RANK else "high"
        drift_check_status = "fail" if _SEVERITY_RANK[drift_severity] >= _SEVERITY_RANK["high"] else "warn"
        drift_summary = "The refresh-only assessment reported infrastructure drift."
    else:
        drift_check_status = "warn"
        drift_severity = "medium"
        drift_summary = "The drift assessment did not complete with a clean result."
    add(
        "BYOC-DRIFT-001", drift_check_status, drift_severity, drift_summary,
        {"drift_status": drift_status or "unavailable", "drift_count": max(0, int(drift_count or 0)), "drift_risk": drift_risk or "unknown"},
    )

    passed = sum(item["status"] == "pass" for item in checks)
    warned = sum(item["status"] == "warn" for item in checks)
    failed = sum(item["status"] == "fail" for item in checks)
    score = round((passed + (0.5 * warned)) * 100 / len(checks)) if checks else 0
    status = "non_compliant" if failed else "attention_required" if warned else "compliant"
    risk = max((item["severity"] for item in checks if item["status"] != "pass"), key=lambda value: _SEVERITY_RANK.get(value, 0), default="none")
    return {
        "status": status,
        "posture_score": score,
        "risk_level": risk,
        "checks": checks,
        "passed_count": passed,
        "warned_count": warned,
        "failed_count": failed,
        "check_count": len(checks),
        "read_only": True,
        "scope": "byoc_managed_stack_metadata_and_terraform_refresh_only_drift",
    }
