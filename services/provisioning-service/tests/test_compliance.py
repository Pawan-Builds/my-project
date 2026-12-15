from __future__ import annotations

from types import SimpleNamespace

from app.compliance import RULE_CATALOG, evaluate_compliance


def _objects(*, target_status="verified", provider="aws", stack_status="deployed", template="private_s3_bucket", inputs=None):
    target = SimpleNamespace(status=target_status, provider=provider)
    stack = SimpleNamespace(status=stack_status, template_key=template, inputs_json=inputs or {})
    return target, stack


def test_clean_managed_stack_scores_full_posture():
    target, stack = _objects()
    result = evaluate_compliance(
        target=target, stack=stack, drift_status="no_drift", drift_risk="none", drift_count=0,
    )
    assert result["status"] == "compliant"
    assert result["posture_score"] == 100
    assert result["failed_count"] == 0
    assert result["warned_count"] == 0
    assert result["read_only"] is True


def test_secret_shaped_input_key_fails_without_exposing_value():
    sentinel = "never-return-this-secret-value"
    target, stack = _objects(inputs={"nested": {"client_secret": sentinel}})
    result = evaluate_compliance(
        target=target, stack=stack, drift_status="no_drift", drift_risk="none", drift_count=0,
    )
    secret_check = next(item for item in result["checks"] if item["rule_id"] == "BYOC-SECRETS-001")
    assert secret_check["status"] == "fail"
    assert secret_check["evidence"] == {"suspicious_key_count": 1}
    assert sentinel not in str(result)
    assert result["status"] == "non_compliant"


def test_unverified_target_and_reconciliation_state_are_high_risk():
    target, stack = _objects(target_status="verification_failed", stack_status="reconciliation_required")
    result = evaluate_compliance(
        target=target, stack=stack, drift_status=None, drift_risk="unknown", drift_count=None,
    )
    by_id = {item["rule_id"]: item for item in result["checks"]}
    assert by_id["BYOC-IDENTITY-001"]["status"] == "fail"
    assert by_id["BYOC-LIFECYCLE-001"]["severity"] == "critical"
    assert by_id["BYOC-DRIFT-001"]["status"] == "warn"
    assert result["status"] == "non_compliant"


def test_detected_critical_drift_fails_posture():
    target, stack = _objects()
    result = evaluate_compliance(
        target=target, stack=stack, drift_status="drift_detected", drift_risk="critical", drift_count=1,
    )
    drift_check = next(item for item in result["checks"] if item["rule_id"] == "BYOC-DRIFT-001")
    assert drift_check["status"] == "fail"
    assert drift_check["severity"] == "critical"


def test_rule_catalog_is_versioned_and_unique():
    ids = [item["rule_id"] for item in RULE_CATALOG]
    assert len(ids) == len(set(ids))
    assert len(ids) >= 5
    assert all(item["title"] and item["description"] for item in RULE_CATALOG)
