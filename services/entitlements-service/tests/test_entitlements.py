from fastapi.testclient import TestClient

from app.main import create_app


def test_demo_org_receives_configurable_30_day_trial(tmp_path):
    app = create_app(
        f"sqlite:///{tmp_path / 'entitlements.db'}",
        trial_days=30,
        demo_org_id="org_test",
        internal_key="test-key",
    )
    with TestClient(app) as client:
        response = client.get("/v1/entitlements/org_test", headers={"X-Internal-Service-Key": "test-key"})
        assert response.status_code == 200
        body = response.json()
        # Legacy trial records remain visible for audit/history but no longer unlock premium features.
        assert body["is_active"] is False
        assert body["trial_days_at_signup"] == 30
        assert body["features"]["source_export"] is False
        assert body["features"]["architecture_advisor"] is False
        assert body["features"]["finops_dashboard"] is False
        assert body["features"]["finops_budgets"] is False
        assert body["features"]["finops_actual_spend"] is False
        assert body["features"]["finops_optimization"] is False


def test_internal_trial_endpoint_requires_service_key(tmp_path):
    app = create_app(
        f"sqlite:///{tmp_path / 'entitlements.db'}",
        trial_days=30,
        demo_org_id="",
        internal_key="test-key",
    )
    with TestClient(app) as client:
        denied = client.post("/v1/internal/trials", json={"org_id": "org_new"})
        assert denied.status_code == 403
        accepted = client.post(
            "/v1/internal/trials",
            headers={"X-Internal-Service-Key": "test-key"},
            json={"org_id": "org_new", "plan_name": "Launch"},
        )
        assert accepted.status_code == 201
        assert accepted.json()["trial_days_at_signup"] == 30


def test_internal_trial_creation_is_idempotent(tmp_path):
    app = create_app(
        f"sqlite:///{tmp_path / 'idempotent.db'}",
        trial_days=30,
        demo_org_id="",
        internal_key="test-key",
    )
    with TestClient(app) as client:
        headers = {"X-Internal-Service-Key": "test-key"}
        first = client.post("/v1/internal/trials", headers=headers, json={"org_id": "org_new"})
        second = client.post("/v1/internal/trials", headers=headers, json={"org_id": "org_new"})
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["trial_started_at"] == second.json()["trial_started_at"]


def test_free_workspace_entitlement_exposes_browse_but_not_premium(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'free-entitlement.db'}", internal_key="free-test-key", demo_org_id="")
    with TestClient(app) as client:
        created = client.post("/v1/internal/trials", headers={"X-Internal-Service-Key": "free-test-key"}, json={"org_id": "org_free", "plan_name": "Free"})
        assert created.status_code == 201
        body = created.json()
        assert body["status"] == "free"
        assert body["is_active"] is False
        assert body["features"]["public_catalogue"] is True
        assert body["features"]["workspace_access"] is True
        assert body["features"]["usage_view"] is True
        assert body["features"]["architecture_advisor"] is False
        assert body["features"]["architecture_builder"] is False
        assert body["features"]["architecture_versioning"] is False
        assert body["features"]["cost_estimation"] is False
        assert body["features"]["github_integration"] is False
        assert body["features"]["build_pipelines"] is False
        assert body["features"]["governance"] is False
        assert body["features"]["compliance_monitoring"] is False
        assert body["features"]["audit_logs"] is False
        assert body["features"]["audit_export"] is False
        assert body["features"]["infrastructure_provisioning"] is False
