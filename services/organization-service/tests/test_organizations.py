from fastapi.testclient import TestClient

from app.main import create_app
from platform_common.auth import get_current_user


def test_user_can_create_list_free_organization_and_create_project():
    requested_plans = []

    def create_trial(_org_id: str, plan_name: str) -> bool:
        requested_plans.append(plan_name)
        return True

    app = create_app("sqlite://", trial_creator=create_trial, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {
        "sub": "user-123",
        "email": "founder@example.test",
        "preferred_username": "founder",
    }
    with TestClient(app) as client:
        created = client.post("/v1/organizations", json={"name": "Acme Cloud"})
        assert created.status_code == 201
        org = created.json()
        assert org["name"] == "Acme Cloud"
        assert org["role"] == "owner"
        assert org["plan_name"] == "Free"
        assert org["trial_status"] == "free"
        assert requested_plans == ["Free"]

        listed = client.get("/v1/organizations")
        assert listed.status_code == 200
        assert listed.json()["items"][0]["id"] == org["id"]
        assert listed.json()["default_organization_id"] == org["id"]

        project = client.post(f"/v1/organizations/{org['id']}/projects", json={"name": "Storefront"})
        assert project.status_code == 201
        assert project.json()["slug"] == "storefront"


def test_free_signup_cannot_self_assign_a_paid_plan():
    app = create_app("sqlite://", trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-paid-plan-test"}
    with TestClient(app) as client:
        response = client.post("/v1/organizations", json={"name": "Plan Escalation", "plan_name": "Enterprise"})
        assert response.status_code == 422


def test_workspace_preference_survives_app_restart(tmp_path):
    database = f"sqlite:///{tmp_path / 'organizations-persistent.db'}"
    app = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "persistent-user"}
    with TestClient(app) as client:
        org_a = client.post("/v1/organizations", json={"name": "Workspace A"}).json()
        org_b = client.post("/v1/organizations", json={"name": "Workspace B"}).json()
        saved = client.put("/v1/me/workspace", json={"organization_id": org_b["id"]})
        assert saved.status_code == 200
        assert client.get("/v1/organizations").json()["default_organization_id"] == org_b["id"]

    # Reconstruct the app against the same persistent database file, just as a process restart does.
    restarted = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    restarted.dependency_overrides[get_current_user] = lambda: {"sub": "persistent-user"}
    with TestClient(restarted) as client:
        body = client.get("/v1/organizations").json()
        assert {item["id"] for item in body["items"]} == {org_a["id"], org_b["id"]}
        assert body["default_organization_id"] == org_b["id"]


def test_workspace_preference_rejects_non_member(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'preference-deny.db'}", trial_creator=lambda _org_id, _plan: True)
    current = {"sub": "workspace-owner"}
    app.dependency_overrides[get_current_user] = lambda: current
    with TestClient(app) as client:
        org_id = client.post("/v1/organizations", json={"name": "Private workspace"}).json()["id"]
        current["sub"] = "another-user"
        denied = client.put("/v1/me/workspace", json={"organization_id": org_id})
        assert denied.status_code == 404


def test_other_user_cannot_list_or_read_organization_membership():
    app = create_app("sqlite://", trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    current = {"sub": "user-owner"}
    app.dependency_overrides[get_current_user] = lambda: current
    with TestClient(app) as client:
        created = client.post("/v1/organizations", json={"name": "Private Org"})
        org_id = created.json()["id"]
        current["sub"] = "other-user"

        assert client.get("/v1/organizations").json()["items"] == []
        membership = client.get(f"/v1/organizations/{org_id}/membership")
        assert membership.status_code == 404
        projects = client.get(f"/v1/organizations/{org_id}/projects")
        assert projects.status_code == 404


def test_internal_membership_endpoint_requires_service_key():
    app = create_app("sqlite://", trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-owner"}
    with TestClient(app) as client:
        org_id = client.post("/v1/organizations", json={"name": "Internal Check"}).json()["id"]
        denied = client.get(f"/v1/internal/organizations/{org_id}/members/user-owner")
        assert denied.status_code == 403
        allowed = client.get(
            f"/v1/internal/organizations/{org_id}/members/user-owner",
            headers={"X-Internal-Service-Key": "internal-test"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["role"] == "owner"


def test_trial_activation_can_be_retried_by_owner():
    attempts = {"count": 0}

    def trial_creator(_org_id: str, _plan: str) -> bool:
        attempts["count"] += 1
        return attempts["count"] > 1

    app = create_app("sqlite://", trial_creator=trial_creator, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "owner"}
    with TestClient(app) as client:
        created = client.post("/v1/organizations", json={"name": "Retry Trial"})
        org_id = created.json()["id"]
        assert created.json()["trial_status"] == "pending"
        retried = client.post(f"/v1/organizations/{org_id}/trial/retry")
        assert retried.status_code == 200
        assert retried.json()["trial_status"] == "free"


def test_protected_organization_endpoint_rejects_missing_bearer_token():
    app = create_app("sqlite://", trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    with TestClient(app) as client:
        response = client.get("/v1/organizations")
        assert response.status_code == 401


def test_legacy_membership_rebuilds_missing_workspace_preference(tmp_path):
    import sqlite3

    database_path = tmp_path / "legacy-membership.db"
    database = f"sqlite:///{database_path}"
    app = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "legacy-user"}
    with TestClient(app) as client:
        created = client.post("/v1/organizations", json={"name": "Legacy Workspace"})
        assert created.status_code == 201
        org_id = created.json()["id"]

    # Simulate a pre-preference v0.20 database where membership exists but the new preference row does not.
    with sqlite3.connect(database_path) as connection:
        connection.execute("DELETE FROM user_workspace_preferences WHERE user_sub = ?", ("legacy-user",))
        connection.commit()

    restarted = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    restarted.dependency_overrides[get_current_user] = lambda: {"sub": "legacy-user"}
    with TestClient(restarted) as client:
        listed = client.get("/v1/organizations")
        assert listed.status_code == 200
        assert listed.json()["default_organization_id"] == org_id
        assert client.get("/v1/me/workspace").json()["default_organization_id"] == org_id


def test_owner_can_update_workspace_profile_and_changes_persist(tmp_path):
    database = f"sqlite:///{tmp_path / 'workspace-profile.db'}"
    app = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "profile-owner"}
    with TestClient(app) as client:
        created = client.post("/v1/organizations", json={"name": "Old Workspace"})
        assert created.status_code == 201
        org_id = created.json()["id"]
        updated = client.patch(f"/v1/organizations/{org_id}", json={"name": "New Workspace", "slug": "new-workspace"})
        assert updated.status_code == 200
        assert updated.json()["name"] == "New Workspace"
        assert updated.json()["slug"] == "new-workspace"
        assert client.get("/v1/organizations").json()["items"][0]["name"] == "New Workspace"

    restarted = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    restarted.dependency_overrides[get_current_user] = lambda: {"sub": "profile-owner"}
    with TestClient(restarted) as client:
        item = client.get("/v1/organizations").json()["items"][0]
        assert item["name"] == "New Workspace"
        assert item["slug"] == "new-workspace"


def test_workspace_profile_update_rejects_duplicate_slug_and_unknown_fields():
    app = create_app("sqlite://", trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    app.dependency_overrides[get_current_user] = lambda: {"sub": "slug-owner"}
    with TestClient(app) as client:
        first = client.post("/v1/organizations", json={"name": "First Workspace"}).json()
        second = client.post("/v1/organizations", json={"name": "Second Workspace"}).json()
        conflict = client.patch(f"/v1/organizations/{second['id']}", json={"slug": first["slug"]})
        assert conflict.status_code == 409
        forbidden_field = client.patch(f"/v1/organizations/{second['id']}", json={"plan_name": "Enterprise"})
        assert forbidden_field.status_code == 422


def test_workspace_profile_update_requires_membership_and_owner_or_admin(tmp_path):
    from app.db import Membership, build_engine
    from sqlalchemy.orm import Session

    database = f"sqlite:///{tmp_path / 'workspace-profile-auth.db'}"
    app = create_app(database, trial_creator=lambda _org_id, _plan: True, internal_key="internal-test")
    current = {"sub": "profile-owner"}
    app.dependency_overrides[get_current_user] = lambda: current
    with TestClient(app) as client:
        org = client.post("/v1/organizations", json={"name": "Protected Workspace"}).json()
        engine = build_engine(database)
        with Session(engine) as db:
            db.add_all([
                Membership(id="mem-admin", organization_id=org["id"], user_sub="profile-admin", role="admin"),
                Membership(id="mem-developer", organization_id=org["id"], user_sub="profile-developer", role="developer"),
                Membership(id="mem-viewer", organization_id=org["id"], user_sub="profile-viewer", role="viewer"),
            ])
            db.commit()
        current["sub"] = "profile-admin"
        allowed = client.patch(f"/v1/organizations/{org['id']}", json={"name": "Admin Updated"})
        assert allowed.status_code == 200
        assert allowed.json()["name"] == "Admin Updated"
        current["sub"] = "profile-developer"
        denied_developer = client.patch(f"/v1/organizations/{org['id']}", json={"name": "Not Allowed"})
        assert denied_developer.status_code == 403
        current["sub"] = "profile-viewer"
        denied_viewer = client.patch(f"/v1/organizations/{org['id']}", json={"name": "Not Allowed"})
        assert denied_viewer.status_code == 403
        current["sub"] = "profile-admin"
        empty = client.patch(f"/v1/organizations/{org['id']}", json={})
        assert empty.status_code == 422
        current["sub"] = "unrelated-user"
        hidden = client.patch(f"/v1/organizations/{org['id']}", json={"name": "Not Allowed"})
        assert hidden.status_code == 404
        engine.dispose()
