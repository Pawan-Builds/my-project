from __future__ import annotations

import base64
import hashlib
import hmac
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from platform_common.auth import get_current_user

from app.config import GitHubSettings
from app.main import create_app
from app.github_api import GitHubAppClient


class FakeGitHubClient:
    def __init__(self, *, accessible_installation: bool = True, app_id: int = 123):
        self.accessible_installation = accessible_installation
        self.app_id = app_id
        self.last_code_verifier: str | None = None
        self.repositories = [
            {
                "id": 12345,
                "name": "shop-api",
                "full_name": "acme/shop-api",
                "html_url": "https://github.com/acme/shop-api",
                "private": True,
                "archived": False,
                "default_branch": "main",
                "language": "Python",
                "description": "Shop API",
                "owner": {"login": "acme"},
            }
        ]
        self.last_provisioning_pr: dict | None = None
        self.tree = {
            "truncated": False,
            "tree": [
                {"path": "Dockerfile", "type": "blob"},
                {"path": "compose.yaml", "type": "blob"},
                {"path": "pyproject.toml", "type": "blob"},
                {"path": ".github/workflows/test.yml", "type": "blob"},
                {"path": "src/main.py", "type": "blob"},
            ],
        }

    def exchange_user_code(self, code: str, code_verifier: str) -> str:
        assert code == "temporary-code"
        assert len(code_verifier) >= 43
        self.last_code_verifier = code_verifier
        return "temporary-user-token"

    def list_user_installations(self, user_token: str):
        assert user_token == "temporary-user-token"
        return [{"id": 9876}] if self.accessible_installation else [{"id": 1111}]

    def get_app_installation(self, installation_id: str):
        return {
            "id": int(installation_id),
            "app_id": self.app_id,
            "account": {"id": 42, "login": "acme", "type": "Organization"},
            "repository_selection": "selected",
            "permissions": {"metadata": "read", "contents": "read", "pull_requests": "read"},
            "events": ["push", "pull_request"],
            "suspended_at": None,
        }

    def create_installation_token(self, installation_id: str, *, write: bool = False) -> str:
        return "temporary-installation-token"

    def list_installation_repositories(self, installation_token: str):
        assert installation_token == "temporary-installation-token"
        return self.repositories

    def list_branches(self, installation_token: str, owner: str, repo: str):
        return [{"name": "main", "commit": {"sha": "abc123"}}, {"name": "develop", "commit": {"sha": "def456"}}]

    def get_repository_tree(self, installation_token: str, owner: str, repo: str, branch: str):
        return self.tree

    def create_provisioning_pull_request(self, installation_id, owner, repo, base_branch, branch_name, title, body, files):
        self.last_provisioning_pr = {"installation_id": installation_id, "owner": owner, "repo": repo,
                                    "base_branch": base_branch, "branch_name": branch_name,
                                    "title": title, "body": body, "files": files}
        return {"branch_name": branch_name, "commit_sha": "a" * 40,
                "pull_request_url": "https://github.com/acme/shop-api/pull/42", "pull_request_number": "42"}


def settings() -> GitHubSettings:
    return GitHubSettings(
        app_id="123",
        app_slug="byoc-platform-local",
        client_id="github-client-id",
        client_secret="github-client-secret",
        private_key_b64=base64.b64encode(b"not-a-real-key-for-fake-client").decode(),
        webhook_secret="webhook-test-secret",
        state_encryption_key=Fernet.generate_key().decode("ascii"),
        callback_url="https://github.example.test/v1/github/callback",
        dashboard_callback_url="http://localhost:3000/console/integrations",
        internal_service_key="local-test-key",
    )


def create_test_client(*, role: str = "owner", accessible_installation: bool = True, app_id: int = 123, paid: bool = True):
    github = FakeGitHubClient(accessible_installation=accessible_installation, app_id=app_id)
    app = create_app(
        "sqlite://",
        settings=settings(),
        membership_checker=lambda org_id, sub: {"role": role} if org_id == "org_acme" and sub == "user-1" else None,
        entitlement_checker=lambda org_id: {"is_active": paid, "features": {"github_integration": paid}},
        github_client=github,
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-1", "email": "owner@acme.test"}
    client = TestClient(app)
    client.__enter__()
    return client, app, github


def connect_installation(client: TestClient) -> str:
    response = client.post("/v1/organizations/org_acme/github/install-url")
    assert response.status_code == 200, response.text
    install_url = response.json()["install_url"]
    query = parse_qs(urlparse(install_url).query)
    state = query["state"][0]
    setup = client.get(
        "/v1/github/setup-callback",
        params={"state": state, "installation_id": "9876", "setup_action": "install"},
        follow_redirects=False,
    )
    assert setup.status_code == 303
    assert setup.headers["location"].startswith("https://github.com/login/oauth/authorize?")
    oauth = parse_qs(urlparse(setup.headers["location"]).query)
    assert oauth["code_challenge_method"] == ["S256"]
    assert "code_challenge" in oauth
    callback = client.get(
        "/v1/github/callback",
        params={"state": state, "code": "temporary-code"},
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert "github=connected" in callback.headers["location"]
    verifier = client.app.state.github_client.last_code_verifier
    expected_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    expected_challenge = expected_challenge.rstrip(b"=").decode("ascii")
    assert oauth["code_challenge"] == [expected_challenge]
    return state


def test_install_url_requires_admin_and_active_entitlement():
    client, _, _ = create_test_client(role="developer")
    try:
        response = client.post("/v1/organizations/org_acme/github/install-url")
        assert response.status_code == 403
    finally:
        client.__exit__(None, None, None)


def test_install_url_creates_random_state_and_uses_official_app_install_route():
    client, _, _ = create_test_client()
    try:
        first = client.post("/v1/organizations/org_acme/github/install-url").json()
        second = client.post("/v1/organizations/org_acme/github/install-url").json()
        assert first["install_url"].startswith("https://github.com/apps/byoc-platform-local/installations/new?")
        assert first["install_url"] != second["install_url"]
        assert first["expires_in_seconds"] == "600"
    finally:
        client.__exit__(None, None, None)



def test_setup_callback_verifies_installation_belongs_to_this_app():
    client, _, _ = create_test_client(app_id=999)
    try:
        install = client.post("/v1/organizations/org_acme/github/install-url").json()
        state = parse_qs(urlparse(install["install_url"]).query)["state"][0]
        response = client.get(
            "/v1/github/setup-callback",
            params={"state": state, "installation_id": "9876", "setup_action": "install"},
            follow_redirects=False,
        )
        assert "github=wrong_github_app" in response.headers["location"]
    finally:
        client.__exit__(None, None, None)


def test_setup_callback_state_cannot_be_reused():
    client, _, _ = create_test_client()
    try:
        install = client.post("/v1/organizations/org_acme/github/install-url").json()
        state = parse_qs(urlparse(install["install_url"]).query)["state"][0]
        params = {"state": state, "installation_id": "9876", "setup_action": "install"}
        first = client.get("/v1/github/setup-callback", params=params, follow_redirects=False)
        second = client.get("/v1/github/setup-callback", params=params, follow_redirects=False)
        assert first.headers["location"].startswith("https://github.com/login/oauth/authorize?")
        assert "github=installation_setup_replayed" in second.headers["location"]
    finally:
        client.__exit__(None, None, None)


def test_oauth_user_must_have_access_to_the_setup_installation():
    client, _, _ = create_test_client(accessible_installation=False)
    try:
        install = client.post("/v1/organizations/org_acme/github/install-url").json()
        state = parse_qs(urlparse(install["install_url"]).query)["state"][0]
        setup = client.get(
            "/v1/github/setup-callback",
            params={"state": state, "installation_id": "9876", "setup_action": "install"},
            follow_redirects=False,
        )
        callback = client.get(
            "/v1/github/callback",
            params={"state": state, "code": "temporary-code"},
            follow_redirects=False,
        )
        assert "github=installation_not_accessible" in callback.headers["location"]
        assert client.get("/v1/organizations/org_acme/github/installations").json()["items"] == []
    finally:
        client.__exit__(None, None, None)

def test_callback_verifies_github_user_installation_and_persists_only_metadata():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        installations = client.get("/v1/organizations/org_acme/github/installations").json()["items"]
        repositories = client.get("/v1/organizations/org_acme/github/repositories").json()["items"]
        assert installations[0]["account_login"] == "acme"
        assert installations[0]["repository_count"] == 1
        assert repositories[0]["full_name"] == "acme/shop-api"
        assert repositories[0]["selected"] is False
        assert "token" not in str(installations).lower()
    finally:
        client.__exit__(None, None, None)


def test_install_callback_state_cannot_be_replayed():
    client, _, _ = create_test_client()
    try:
        state = connect_installation(client)
        replay = client.get(
            "/v1/github/callback",
            params={"state": state, "code": "temporary-code"},
            follow_redirects=False,
        )
        assert "github=invalid_state" in replay.headers["location"]
    finally:
        client.__exit__(None, None, None)


def test_repository_selection_and_scan_detect_supported_manifests():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        selected = client.post(
            "/v1/organizations/org_acme/github/repositories/12345/selection", json={"selected": True}
        )
        assert selected.status_code == 200
        scan = client.post("/v1/organizations/org_acme/github/repositories/12345/scan")
        assert scan.status_code == 200, scan.text
        assert scan.json()["scan_status"] == "completed"
        assert set(scan.json()["detected_technologies"]) == {"docker", "docker-compose", "python", "github-actions"}
        assert "Dockerfile" in scan.json()["detected_files"]
    finally:
        client.__exit__(None, None, None)


def test_scan_requires_repository_selection():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        response = client.post("/v1/organizations/org_acme/github/repositories/12345/scan")
        assert response.status_code == 409
    finally:
        client.__exit__(None, None, None)


def test_branches_require_org_membership_and_installation():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        response = client.get("/v1/organizations/org_acme/github/repositories/12345/branches")
        assert response.status_code == 200
        assert [item["name"] for item in response.json()["items"]] == ["main", "develop"]
    finally:
        client.__exit__(None, None, None)


def test_webhook_signature_validation_and_duplicate_delivery_handling():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        payload = b'{"action":"push","ref":"refs/heads/main","after":"deadbeef","installation":{"id":9876},"repository":{"id":12345}}'
        signature = "sha256=" + hmac.new(b"webhook-test-secret", payload, hashlib.sha256).hexdigest()
        headers = {
            "X-GitHub-Event": "push",
            "X-GitHub-Delivery": "delivery-001",
            "X-Hub-Signature-256": signature,
            "Content-Type": "application/json",
        }
        first = client.post("/v1/github/webhooks", content=payload, headers=headers)
        second = client.post("/v1/github/webhooks", content=payload, headers=headers)
        assert first.status_code == 202
        assert first.json()["processing"] == "ignored_repository_not_selected"
        assert second.json()["duplicate"] is True
        invalid = client.post(
            "/v1/github/webhooks",
            content=payload,
            headers={**headers, "X-GitHub-Delivery": "delivery-002", "X-Hub-Signature-256": "sha256=wrong"},
        )
        assert invalid.status_code == 401
    finally:
        client.__exit__(None, None, None)


def test_selected_repository_push_is_recorded_but_not_executed():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        client.post("/v1/organizations/org_acme/github/repositories/12345/selection", json={"selected": True})
        payload = b'{"action":"push","ref":"refs/heads/main","after":"deadbeef","installation":{"id":9876},"repository":{"id":12345}}'
        signature = "sha256=" + hmac.new(b"webhook-test-secret", payload, hashlib.sha256).hexdigest()
        response = client.post(
            "/v1/github/webhooks",
            content=payload,
            headers={
                "X-GitHub-Event": "push",
                "X-GitHub-Delivery": "delivery-003",
                "X-Hub-Signature-256": signature,
                "Content-Type": "application/json",
            },
        )
        assert response.status_code == 202
        assert response.json()["processing"] == "repository_event_recorded"
    finally:
        client.__exit__(None, None, None)


def test_disconnecting_installation_unselects_repositories():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        client.post("/v1/organizations/org_acme/github/repositories/12345/selection", json={"selected": True})
        response = client.post("/v1/organizations/org_acme/github/installations/9876/disconnect")
        assert response.status_code == 200
        repositories = client.get("/v1/organizations/org_acme/github/repositories").json()["items"]
        assert repositories[0]["selected"] is False
    finally:
        client.__exit__(None, None, None)


def test_disconnected_installation_and_deleted_branch_do_not_enqueue_build_events():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        client.post("/v1/organizations/org_acme/github/repositories/12345/selection", json={"selected": True})
        client.post("/v1/organizations/org_acme/github/installations/9876/disconnect")
        payload = b'{"ref":"refs/heads/main","after":"deadbeef","installation":{"id":9876},"repository":{"id":12345}}'
        signature = "sha256=" + hmac.new(b"webhook-test-secret", payload, hashlib.sha256).hexdigest()
        response = client.post(
            "/v1/github/webhooks", content=payload,
            headers={
                "X-GitHub-Event": "push", "X-GitHub-Delivery": "delivery-disconnected",
                "X-Hub-Signature-256": signature, "Content-Type": "application/json",
            },
        )
        assert response.status_code == 202
        assert response.json()["processing"] == "ignored_installation_not_connected"
    finally:
        client.__exit__(None, None, None)


def test_deleted_branch_push_is_ignored():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        client.post("/v1/organizations/org_acme/github/repositories/12345/selection", json={"selected": True})
        payload = b'{"ref":"refs/heads/main","after":"0000000000000000000000000000000000000000","deleted":true,"installation":{"id":9876},"repository":{"id":12345}}'
        signature = "sha256=" + hmac.new(b"webhook-test-secret", payload, hashlib.sha256).hexdigest()
        response = client.post(
            "/v1/github/webhooks", content=payload,
            headers={
                "X-GitHub-Event": "push", "X-GitHub-Delivery": "delivery-deleted-branch",
                "X-Hub-Signature-256": signature, "Content-Type": "application/json",
            },
        )
        assert response.status_code == 202
        assert response.json()["processing"] == "ignored_branch_deleted"
    finally:
        client.__exit__(None, None, None)


def test_cross_organization_repository_access_is_not_found():
    client, _, _ = create_test_client()
    try:
        connect_installation(client)
        response = client.get("/v1/organizations/org_other/github/repositories")
        assert response.status_code == 404
    finally:
        client.__exit__(None, None, None)



def test_internal_provisioning_pr_requires_internal_key_and_selected_repo():
    client, app, github = create_test_client()
    try:
        connect_installation(client)
        response = client.post(
            "/v1/organizations/org_acme/github/repositories/12345/selection",
            json={"selected": True},
        )
        assert response.status_code == 200, response.text
        payload = {
            "repository_id": "12345", "base_branch": "main",
            "branch_name": "byoc/provisioning/pstk_" + "a" * 32 + "/pdlv_" + "b" * 32,
            "title": "BYOC infrastructure export", "body": "Review the generated Terraform source.",
            "files": [{"path": "infra/byoc/pstk_" + "a" * 32 + "/main.tf", "content": "terraform {}\n"}],
        }
        denied = client.post("/v1/internal/organizations/org_acme/repositories/12345/provisioning-pr", json=payload)
        assert denied.status_code == 403
        allowed = client.post(
            "/v1/internal/organizations/org_acme/repositories/12345/provisioning-pr",
            headers={"X-Internal-Service-Key": "local-test-key"}, json=payload,
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["pull_request_url"].endswith("/pull/42")
        assert github.last_provisioning_pr["files"][0]["path"].startswith("infra/byoc/")
    finally:
        client.__exit__(None, None, None)


def test_internal_provisioning_pr_rejects_path_traversal():
    client, app, github = create_test_client()
    try:
        connect_installation(client)
        selection = client.post(
            "/v1/organizations/org_acme/github/repositories/12345/selection",
            json={"selected": True},
        )
        assert selection.status_code == 200, selection.text
        payload = {
            "repository_id": "12345", "base_branch": "main",
            "branch_name": "byoc/provisioning/pstk_" + "a" * 32 + "/pdlv_" + "b" * 32,
            "title": "BYOC infrastructure export", "body": "Review the generated Terraform source.",
            "files": [{"path": "infra/byoc/../../.env", "content": "secret"}],
        }
        response = client.post(
            "/v1/internal/organizations/org_acme/repositories/12345/provisioning-pr",
            headers={"X-Internal-Service-Key": "local-test-key"}, json=payload,
        )
        assert response.status_code == 422
        assert github.last_provisioning_pr is None
    finally:
        client.__exit__(None, None, None)


def test_installation_token_requests_read_or_write_minimum_permissions():
    class FakeResponse:
        status_code = 201
        content = b'{"token":"short-lived-installation-token"}'

        @staticmethod
        def json():
            return {"token": "short-lived-installation-token"}

    class FakeHttpClient:
        def __init__(self):
            self.calls = []

        def request(self, method, url, *, headers, json, timeout):
            self.calls.append({"method": method, "url": url, "headers": headers, "json": json})
            return FakeResponse()

    transport = FakeHttpClient()
    client = GitHubAppClient(settings(), http_client=transport)
    client._app_jwt = lambda: "test-app-jwt"

    assert client.create_installation_token("9876") == "short-lived-installation-token"
    assert transport.calls[-1]["json"]["permissions"] == {
        "contents": "read", "metadata": "read", "pull_requests": "read",
    }

    assert client.create_installation_token("9876", write=True) == "short-lived-installation-token"
    assert transport.calls[-1]["json"]["permissions"] == {
        "contents": "write", "metadata": "read", "pull_requests": "write",
    }


def test_free_workspace_cannot_read_private_github_repository_metadata():
    client, _app, _github = create_test_client(paid=False)
    try:
        response = client.get("/v1/organizations/org_acme/github/repositories")
        assert response.status_code == 402, response.text
    finally:
        client.__exit__(None, None, None)
