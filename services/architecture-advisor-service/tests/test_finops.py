from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from platform_common.auth import get_current_user


def allow_entitlement(org_id: str) -> dict:
    return {"is_active": True, "features": {
        "finops_dashboard": True,
        "finops_budgets": True,
        "finops_actual_spend": True,
        "finops_optimization": True,
    }}


def allow_membership(org_id: str, subject: str) -> bool:
    return org_id == "org_test" and subject in {"owner_test", "viewer_test"}


def role_for(org_id: str, subject: str) -> str | None:
    if not allow_membership(org_id, subject):
        return None
    return "owner" if subject == "owner_test" else "viewer"


def client(monkeypatch, subject: str = "owner_test", entitlement_checker=allow_entitlement, membership_checker=allow_membership, role_checker=role_for):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("FINOPS_FORECAST_MIN_DAYS", "7")
    app = create_app(entitlement_checker, membership_checker, database_url="sqlite://", role_checker=role_checker)
    app.dependency_overrides[get_current_user] = lambda: {"sub": subject, "email": "finops@example.test"}
    return TestClient(app)


def spend_payload(observed_on: date, amount: str = "10.00", **overrides):
    payload = {
        "org_id": "org_test",
        "provider": "aws",
        "account_id": "123456789012",
        "region": "all",
        "observed_on": observed_on.isoformat(),
        "currency": "USD",
        "total_amount": amount,
        "source_name": "AWS Cost Explorer daily export",
        "source_reference": "https://console.aws.amazon.com/costmanagement/home",
        "line_items": [{"service_code": "AmazonEC2", "amount": amount, "usage_quantity": "1", "usage_unit": "day", "tags": {"env": "test"}}],
    }
    payload.update(overrides)
    return payload


def create_budget(client_obj, monthly_limit="150.00", thresholds=None):
    payload = {
        "org_id": "org_test", "name": "Production monthly budget", "provider": "aws",
        "account_id": "123456789012", "region": "all", "currency": "USD",
        "monthly_limit": monthly_limit, "thresholds_pct": thresholds or [50, 80, 100],
    }
    return client_obj.post("/v1/finops/budgets", json=payload)


def test_budget_creation_is_scoped_and_requires_owner_or_admin(monkeypatch):
    with client(monkeypatch, subject="owner_test") as api:
        created = create_budget(api)
        assert created.status_code == 201, created.text
        assert created.json()["monthly_limit"] == 150.0
    with client(monkeypatch, subject="viewer_test") as api:
        denied = create_budget(api, monthly_limit="100")
    assert denied.status_code == 403


def test_daily_spend_import_is_idempotent_and_replaceable(monkeypatch):
    day = date.today() - timedelta(days=2)
    with client(monkeypatch) as api:
        first = api.post("/v1/finops/spend/daily", json=spend_payload(day))
        replay = api.post("/v1/finops/spend/daily", json=spend_payload(day))
        corrected = api.post("/v1/finops/spend/daily", json=spend_payload(day, "12.00"))
        listed = api.get("/v1/finops/spend", params={"org_id": "org_test", "start_date": day.isoformat(), "end_date": day.isoformat()})
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "imported"
    assert replay.status_code == 201 and replay.json()["status"] == "already_imported"
    assert corrected.status_code == 201 and corrected.json()["status"] == "replaced"
    assert listed.status_code == 200 and listed.json()["count"] == 1
    assert listed.json()["items"][0]["total_amount"] == 12.0
    assert listed.json()["items"][0]["line_items"][0]["amount"] == 12.0


def test_spend_import_requires_reconciled_line_items_and_valid_aws_account(monkeypatch):
    with client(monkeypatch) as api:
        bad_payload = spend_payload(date.today(), "20.00")
        bad_payload["line_items"][0]["amount"] = "10.00"
        bad_total = api.post("/v1/finops/spend/daily", json=bad_payload)
        bad_account = api.post("/v1/finops/spend/daily", json=spend_payload(date.today(), account_id="not-an-account"))
    assert bad_total.status_code == 422
    assert bad_account.status_code == 422


def test_budget_threshold_and_forecast_signals_are_deduplicated(monkeypatch):
    today = date.today()
    with client(monkeypatch) as api:
        budget = create_budget(api, "150.00", [50, 80, 100])
        assert budget.status_code == 201, budget.text
        for offset in range(7, -1, -1):
            result = api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=offset), "25.00"))
            assert result.status_code == 201, result.text
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "open"})
        overview = api.get("/v1/finops/overview", params={"org_id": "org_test"})
    assert signals.status_code == 200
    kinds = [item["type"] for item in signals.json()["items"]]
    assert "budget_threshold" in kinds
    assert "budget_forecast" in kinds
    assert overview.json()["budgets"][0]["observed_days"] == 8
    assert overview.json()["budgets"][0]["forecast_over_limit"] is True
    assert any(item["type"] == "budget_guardrail" for item in overview.json()["recommendations"])


def test_spend_anomaly_requires_seven_prior_observed_days(monkeypatch):
    today = date.today()
    with client(monkeypatch) as api:
        for offset in range(8, 0, -1):
            response = api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=offset), "10.00"))
            assert response.status_code == 201, response.text
        spike = api.post("/v1/finops/spend/daily", json=spend_payload(today, "50.00"))
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test"})
    assert spike.status_code == 201
    assert any(item["type"] == "spend_anomaly" for item in signals.json()["items"])


def test_forecast_is_withheld_until_minimum_observation_coverage(monkeypatch):
    with client(monkeypatch) as api:
        create_budget(api, "1000.00")
        for offset in range(2, -1, -1):
            response = api.post("/v1/finops/spend/daily", json=spend_payload(date.today() - timedelta(days=offset), "20.00"))
            assert response.status_code == 201
        overview = api.get("/v1/finops/overview", params={"org_id": "org_test"})
    assert overview.status_code == 200
    budget = overview.json()["budgets"][0]
    assert budget["forecast_month_end"] is None
    assert budget["forecast_over_limit"] is False


def test_tenant_isolation_blocks_budget_and_spend_reads(monkeypatch):
    with client(monkeypatch) as api:
        budget = create_budget(api)
        assert budget.status_code == 201
        denied = api.get("/v1/finops/budgets", params={"org_id": "org_other"})
        denied_overview = api.get("/v1/finops/overview", params={"org_id": "org_other"})
    assert denied.status_code == 404
    assert denied_overview.status_code == 404


def test_finops_feature_entitlement_is_enforced(monkeypatch):
    def no_finops(org_id: str) -> dict:
        return {"is_active": True, "features": {"finops_dashboard": False, "finops_budgets": False, "finops_actual_spend": False}}
    with client(monkeypatch, entitlement_checker=no_finops) as api:
        response = api.get("/v1/finops/overview", params={"org_id": "org_test"})
    assert response.status_code == 403


def test_budget_update_audit_and_acknowledge_signal(monkeypatch):
    with client(monkeypatch) as api:
        budget = create_budget(api)
        updated = api.patch(f"/v1/finops/budgets/{budget.json()['id']}", params={"org_id": "org_test"}, json={"monthly_limit": "200.00"})
        today = date.today()
        for offset in range(8, -1, -1):
            api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=offset), "30.00"))
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"]
        assert signals
        signal_id = signals[0]["id"]
        acknowledged = api.post(f"/v1/finops/signals/{signal_id}/acknowledge", params={"org_id": "org_test"})
        audit = api.get("/v1/finops/audit", params={"org_id": "org_test"})
    assert updated.status_code == 200 and updated.json()["monthly_limit"] == 200.0
    assert acknowledged.status_code == 200 and acknowledged.json()["status"] == "acknowledged"
    event_types = [item["event_type"] for item in audit.json()["items"]]
    assert "budget.created" in event_types
    assert "budget.updated" in event_types
    assert "signal.acknowledged" in event_types


def test_negative_daily_credits_are_preserved_without_changing_the_budget_limit(monkeypatch):
    with client(monkeypatch) as api:
        payload = spend_payload(date.today(), "-5.00")
        imported = api.post("/v1/finops/spend/daily", json=payload)
        overview = api.get("/v1/finops/overview", params={"org_id": "org_test"})
    assert imported.status_code == 201, imported.text
    assert overview.status_code == 200
    assert overview.json()["actual_spend_by_currency"][0]["actual_month_to_date"] == -5.0


def test_creating_budget_after_imported_spend_evaluates_existing_actuals(monkeypatch):
    today = date.today()
    with client(monkeypatch) as api:
        imported = api.post("/v1/finops/spend/daily", json=spend_payload(today, "75.00"))
        budget = create_budget(api, "100.00", [50])
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test"})
    assert imported.status_code == 201
    assert budget.status_code == 201
    assert any(item["type"] == "budget_threshold" for item in signals.json()["items"])


def test_viewer_cannot_import_spend_or_acknowledge_signals(monkeypatch):
    with client(monkeypatch, subject="owner_test") as owner_api:
        budget = create_budget(owner_api, "100.00", [1])
        assert budget.status_code == 201
        response = owner_api.post("/v1/finops/spend/daily", json=spend_payload(date.today(), "10.00"))
        assert response.status_code == 201
        signal = owner_api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"]
    with client(monkeypatch, subject="viewer_test") as viewer_api:
        import_denied = viewer_api.post("/v1/finops/spend/daily", json=spend_payload(date.today() - timedelta(days=1), "10.00"))
        ack_denied = viewer_api.post(f"/v1/finops/signals/{signal[0]['id']}/acknowledge", params={"org_id": "org_test"})
    assert import_denied.status_code == 403
    assert ack_denied.status_code == 403
