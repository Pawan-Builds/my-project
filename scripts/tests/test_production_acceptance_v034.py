from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts import run_cloud_acceptance_v034 as cloud
from scripts import verify_deployment_runtime_v034 as runtime
from scripts import verify_kubernetes_execution_v034 as k8s
from scripts import verify_release_databases_v034 as dbgate


def test_schema_contract_loads_real_organization_and_deployment_models():
    org = dbgate.load_schema_contract("organizations", "services/organization-service/app/db.py")
    deployments = dbgate.load_schema_contract("deployments", "services/deployment-service/app/db.py")
    assert {"organizations", "organization_memberships", "projects"} <= set(org)
    assert "deployment_reconciliation_evidence" in deployments
    assert "organization_id" in deployments["deployments"]


def test_database_gate_fails_closed_when_one_service_url_is_missing():
    try:
        dbgate.run_gate(environ={})
    except dbgate.GateError as exc:
        assert "Missing required database connection variables" in str(exc)
        assert "provisioning" in str(exc)
    else:
        raise AssertionError("Release DB gate accepted absent production DB URLs")


def test_database_gate_rejects_sqlite_as_production_backend():
    with pytest.raises(dbgate.GateError, match="must use PostgreSQL"):
        dbgate.inspect_database("organizations", "sqlite:///./local.db", {"organizations": {"id"}})


def test_kubernetes_probe_url_requires_allowlist_for_allowed_host():
    assert k8s._check_probe_url("https://registry.terraform.io/", allowed=True) == "registry.terraform.io"
    with pytest.raises(k8s.ClusterGateError, match="must match the policy allow-list"):
        k8s._check_probe_url("https://example.com/", allowed=True)
    with pytest.raises(k8s.ClusterGateError, match="must not"):
        k8s._check_probe_url("https://registry.terraform.io/", allowed=False)


def test_kubernetes_probe_image_must_be_pinned():
    with pytest.raises(k8s.ClusterGateError, match="pinned"):
        k8s.run_egress_probe("ctx", "ns", "gvisor", "curlimages/curl:latest",
                             "https://registry.terraform.io/", "https://example.com/")


def test_cloud_canary_requires_exact_confirmation_before_terraform_mutation():
    with patch.object(cloud, "verify_identity", return_value={"provider": "aws", "target_id": "123456789012"}), \
         patch.object(cloud, "_command") as runner:
        with pytest.raises(cloud.AcceptanceError, match="exactly equal"):
            cloud.run_canary("aws", "123456789012", "ap-south-1", execute=True,
                             confirm_target="123456789011")
        runner.assert_not_called()


def test_cloud_identity_only_never_invokes_terraform():
    with patch.object(cloud, "verify_identity", return_value={"provider": "gcp", "target_id": "byoc-test-123"}), \
         patch.object(cloud, "_command") as runner:
        report = cloud.run_canary("gcp", "byoc-test-123", "asia-south1", execute=False,
                                  confirm_target=None)
    assert report["status"] == "IDENTITY_ONLY"
    assert report["mutations_authorized"] is False
    runner.assert_not_called()


def test_cloud_canary_runs_destroy_even_after_success(tmp_path: Path):
    calls = []
    def fake_command(args, *, timeout=60, env=None):
        calls.append(args)
        if "output" in args:
            return subprocess.CompletedProcess(args, 0, json.dumps({"resource_id": {"value": "test-id"}}), "")
        return subprocess.CompletedProcess(args, 0, "", "")
    with patch.object(cloud, "verify_identity", return_value={"provider": "aws", "target_id": "123456789012"}), \
         patch.object(cloud, "_command", side_effect=fake_command):
        report = cloud.run_canary("aws", "123456789012", "ap-south-1", execute=True,
                                  confirm_target="123456789012", evidence_root=tmp_path)
    assert report["status"] == "PASS"
    assert report["cleanup_status"] == "PASS"
    assert any("destroy" in call for call in calls)
    assert not list(tmp_path.iterdir())


def test_probe_runtime_image_requires_digest():
    with pytest.raises(runtime.RuntimeAcceptanceError, match="SHA-256 digest"):
        runtime.validate_image("nginx:latest")
    runtime.validate_image("nginx@sha256:" + "a" * 64)


def test_live_runtime_canary_requires_exact_target_confirmation():
    with patch.object(runtime, "docker_context", return_value="local"):
        result = runtime.main(["--runtime", "compose", "--target", "local", "--probe-image",
                               "busybox@sha256:" + "a" * 64, "--execute", "--confirm-target", "other"])
    assert result == 2



def test_cloud_terraform_uses_the_same_explicit_aws_profile(tmp_path: Path):
    captured_env = []
    calls = []
    def fake_command(args, *, timeout=60, env=None):
        calls.append(args)
        captured_env.append(dict(env or {}))
        if "output" in args:
            return subprocess.CompletedProcess(args, 0, json.dumps({"resource_id": {"value": "test-id"}}), "")
        return subprocess.CompletedProcess(args, 0, "", "")
    with patch.object(cloud, "verify_identity", return_value={"provider": "aws", "target_id": "123456789012"}), \
         patch.object(cloud, "_command", side_effect=fake_command):
        with patch.dict("os.environ", {"AWS_ACCESS_KEY_ID": "ambient", "AWS_SECRET_ACCESS_KEY": "ambient-secret"}):
            report = cloud.run_canary("aws", "123456789012", "ap-south-1", execute=True,
                                      confirm_target="123456789012", profile="production", evidence_root=tmp_path)
    assert report["status"] == "PASS"
    assert captured_env and all(item.get("AWS_PROFILE") == "production" for item in captured_env)
    assert all("AWS_ACCESS_KEY_ID" not in item and "AWS_SECRET_ACCESS_KEY" not in item for item in captured_env)


def test_cloud_canary_retains_state_and_reports_path_when_cleanup_fails(tmp_path: Path):
    def fake_command(args, *, timeout=60, env=None):
        if "apply" in args or "destroy" in args:
            raise cloud.AcceptanceError("simulated terraform failure")
        return subprocess.CompletedProcess(args, 0, "", "")
    with patch.object(cloud, "verify_identity", return_value={"provider": "aws", "target_id": "123456789012"}), \
         patch.object(cloud, "_command", side_effect=fake_command):
        with pytest.raises(cloud.AcceptanceError, match="state and workspace retained"):
            cloud.run_canary("aws", "123456789012", "ap-south-1", execute=True,
                             confirm_target="123456789012", evidence_root=tmp_path)
    retained = list(tmp_path.glob("aws-*-*"))
    assert len(retained) == 1
    assert (retained[0] / "terraform.tfstate").exists() is False  # Terraform never completed a state write in this test.


def test_gcp_acceptance_rejects_terraform_only_credentials_that_could_change_principal():
    with patch.dict("os.environ", {"GOOGLE_CREDENTIALS": "ambient-other-principal"}, clear=True):
        with pytest.raises(cloud.AcceptanceError, match="Terraform-only GCP credential overrides"):
            cloud.verify_identity("gcp", "byoc-test-123", "asia-south1")


def test_gcp_acceptance_uses_adc_token_for_exact_project_lookup(monkeypatch):
    import sys
    from types import ModuleType

    seen = {}
    class Credentials:
        token = None
        def refresh(self, request):
            self.token = "adc-token-not-logged"
    credentials = Credentials()
    google = ModuleType("google")
    google.__path__ = []
    auth = ModuleType("google.auth")
    auth.default = lambda scopes: (credentials, None)
    transport = ModuleType("google.auth.transport")
    transport.__path__ = []
    requests = ModuleType("google.auth.transport.requests")
    requests.Request = lambda: object()
    google.auth = auth
    auth.transport = transport
    transport.requests = requests

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_args): return None
        def read(self): return json.dumps({"projectId": "byoc-test-123", "projectNumber": "123456789", "state": "ACTIVE"}).encode()

    def open_url(request, timeout):
        seen["authorization"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        return Response()

    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.auth", auth)
    monkeypatch.setitem(sys.modules, "google.auth.transport", transport)
    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", requests)
    monkeypatch.setattr(cloud.urllib.request, "urlopen", open_url)
    monkeypatch.delenv("GOOGLE_CREDENTIALS", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("GOOGLE_CLOUD_KEYFILE_JSON", raising=False)
    monkeypatch.delenv("GOOGLE_IMPERSONATE_SERVICE_ACCOUNT", raising=False)
    identity = cloud.verify_identity("gcp", "byoc-test-123", "asia-south1")
    assert identity["project_number"] == "123456789"
    assert seen["authorization"] == "Bearer adc-token-not-logged"
    assert seen["timeout"] == 20


def test_kubernetes_egress_probe_requires_exact_context_confirmation():
    with patch.object(k8s, "kubectl", return_value="production"):
        result = k8s.main(["--context", "production", "--execute-probe", "--probe-image",
                           "curlimages/curl@sha256:" + "a" * 64, "--confirm-context", "staging"])
    assert result == 2


def test_helm_runtime_acceptance_is_a_supported_digest_pinned_canary():
    image = "nginxinc/nginx-unprivileged@sha256:" + "a" * 64
    with patch.object(runtime, "helm_canary", return_value={
        "runtime": "helm", "rollback_status": "PASS", "restored_image": image,
    }) as canary:
        result = runtime.main([
            "--runtime", "helm", "--target", "staging-context", "--probe-image", image,
            "--execute", "--confirm-target", "staging-context",
        ])
    assert result == 0
    canary.assert_called_once_with(image, "staging-context")
