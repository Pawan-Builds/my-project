from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta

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


def client(monkeypatch, subject: str = "owner_test", entitlement_checker=allow_entitlement, membership_checker=allow_membership, role_checker=role_for, today_provider=None):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("FINOPS_FORECAST_MIN_DAYS", "7")
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "unit-test-internal-service-key")
    app = create_app(entitlement_checker, membership_checker, database_url="sqlite://", role_checker=role_checker)
    if today_provider is not None:
        app.state.finops_today_provider = today_provider
    app.dependency_overrides[get_current_user] = lambda: {"sub": subject, "email": "finops@example.test"}
    return TestClient(app)


def stable_reporting_day() -> date:
    """Choose day 15 in a non-future month, keeping test observations month-local."""
    current = date.today()
    if current.day >= 15:
        return current.replace(day=15)
    previous_month_end = current.replace(day=1) - timedelta(days=1)
    return previous_month_end.replace(day=15)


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
    # Keep all observations in one reporting month, regardless of the machine date.
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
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
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
        budget = create_budget(api)
        updated = api.patch(f"/v1/finops/budgets/{budget.json()['id']}", params={"org_id": "org_test"}, json={"monthly_limit": "200.00"})
        for offset in range(8, -1, -1):
            api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=offset), "30.00"))
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"]
        assert signals
        signal_id = signals[0]["id"]
        acknowledged = api.post(f"/v1/finops/signals/{signal_id}/acknowledge", params={"org_id": "org_test"})
        paused = api.patch(f"/v1/finops/budgets/{budget.json()['id']}", params={"org_id": "org_test"}, json={"active": False})
        resolved = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "resolved"})
        audit = api.get("/v1/finops/audit", params={"org_id": "org_test"})
    assert updated.status_code == 200 and updated.json()["monthly_limit"] == 200.0
    assert acknowledged.status_code == 200 and acknowledged.json()["status"] == "acknowledged"
    assert paused.status_code == 200 and paused.json()["active"] is False
    assert any(item["id"] == signal_id for item in resolved.json()["items"])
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


def test_azure_and_gcp_provider_exports_match_the_daily_import_contract(monkeypatch):
    day = date.today() - timedelta(days=1)
    with client(monkeypatch) as api:
        azure_payload = spend_payload(
            day, "15.00", provider="azure",
            account_id="12345678-1234-1234-1234-123456789abc",
            source_name="Azure Cost Management PreTaxCost",
            source_reference="https://portal.azure.com/",
        )
        gcp_payload = spend_payload(
            day, "25.00", provider="gcp", account_id="billing-project", region="us-central1",
            source_name="Google Cloud Billing BigQuery net cost (cost plus credits)",
            source_reference="https://console.cloud.google.com/bigquery?project=billing-project",
        )
        azure_result = api.post("/v1/finops/spend/daily", json=azure_payload)
        gcp_result = api.post("/v1/finops/spend/daily", json=gcp_payload)
    assert azure_result.status_code == 201, azure_result.text
    assert gcp_result.status_code == 201, gcp_result.text
    assert azure_result.json()["status"] == "imported"
    assert gcp_result.json()["status"] == "imported"


def test_budget_period_excludes_previous_month_at_month_boundary(monkeypatch):
    today = date.today().replace(day=1)
    previous_month_end = today - timedelta(days=1)
    with client(monkeypatch, today_provider=lambda: today) as api:
        create_budget(api, "1000.00", [50])
        for observed_on in (previous_month_end - timedelta(days=1), previous_month_end, today):
            response = api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "20.00"))
            assert response.status_code == 201, response.text
        overview = api.get("/v1/finops/overview", params={"org_id": "org_test"})

    assert overview.status_code == 200
    budget = overview.json()["budgets"][0]
    assert budget["period_start"] == today.isoformat()
    assert budget["period_end"] == today.isoformat()
    assert budget["actual_month_to_date"] == 20.0
    assert budget["observed_days"] == 1
    assert budget["forecast_month_end"] is None


def test_budget_signals_resolve_after_correction_and_reopen_when_retriggered(monkeypatch):
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
        created = create_budget(api, "100.00", [50, 80, 100])
        assert created.status_code == 201, created.text
        observed_days = [today - timedelta(days=offset) for offset in range(7, -1, -1)]
        for observed_on in observed_days:
            result = api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "20.00"))
            assert result.status_code == 201, result.text
        initial = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"]
        initial_budget_signals = [item for item in initial if item["type"].startswith("budget_")]
        assert len(initial_budget_signals) == 4

        for observed_on in observed_days:
            corrected = api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "1.00"))
            assert corrected.status_code == 201, corrected.text
        resolved_response = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "resolved"})
        resolved = [item for item in resolved_response.json()["items"] if item["type"].startswith("budget_")]

        retriggered = api.post("/v1/finops/spend/daily", json=spend_payload(observed_days[-1], "120.00"))
        assert retriggered.status_code == 201, retriggered.text
        reopened_response = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "open"})
        reopened = [item for item in reopened_response.json()["items"] if item["type"].startswith("budget_")]

    assert len(resolved) == 4
    assert {item["status"] for item in resolved} == {"resolved"}
    assert len(reopened) == 4
    assert {item["id"] for item in reopened} == {item["id"] for item in initial_budget_signals}
    assert {item["status"] for item in reopened} == {"open"}


def test_signal_refresh_updates_evidence_without_duplicating_or_dropping_ack(monkeypatch):
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
        created = create_budget(api, "100.00", [50])
        assert created.status_code == 201, created.text
        first = api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=1), "60.00"))
        assert first.status_code == 201, first.text
        signal = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"][0]
        acknowledged = api.post(
            f"/v1/finops/signals/{signal['id']}/acknowledge", params={"org_id": "org_test"}
        )
        assert acknowledged.status_code == 200, acknowledged.text
        second = api.post("/v1/finops/spend/daily", json=spend_payload(today, "10.00"))
        signals = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"]

    assert second.status_code == 201, second.text
    assert len(signals) == 1
    assert signals[0]["id"] == signal["id"]
    assert signals[0]["status"] == "acknowledged"
    assert float(signals[0]["details"]["actual_month_to_date"]) == 70.0


def test_resolved_signal_cannot_be_acknowledged(monkeypatch):
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
        create_budget(api, "100.00", [50])
        observed_on = today - timedelta(days=1)
        api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "60.00"))
        signal = api.get("/v1/finops/signals", params={"org_id": "org_test"}).json()["items"][0]
        api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "10.00"))
        response = api.post(
            f"/v1/finops/signals/{signal['id']}/acknowledge", params={"org_id": "org_test"}
        )

    assert response.status_code == 409
    assert "resolved" in response.json()["detail"].lower()


def test_removing_budget_threshold_resolves_obsolete_threshold_signals(monkeypatch):
    today = stable_reporting_day()
    with client(monkeypatch, today_provider=lambda: today) as api:
        created = create_budget(api, "100.00", [50, 80, 100])
        assert created.status_code == 201, created.text
        imported = api.post("/v1/finops/spend/daily", json=spend_payload(today, "110.00"))
        assert imported.status_code == 201, imported.text
        updated = api.patch(
            f"/v1/finops/budgets/{created.json()['id']}",
            params={"org_id": "org_test"},
            json={"thresholds_pct": [50]},
        )
        open_signals = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "open"}).json()["items"]
        resolved_signals = api.get("/v1/finops/signals", params={"org_id": "org_test", "status": "resolved"}).json()["items"]

    assert updated.status_code == 200, updated.text
    assert [item["details"]["threshold_pct"] for item in open_signals if item["type"] == "budget_threshold"] == [50]
    resolved_thresholds = {
        item["details"]["threshold_pct"] for item in resolved_signals if item["type"] == "budget_threshold"
    }
    assert resolved_thresholds == {80, 100}


def test_spend_csv_export_is_tenant_scoped_audited_and_spreadsheet_safe(monkeypatch):
    observed_on = date.today() - timedelta(days=1)
    payload = spend_payload(observed_on, "12.50")
    payload["source_name"] = '=HYPERLINK("https://attacker.invalid","open")'
    payload["line_items"][0]["tags"] = {"note": "=1+1", "env": "production"}
    with client(monkeypatch) as api:
        imported = api.post("/v1/finops/spend/daily", json=payload)
        response = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_test", "start_date": observed_on.isoformat(), "end_date": observed_on.isoformat(),
        })
        denied = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_other", "start_date": observed_on.isoformat(), "end_date": observed_on.isoformat(),
        })
        audit = api.get("/v1/finops/audit", params={"org_id": "org_test"})

    assert imported.status_code == 201, imported.text
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert 'attachment; filename="byoc-finops-spend-' in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store, max-age=0"
    assert response.headers["x-content-type-options"] == "nosniff"
    content = response.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(content)))
    assert len(rows) == 1
    assert rows[0]["total_amount"] == "12.5000"
    assert rows[0]["source_name"].startswith("'=HYPERLINK(")
    exported_lines = json.loads(rows[0]["line_items_json"])
    assert exported_lines[0]["amount"] == "12.5000"
    assert exported_lines[0]["tags"]["note"] == "=1+1"
    assert denied.status_code == 404
    assert any(item["event_type"] == "spend.exported" for item in audit.json()["items"])


def test_spend_csv_export_rejects_oversized_or_invalid_ranges(monkeypatch):
    observed_on = date.today() - timedelta(days=1)
    monkeypatch.setenv("FINOPS_EXPORT_MAX_OBSERVATIONS", "1")
    with client(monkeypatch) as api:
        first = api.post("/v1/finops/spend/daily", json=spend_payload(observed_on, "10.00"))
        second = api.post("/v1/finops/spend/daily", json=spend_payload(observed_on - timedelta(days=1), "11.00"))
        too_many = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_test",
            "start_date": (observed_on - timedelta(days=1)).isoformat(),
            "end_date": observed_on.isoformat(),
        })
        monkeypatch.setenv("FINOPS_EXPORT_MAX_OBSERVATIONS", "10")
        monkeypatch.setenv("FINOPS_EXPORT_MAX_LINE_ITEMS", "1")
        too_many_lines = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_test",
            "start_date": (observed_on - timedelta(days=1)).isoformat(),
            "end_date": observed_on.isoformat(),
        })
        invalid_range = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_test",
            "start_date": (observed_on - timedelta(days=401)).isoformat(),
            "end_date": observed_on.isoformat(),
        })

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert too_many.status_code == 413
    assert "daily-observation limit" in too_many.json()["detail"]
    assert too_many_lines.status_code == 413
    assert "line-item limit" in too_many_lines.json()["detail"]
    assert invalid_range.status_code == 422


def test_spend_csv_export_requires_finops_entitlement(monkeypatch):
    def no_actual_spend(org_id: str) -> dict:
        return {"is_active": True, "features": {"finops_dashboard": True, "finops_actual_spend": False}}

    day = date.today() - timedelta(days=1)
    with client(monkeypatch, entitlement_checker=no_actual_spend) as api:
        response = api.get("/v1/finops/spend/export.csv", params={
            "org_id": "org_test", "start_date": day.isoformat(), "end_date": day.isoformat(),
        })
    assert response.status_code == 403


def test_cost_allocation_groups_service_account_and_region_with_audit(monkeypatch):
    today = stable_reporting_day()
    line_items = [
        {"service_code": "AmazonEC2", "amount": "70.00", "tags": {"team": "platform", "environment": "production"}},
        {"service_code": "AmazonS3", "amount": "30.00", "tags": {"team": "data", "environment": "production"}},
    ]
    with client(monkeypatch, today_provider=lambda: today) as api:
        imported = api.post("/v1/finops/spend/daily", json=spend_payload(today, "100.00", line_items=line_items))
        service = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "service"})
        account = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "account"})
        region = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "region"})
        audit = api.get("/v1/finops/audit", params={"org_id": "org_test"})

    assert imported.status_code == 201, imported.text
    assert service.status_code == account.status_code == region.status_code == 200
    service_body = service.json()
    assert [(row["dimension_value"], row["amount"]) for row in service_body["groups"]] == [
        ("AmazonEC2", 70.0), ("AmazonS3", 30.0),
    ]
    assert account.json()["groups"] == [{
        "provider": "aws", "currency": "USD", "dimension_value": "123456789012", "amount": 100.0,
    }]
    assert region.json()["groups"][0]["dimension_value"] == "all"
    assert service_body["currency_reconciliation"] == [{
        "currency": "USD", "actual_spend": 100.0, "line_item_allocated": 100.0, "reconciliation_delta": 0.0,
    }]
    assert service_body["observation_count"] == 1
    assert service_body["line_item_count"] == 2
    assert service.headers["cache-control"].startswith("no-store")
    assert any(item["event_type"] == "spend.allocation_reported" for item in audit.json()["items"])


def test_cost_allocation_tag_groups_missing_values_and_validates_tag_key(monkeypatch):
    today = stable_reporting_day()
    line_items = [
        {"service_code": "AmazonEC2", "amount": "70.00", "tags": {"team": "platform"}},
        {"service_code": "AmazonS3", "amount": "30.00", "tags": {"environment": "production"}},
    ]
    with client(monkeypatch, today_provider=lambda: today) as api:
        imported = api.post("/v1/finops/spend/daily", json=spend_payload(today, "100.00", line_items=line_items))
        report = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "tag", "tag_key": "team"})
        missing_key = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "tag"})
        unexpected_key = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "service", "tag_key": "team"})
        invalid_key = api.get("/v1/finops/allocations", params={"org_id": "org_test", "group_by": "tag", "tag_key": " team "})
        invalid_tag_import = api.post("/v1/finops/spend/daily", json=spend_payload(
            today - timedelta(days=1), "1.00",
            line_items=[{"service_code": "AmazonEC2", "amount": "1.00", "tags": {"team": "x" * 257}}],
        ))

    assert imported.status_code == 201, imported.text
    assert report.status_code == 200, report.text
    assert {(row["dimension_value"], row["amount"]) for row in report.json()["groups"]} == {
        ("platform", 70.0), ("(untagged)", 30.0),
    }
    assert report.json()["tag_key"] == "team"
    assert missing_key.status_code == 422
    assert unexpected_key.status_code == 422
    assert invalid_key.status_code == 422
    assert invalid_tag_import.status_code == 422


def test_cost_allocation_keeps_currencies_separate_and_preserves_credits(monkeypatch):
    today = stable_reporting_day()
    usd_payload = spend_payload(today, "100.00")
    eur_payload = spend_payload(today, "-10.00", account_id="123456789013", currency="EUR",
                                line_items=[{"service_code": "AmazonEC2", "amount": "-10.00", "tags": {}}])
    azure_payload = spend_payload(
        today, "20.00", provider="azure", account_id="00000000-0000-4000-8000-000000000000",
        region="eastus", currency="USD",
        line_items=[{"service_code": "AzureStorage", "amount": "20.00", "tags": {}}],
    )
    with client(monkeypatch, today_provider=lambda: today) as api:
        usd = api.post("/v1/finops/spend/daily", json=usd_payload)
        eur = api.post("/v1/finops/spend/daily", json=eur_payload)
        azure = api.post("/v1/finops/spend/daily", json=azure_payload)
        report = api.get("/v1/finops/allocations", params={
            "org_id": "org_test", "group_by": "service", "start_date": today.isoformat(), "end_date": today.isoformat(),
        })
        filtered = api.get("/v1/finops/allocations", params={
            "org_id": "org_test", "group_by": "service", "provider": "aws",
            "start_date": today.isoformat(), "end_date": today.isoformat(),
        })
        azure_filtered = api.get("/v1/finops/allocations", params={
            "org_id": "org_test", "group_by": "service", "provider": "azure",
            "start_date": today.isoformat(), "end_date": today.isoformat(),
        })

    assert usd.status_code == eur.status_code == azure.status_code == 201
    assert report.status_code == filtered.status_code == azure_filtered.status_code == 200
    assert {row["currency"] for row in report.json()["groups"]} == {"USD", "EUR"}
    reconciliation = {row["currency"]: row for row in report.json()["currency_reconciliation"]}
    assert reconciliation["USD"]["actual_spend"] == 120.0
    assert reconciliation["EUR"]["actual_spend"] == -10.0
    assert reconciliation["EUR"]["line_item_allocated"] == -10.0
    assert len(filtered.json()["groups"]) == 2
    assert all(row["provider"] == "aws" for row in filtered.json()["groups"])
    assert [row["dimension_value"] for row in azure_filtered.json()["groups"]] == ["AzureStorage"]


def test_cost_allocation_enforces_ranges_and_line_item_limits(monkeypatch):
    today = stable_reporting_day()
    monkeypatch.setenv("FINOPS_ALLOCATION_MAX_LINE_ITEMS", "1")
    line_items = [
        {"service_code": "AmazonEC2", "amount": "5.00", "tags": {}},
        {"service_code": "AmazonS3", "amount": "5.00", "tags": {}},
    ]
    with client(monkeypatch, today_provider=lambda: today) as api:
        imported = api.post("/v1/finops/spend/daily", json=spend_payload(today, "10.00", line_items=line_items))
        oversized = api.get("/v1/finops/allocations", params={"org_id": "org_test"})
        invalid_range = api.get("/v1/finops/allocations", params={
            "org_id": "org_test", "start_date": today.isoformat(), "end_date": (today - timedelta(days=401)).isoformat(),
        })

    assert imported.status_code == 201, imported.text
    assert oversized.status_code == 413
    assert invalid_range.status_code == 422


def test_cost_allocation_requires_membership_and_actual_spend_entitlement(monkeypatch):
    def no_spend_entitlement(org_id: str) -> dict:
        return {"is_active": True, "features": {"finops_actual_spend": False}}

    with client(monkeypatch, subject="owner_test", entitlement_checker=no_spend_entitlement) as api:
        no_entitlement = api.get("/v1/finops/allocations", params={"org_id": "org_test"})
    with client(monkeypatch, subject="unknown_user") as api:
        no_membership = api.get("/v1/finops/allocations", params={"org_id": "org_test"})

    assert no_entitlement.status_code == 403
    assert no_membership.status_code == 404


def test_internal_change_impact_requires_service_auth_and_checks_budget(monkeypatch):
    today = stable_reporting_day()
    payload = {
        "org_id": "org_test", "provider": "aws", "account_id": "123456789012",
        "region": "all", "currency": "USD", "monthly_cost_delta": "20.00",
    }
    with client(monkeypatch, today_provider=lambda: today) as api:
        for offset in range(7, -1, -1):
            imported = api.post("/v1/finops/spend/daily", json=spend_payload(today - timedelta(days=offset), "10.00"))
            assert imported.status_code == 201, imported.text
        budget = create_budget(api, "200.00")
        assert budget.status_code == 201, budget.text
        denied = api.post("/v1/internal/finops/change-impact", json=payload)
        invalid = api.post("/v1/internal/finops/change-impact", headers={"X-Internal-Service-Key": "wrong-service-key"}, json=payload)
        allowed = api.post("/v1/internal/finops/change-impact", headers={"X-Internal-Service-Key": "unit-test-internal-service-key"}, json=payload)
        missing_currency_budget = api.post("/v1/internal/finops/change-impact", headers={"X-Internal-Service-Key": "unit-test-internal-service-key"}, json={**payload, "currency": "EUR"})

    assert denied.status_code == 401
    assert invalid.status_code == 401
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["status"] == "over_budget"
    assert allowed.json()["budgets"][0]["projected_month_end_with_change"] > allowed.json()["budgets"][0]["monthly_limit"]
    assert missing_currency_budget.status_code == 200
    assert missing_currency_budget.json()["status"] == "no_budget_configured"
