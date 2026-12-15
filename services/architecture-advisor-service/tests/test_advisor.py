from fastapi.testclient import TestClient

from app.main import create_app
from platform_common.auth import get_current_user


def allow_entitlement(org_id: str) -> dict:
    assert org_id == "org_test"
    return {"is_active": True, "features": {"architecture_advisor": True}}


def allow_membership(org_id: str, subject: str) -> bool:
    return org_id == "org_test" and subject == "user_test"


def make_client(entitlement_checker=allow_entitlement, membership_checker=allow_membership):
    app = create_app(entitlement_checker, membership_checker)
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user_test", "email": "user@example.test"}
    return TestClient(app)


def test_recommendations_return_multiple_options_and_no_fake_cost_quote():
    with make_client() as client:
        response = client.post(
            "/v1/recommendations",
            json={
                "org_id": "org_test",
                "project_name": "Shop Demo",
                "application_description": "An e-commerce web application with a frontend, API and customer database.",
                "cloud_provider": "aws",
                "region": "ap-south-1",
                "environment": "production",
                "expected_monthly_users": 1200,
                "database": "postgresql",
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert len(body["options"]) == 3
    assert any(item["runtime"] == "compose" for item in body["options"])
    assert all(item["cost_estimate"]["status"] == "pricing_snapshot_required" for item in body["options"])


def test_customization_returns_draft_without_cloud_changes():
    with make_client() as client:
        response = client.post(
            "/v1/architectures/customize",
            json={
                "org_id": "org_test",
                "project_name": "Shop Demo",
                "cloud_provider": "aws",
                "region": "ap-south-1",
                "runtime": "compose",
                "database": "postgresql",
                "environment": "production",
                "replicas": 2,
                "needs_high_availability": False,
            },
        )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "validated_draft_only"
    assert body["no_cloud_changes_made"] is True


def test_inactive_entitlement_blocks_personalized_recommendation():
    def deny(_org_id: str):
        from fastapi import HTTPException
        raise HTTPException(status_code=402, detail="Trial expired")

    with make_client(entitlement_checker=deny) as client:
        response = client.post(
            "/v1/recommendations",
            json={
                "org_id": "org_test",
                "project_name": "Shop Demo",
                "application_description": "An online store with API, frontend and database components.",
            },
        )
    assert response.status_code == 402


def test_non_member_cannot_get_personalized_recommendations():
    with make_client(membership_checker=lambda _org_id, _subject: False) as client:
        response = client.post(
            "/v1/recommendations",
            json={
                "org_id": "org_other_customer",
                "project_name": "Shop Demo",
                "application_description": "An online store with API, frontend and database components.",
            },
        )
    assert response.status_code == 404


def test_personalized_advisor_rejects_missing_bearer_token():
    with TestClient(create_app(allow_entitlement, allow_membership)) as client:
        response = client.post(
            "/v1/recommendations",
            json={
                "org_id": "org_test",
                "project_name": "Shop Demo",
                "application_description": "An online store with API, frontend and database components.",
            },
        )
    assert response.status_code == 401
