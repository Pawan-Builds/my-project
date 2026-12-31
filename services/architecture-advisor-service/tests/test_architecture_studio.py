from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import create_app
from platform_common.auth import get_current_user


def allow_entitlement(org_id: str) -> dict:
    assert org_id == "org_test"
    return {"is_active": True, "features": {
        "architecture_advisor": True,
        "architecture_builder": True,
        "architecture_versioning": True,
        "cost_estimation": True,
    }}


def allow_membership(org_id: str, subject: str) -> bool:
    return org_id == "org_test" and subject == "user_test"


def make_client(monkeypatch, entitlement_checker=allow_entitlement, membership_checker=allow_membership):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("ARCHITECTURE_PRICING_IMPORT_ENABLED", "true")
    monkeypatch.setenv("ARCHITECTURE_PRICING_IMPORT_TOKEN", "test-pricing-token")
    app = create_app(entitlement_checker, membership_checker, database_url="sqlite://")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user_test", "email": "user@example.test"}
    return TestClient(app)


def draft_payload(**overrides):
    payload = {
        "org_id": "org_test",
        "project_name": "Shop Demo",
        "application_description": "An e-commerce application with a React frontend, API and customer database.",
        "cloud_provider": "aws",
        "region": "ap-south-1",
        "runtime": "managed-containers",
        "database": "postgresql",
        "environment": "production",
        "expected_monthly_users": 2500,
        "replicas": 2,
        "needs_high_availability": True,
        "compute_vcpu": 1,
        "memory_gb": 2,
        "storage_gb": 50,
        "monthly_egress_gb": 100,
        "backup_gb": 50,
    }
    payload.update(overrides)
    return payload


def test_architecture_draft_is_persisted_and_versioned(monkeypatch):
    with make_client(monkeypatch) as client:
        created = client.post("/v1/architectures", json=draft_payload())
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["current_version"] == 1
        design_id = body["id"]

        listed = client.get("/v1/architectures", params={"org_id": "org_test"})
        assert listed.status_code == 200
        assert listed.json()["count"] == 1
        assert listed.json()["items"][0]["id"] == design_id

        version_payload = draft_payload(project_name="Shop Demo v2", replicas=3)
        updated = client.post(
            f"/v1/architectures/{design_id}/versions",
            json={"org_id": "org_test", "payload": version_payload, "change_note": "Increase capacity"},
        )
        assert updated.status_code == 201, updated.text
        assert updated.json()["current_version"] == 2

        detail = client.get(f"/v1/architectures/{design_id}", params={"org_id": "org_test"})
        assert detail.status_code == 200
        assert detail.json()["latest_payload"]["project_name"] == "Shop Demo v2"
        assert [item["version"] for item in detail.json()["versions"]] == [1, 2]


def test_architecture_records_are_tenant_scoped(monkeypatch):
    with make_client(monkeypatch) as client:
        created = client.post("/v1/architectures", json=draft_payload())
        design_id = created.json()["id"]
        denied_list = client.get("/v1/architectures", params={"org_id": "org_other"})
        denied_detail = client.get(f"/v1/architectures/{design_id}", params={"org_id": "org_other"})
    assert denied_list.status_code == 404
    assert denied_detail.status_code == 404


def test_architecture_input_rejects_invalid_single_host_replica_count(monkeypatch):
    with make_client(monkeypatch) as client:
        response = client.post("/v1/architectures", json=draft_payload(runtime="compose", replicas=2))
    assert response.status_code == 422


def test_pricing_import_requires_separate_operator_token(monkeypatch):
    with make_client(monkeypatch) as client:
        response = client.post("/v1/internal/pricing/snapshots", json={
            "provider": "aws", "region": "ap-south-1", "currency": "USD", "source_name": "AWS Price List",
            "source_url": "https://pricing.example.test/snapshot.json", "effective_at": datetime.now(timezone.utc).isoformat(),
            "rates": [{"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.1}],
        })
    assert response.status_code == 401


def test_cost_estimate_uses_imported_rate_snapshot_and_discloses_source(monkeypatch):
    with make_client(monkeypatch) as client:
        snapshot = client.post(
            "/v1/internal/pricing/snapshots",
            headers={"X-Pricing-Import-Token": "test-pricing-token"},
            json={
                "provider": "aws", "region": "ap-south-1", "currency": "USD", "source_name": "AWS official price export",
                "source_url": "https://pricing.example.test/aws/ap-south-1.json",
                "effective_at": datetime.now(timezone.utc).isoformat(),
                "rates": [
                    {"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.05},
                    {"service_code": "compute.memory_gb_hour", "unit": "GB-hour", "amount": 0.01},
                    {"service_code": "storage.gb_month", "unit": "GB-month", "amount": 0.02},
                    {"service_code": "network.egress_gb", "unit": "GB", "amount": 0.09},
                    {"service_code": "database.instance_hour", "unit": "instance-hour", "amount": 0.15},
                    {"service_code": "backup.gb_month", "unit": "GB-month", "amount": 0.01},
                ],
            },
        )
        assert snapshot.status_code == 201, snapshot.text
        estimate = client.post("/v1/cost-estimates", json={
            "org_id": "org_test", "cloud_provider": "aws", "region": "ap-south-1", "runtime": "managed-containers",
            "database": "postgresql", "replicas": 2, "compute_vcpu": 1, "memory_gb": 2,
            "monthly_hours": 730, "storage_gb": 50, "monthly_egress_gb": 100, "backup_gb": 50,
        })
    assert estimate.status_code == 200, estimate.text
    body = estimate.json()
    assert body["status"] == "complete_estimate"
    assert body["estimated_monthly_total"] is not None
    assert body["currency"] == "USD"
    assert body["pricing_snapshot"]["source_name"] == "AWS official price export"
    assert len(body["line_items"]) == 6


def test_cost_estimate_does_not_invent_missing_rates(monkeypatch):
    with make_client(monkeypatch) as client:
        response = client.post("/v1/cost-estimates", json={
            "org_id": "org_test", "cloud_provider": "gcp", "region": "asia-south1", "runtime": "managed-containers",
            "database": "none", "replicas": 1, "storage_gb": 0, "monthly_egress_gb": 0, "backup_gb": 0,
        })
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pricing_snapshot_required"
    assert body["estimated_monthly_total"] is None
    assert body["line_items"] == []


def test_ready_endpoint_checks_database(monkeypatch):
    with make_client(monkeypatch) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_stale_pricing_snapshot_cannot_produce_monthly_total(monkeypatch):
    with make_client(monkeypatch) as client:
        snapshot = client.post(
            "/v1/internal/pricing/snapshots",
            headers={"X-Pricing-Import-Token": "test-pricing-token"},
            json={
                "provider": "aws", "region": "ap-south-1", "currency": "USD", "source_name": "Expired source export",
                "source_url": "https://pricing.example.test/expired.json",
                "effective_at": "2026-09-01T00:00:00Z",
                "rates": [{"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.01}],
            },
        )
        assert snapshot.status_code == 201, snapshot.text
        estimate = client.post("/v1/cost-estimates", json={
            "org_id": "org_test", "cloud_provider": "aws", "region": "ap-south-1", "runtime": "managed-containers",
            "database": "none", "replicas": 1, "storage_gb": 0, "monthly_egress_gb": 0, "backup_gb": 0,
        })
    assert estimate.status_code == 200
    assert estimate.json()["status"] == "pricing_snapshot_stale"
    assert estimate.json()["estimated_monthly_total"] is None



def test_architecture_builder_feature_is_enforced(monkeypatch):
    def no_builder(org_id: str) -> dict:
        return {"is_active": True, "features": {"architecture_advisor": True, "architecture_builder": False}}

    with make_client(monkeypatch, entitlement_checker=no_builder) as client:
        response = client.post("/v1/architectures", json=draft_payload())
    assert response.status_code == 403
    assert "architecture builder" in response.json()["detail"]


def test_cost_estimation_feature_is_enforced(monkeypatch):
    def no_cost(org_id: str) -> dict:
        return {"is_active": True, "features": {"architecture_advisor": True, "architecture_builder": True, "cost_estimation": False}}

    with make_client(monkeypatch, entitlement_checker=no_cost) as client:
        response = client.post("/v1/cost-estimates", json={
            "org_id": "org_test", "cloud_provider": "aws", "region": "ap-south-1", "runtime": "managed-containers",
            "database": "none", "replicas": 1, "storage_gb": 0, "monthly_egress_gb": 0, "backup_gb": 0,
        })
    assert response.status_code == 403
    assert "cost estimation" in response.json()["detail"]


def test_pricing_snapshot_import_is_idempotent_for_same_payload(monkeypatch):
    payload = {
        "provider": "aws", "region": "ap-south-1", "currency": "USD", "source_name": "Official price export",
        "source_url": "https://pricing.example.test/aws/ap-south-1.json", "effective_at": datetime.now(timezone.utc).isoformat(),
        "rates": [{"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.05}],
    }
    with make_client(monkeypatch) as client:
        headers = {"X-Pricing-Import-Token": "test-pricing-token"}
        first = client.post("/v1/internal/pricing/snapshots", headers=headers, json=payload)
        second = client.post("/v1/internal/pricing/snapshots", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["status"] == "already_imported"



def test_architecture_versioning_feature_is_enforced(monkeypatch):
    def no_versions(org_id: str) -> dict:
        return {"is_active": True, "features": {
            "architecture_advisor": True, "architecture_builder": True, "architecture_versioning": False,
        }}

    with make_client(monkeypatch, entitlement_checker=no_versions) as client:
        created = client.post("/v1/architectures", json=draft_payload())
        assert created.status_code == 201, created.text
        response = client.post(
            f"/v1/architectures/{created.json()['id']}/versions",
            json={"org_id": "org_test", "payload": draft_payload(replicas=3), "change_note": "Capacity update"},
        )
    assert response.status_code == 403
    assert "architecture versioning" in response.json()["detail"]


def test_new_pricing_snapshot_replaces_previous_active_snapshot(monkeypatch):
    with make_client(monkeypatch) as client:
        headers = {"X-Pricing-Import-Token": "test-pricing-token"}
        base = {
            "provider": "aws", "region": "ap-south-1", "currency": "USD",
            "source_url": "https://pricing.example.test/aws/ap-south-1.json",
            "rates": [{"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.05}],
        }
        first = client.post("/v1/internal/pricing/snapshots", headers=headers, json={
            **base, "source_name": "First reviewed rate sheet", "effective_at": datetime.now(timezone.utc).isoformat(),
        })
        second = client.post("/v1/internal/pricing/snapshots", headers=headers, json={
            **base, "source_name": "Second reviewed rate sheet", "effective_at": "2026-12-02T00:00:00Z",
            "rates": [{"service_code": "compute.vcpu_hour", "unit": "vCPU-hour", "amount": 0.06}],
        })
        status = client.get("/v1/pricing/status", params={"provider": "aws", "region": "ap-south-1"})
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert status.status_code == 200
    assert status.json()["source_name"] == "Second reviewed rate sheet"
