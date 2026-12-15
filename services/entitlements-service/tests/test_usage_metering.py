from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from platform_common.auth import get_current_user


def make_app(tmp_path, *, membership=None, quotas=None):
    def membership_checker(org_id: str, token: str):
        if membership is None:
            return {"organization_id": org_id, "subject": "user-1", "role": "owner"}
        return membership

    app = create_app(
        f"sqlite:///{tmp_path / 'entitlements.db'}",
        trial_days=30,
        demo_org_id="org_usage",
        internal_key="test-internal-key",
        membership_checker=membership_checker,
        plan_quotas=quotas or {
            "Launch": {
                "api_requests": Decimal("100"), "deployments": Decimal("1"),
                "resource_scans": Decimal("50"), "compute_minutes": Decimal("60"),
                "storage_gb_hours": Decimal("20"),
            },
            "Growth": {
                "api_requests": Decimal("1000"), "deployments": Decimal("10"),
                "resource_scans": Decimal("500"), "compute_minutes": Decimal("600"),
                "storage_gb_hours": Decimal("200"),
            },
            "Business": {name: None for name in ("api_requests", "deployments", "resource_scans", "compute_minutes", "storage_gb_hours")},
            "Enterprise": {name: None for name in ("api_requests", "deployments", "resource_scans", "compute_minutes", "storage_gb_hours")},
        },
        allowed_sources={"provisioning-service", "test-service"},
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-1"}
    return app


def usage_payload(**changes):
    payload = {
        "org_id": "org_usage",
        "meter_name": "deployments",
        "quantity": "1",
        "source": "provisioning-service",
        "idempotency_key": "deployment-0001",
        "metadata": {"provider": "aws", "environment": "test"},
    }
    payload.update(changes)
    return payload


def post_usage(client, payload=None, *, key="test-internal-key"):
    headers = {"X-Internal-Service-Key": key} if key else {}
    return client.post("/v1/internal/usage", json=payload or usage_payload(), headers=headers)


def test_usage_ingestion_is_idempotent_and_scoped_by_source(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        first = post_usage(client)
        second = post_usage(client)
        assert first.status_code == 201
        assert first.json()["status"] == "recorded"
        assert second.status_code == 201
        assert second.json()["status"] == "already_recorded"


def test_idempotency_key_cannot_be_reused_for_different_payload(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert post_usage(client).status_code == 201
        conflicting = post_usage(client, usage_payload(quantity="2"))
        assert conflicting.status_code == 409
        assert "different usage event" in conflicting.json()["detail"]


def test_internal_usage_requires_service_key_and_allowed_source(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert post_usage(client, key="").status_code == 403
        assert post_usage(client, usage_payload(source="unknown-service")).status_code == 403


def test_usage_rejects_invalid_metadata_and_future_timestamp(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        invalid_metadata = post_usage(client, usage_payload(metadata={"secret": "do-not-store"}))
        assert invalid_metadata.status_code == 422
        future = post_usage(client, usage_payload(occurred_at="2099-01-01T00:00:00Z", idempotency_key="future-event-01"))
        assert future.status_code == 422


def test_usage_rejects_zero_quantity(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = post_usage(client, usage_payload(quantity="0"))
        assert response.status_code == 422


def test_internal_usage_summary_and_quota_preflight(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        first = post_usage(client)
        assert first.status_code == 201
        summary = client.get(
            "/v1/internal/usage/org_usage",
            headers={"X-Internal-Service-Key": "test-internal-key"},
        )
        assert summary.status_code == 200
        body = summary.json()
        deployments = next(item for item in body["meters"] if item["meter_name"] == "deployments")
        assert deployments["used"] == "1"
        assert deployments["limit"] == "10"
        assert deployments["remaining"] == "9"

        check = client.post(
            "/v1/internal/usage/check",
            headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_usage", "meter_name": "deployments", "quantity": "10"},
        )
        assert check.status_code == 200
        assert check.json()["allowed"] is False
        assert check.json()["enforcement"] == "advisory_preflight_only"


def test_customer_usage_api_requires_membership_and_returns_no_payment_claim(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/v1/organizations/org_usage/usage",
            headers={"Authorization": "Bearer test-token"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["plan"] == "Professional"
        assert body["billing_status"] == "free"
        assert body["quota_enforcement"].startswith("advisory")


def test_customer_usage_api_hides_non_member_organization(tmp_path):
    denied = create_app(
        f"sqlite:///{tmp_path / 'denied.db'}",
        demo_org_id="org_usage",
        internal_key="test-internal-key",
        membership_checker=lambda org_id, token: None,
    )
    denied.dependency_overrides[get_current_user] = lambda: {"sub": "user-1"}
    with TestClient(denied) as client:
        response = client.get("/v1/organizations/org_usage/usage", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 404


def test_plans_are_public_but_prices_and_payment_processing_are_not_claimed(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/v1/plans")
        assert response.status_code == 200
        body = response.json()
        assert body["payment_processing"] == "not_configured"
        assert body["default_billing_period"] == "yearly"
        assert body["yearly_savings_vs_monthly_percent"] == 23.08
        assert [item["name"] for item in body["items"]] == ["Free", "Base", "Professional", "Enterprise"]


def test_invalid_period_is_rejected(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            "/v1/internal/usage/org_usage?period=2026-13",
            headers={"X-Internal-Service-Key": "test-internal-key"},
        )
        assert response.status_code == 422


def test_usage_source_and_meter_quantity_are_persisted_once(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        result = post_usage(client, usage_payload(meter_name="api_requests", quantity="42.5", idempotency_key="api-requests-1"))
        assert result.status_code == 201
        summary = client.get("/v1/internal/usage/org_usage", headers={"X-Internal-Service-Key": "test-internal-key"})
        api_usage = next(item for item in summary.json()["meters"] if item["meter_name"] == "api_requests")
        assert api_usage["used"] == "42.5"
        assert api_usage["unit"] == "request"


def test_usage_period_parser_rejects_invalid_environment_quotas():
    from app.metering import parse_plan_quotas

    with pytest.raises(ValueError):
        parse_plan_quotas('{"Launch":{"deployments":-1}}')
    with pytest.raises(ValueError):
        parse_plan_quotas('{"Unknown":{"deployments":10}}')


def test_duplicate_usage_event_creates_one_ledger_row(tmp_path):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session
    from app.db import UsageEvent

    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert post_usage(client).status_code == 201
        assert post_usage(client).status_code == 201
        with Session(app.state.engine) as db:
            count = db.scalar(select(func.count(UsageEvent.id)))
        assert count == 1


def test_customer_usage_requires_bearer_authentication(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/v1/organizations/org_usage/usage")
        assert response.status_code == 401


def test_customer_usage_rejects_membership_subject_mismatch(tmp_path):
    denied = create_app(
        f"sqlite:///{tmp_path / 'subject-mismatch.db'}",
        demo_org_id="org_usage",
        internal_key="test-internal-key",
        membership_checker=lambda org_id, token: {
            "organization_id": org_id, "subject": "another-user", "role": "owner"
        },
    )
    denied.dependency_overrides[get_current_user] = lambda: {"sub": "user-1"}
    with TestClient(denied) as client:
        response = client.get("/v1/organizations/org_usage/usage", headers={"Authorization": "Bearer test-token"})
        assert response.status_code == 404


def test_usage_metadata_rejects_values_that_look_like_secrets(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = post_usage(client, usage_payload(metadata={"environment": "prod?token=secret"}))
        assert response.status_code == 422


def test_production_entitlements_rejects_sqlite_and_weak_internal_key(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OIDC_ISSUER", "https://identity.example.test/realms/byoc")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example.test/realms/byoc/certs")
    monkeypatch.setenv("ENTITLEMENTS_PLAN_QUOTAS_JSON", '{"Launch":{"deployments":5}}')
    monkeypatch.setenv("CORS_ORIGINS", "https://console.example.test")
    with pytest.raises(RuntimeError, match="INTERNAL_SERVICE_KEY"):
        create_app(
            f"sqlite:///{tmp_path / 'production.db'}",
            internal_key="local-internal-key-change-me",
        )


def test_production_entitlements_requires_explicit_quota_policy(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OIDC_ISSUER", "https://identity.example.test/realms/byoc")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example.test/realms/byoc/certs")
    monkeypatch.delenv("ENTITLEMENTS_PLAN_QUOTAS_JSON", raising=False)
    monkeypatch.setenv("CORS_ORIGINS", "https://console.example.test")
    with pytest.raises(RuntimeError, match="ENTITLEMENTS_PLAN_QUOTAS_JSON"):
        create_app(
            "postgresql+psycopg://user:pass@localhost/entitlements",
            internal_key="x" * 48,
        )


def test_production_entitlements_rejects_wildcard_cors(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OIDC_ISSUER", "https://identity.example.test/realms/byoc")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example.test/realms/byoc/certs")
    monkeypatch.setenv("ENTITLEMENTS_PLAN_QUOTAS_JSON", '{"Launch":{"deployments":5}}')
    monkeypatch.setenv("CORS_ORIGINS", "*")
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        create_app(
            "postgresql+psycopg://user:pass@localhost/entitlements",
            internal_key="x" * 48,
        )



def test_legacy_stripe_webhook_endpoint_is_not_exposed(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.post("/v1/webhooks/stripe", json={"type": "payment_intent.succeeded"})
        assert response.status_code == 404


def test_paid_checkout_fails_closed_until_tax_and_payment_configuration_is_present(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org_usage/billing/checkout",
            json={
                "plan_name": "Professional", "billing_period": "yearly", "payment_method": "razorpay",
                "billing_address": {
                    "legal_name": "Customer Pvt Ltd", "address_line1": "1 Test Road", "city": "Bengaluru",
                    "state": "Karnataka", "state_code": "29", "postal_code": "560001", "country": "India"
                }
            },
            headers={"Authorization": "Bearer test-token", "Idempotency-Key": "checkout-safe-0001"},
        )
        assert response.status_code == 503
        assert "tax identity" in response.json()["detail"].lower()
