from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.kubernetes_execution import KubernetesTerraformRunner, build_execution_job
from app.executor import TerraformError


class FakeKubernetesAPI:
    def __init__(self, *, access_modes=None, exit_code=0, output=b"terraform output\n"):
        self.access_modes = access_modes or ["ReadWriteMany"]
        self.exit_code = exit_code
        self.output = output
        self.calls = []

    def request(self, method, path, *, payload=None):
        self.calls.append((method, path, payload))
        if method == "GET" and "/namespaces/" in path and path.endswith("/serviceaccounts/byoc-execution-job"):
            return {"metadata": {"name": "byoc-execution-job"}, "automountServiceAccountToken": False}
        if method == "GET" and "/namespaces/" in path and path.count("/") == 4:
            return {"metadata": {"labels": {"pod-security.kubernetes.io/enforce": "restricted", "pod-security.kubernetes.io/audit": "restricted"}}}
        if method == "GET" and "/runtimeclasses/" in path:
            return {"metadata": {"name": "gvisor"}, "handler": "runsc"}
        if method == "GET" and "/persistentvolumeclaims/" in path:
            return {"spec": {"accessModes": self.access_modes, "volumeMode": "Filesystem"}, "status": {"phase": "Bound"}}
        if method == "POST" and "/jobs" in path:
            command = payload["spec"]["template"]["spec"]["containers"][0]["command"]
            output_path = Path(command[command.index("--output-file") + 1])
            output_path.write_bytes(self.output)
            return {"metadata": {**payload["metadata"], "uid": "test-job-uid"}}
        if method == "GET" and "/jobs/" in path:
            return {"status": {"succeeded": 1} if self.exit_code == 0 else {"failed": 1}}
        if method == "GET" and "/pods?" in path:
            return {"items": [{"status": {"containerStatuses": [{"state": {"terminated": {"exitCode": self.exit_code}}}]}}]}
        return {}

    def close(self):
        pass


def _settings(tmp_path: Path, **overrides):
    values = dict(
        app_env="test",
        terraform_work_root=str(tmp_path / "shared-work"),
        execution_namespace="byoc-execution",
        execution_runtime_class="gvisor",
        execution_image="registry.example/byoc/provisioning@sha256:" + "a" * 64,
        execution_workspace_pvc="byoc-execution-workspaces",
        execution_workspace_mount_path=str(tmp_path / "shared-work"),
        execution_service_account="byoc-execution-job",
        execution_job_ttl_seconds=300,
        execution_poll_seconds=0.1,
        execution_cpu_request="500m",
        execution_cpu_limit="2",
        execution_memory_request="512Mi",
        execution_memory_limit="2Gi",
        execution_secret_ttl_seconds=2400,
        execution_credential_roots=(str(tmp_path / "identity"),),
        terraform_max_output_bytes=65536,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _aws_env():
    return {
        "AWS_ACCESS_KEY_ID": "ASIA1234567890123456",
        "AWS_SECRET_ACCESS_KEY": "temporary-secret",
        "AWS_SESSION_TOKEN": "temporary-session-token",
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "AWS_EC2_METADATA_DISABLED": "true",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/workspace/.home",
        "TMPDIR": "/workspace/.tmp",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TF_IN_AUTOMATION": "1",
        "TF_INPUT": "0",
        "TF_CLI_ARGS": "",
        "TF_LOG": "off",
        "CHECKPOINT_DISABLE": "1",
    }


def test_job_manifest_uses_runtime_class_restricted_identity_and_workspace_subpath():
    manifest = build_execution_job(
        name="byoc-tf-a1", namespace="byoc-execution", secret_name="byoc-secret-a1",
        image="registry.example/byoc/provisioning@sha256:" + "b" * 64,
        runtime_class="gvisor", service_account="byoc-execution-job",
        workspace_pvc="byoc-execution-workspaces",
        workspace_mount_path="/var/lib/byoc-execution/job-a1", workspace_sub_path="job-a1",
        workdir="/var/lib/byoc-execution/job-a1", runner_command=["/usr/local/bin/python", "sandbox.py"],
        timeout_seconds=600, cpu_request="500m", cpu_limit="2",
        memory_request="512Mi", memory_limit="2Gi", job_ttl_seconds=300,
        env_keys=("AWS_ACCESS_KEY_ID", "AWS_SESSION_TOKEN"),
    )
    pod = manifest["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert pod["runtimeClassName"] == "gvisor"
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert container["resources"]["limits"]["ephemeral-storage"] == "1Gi"
    assert pod["volumes"][1]["secret"]["defaultMode"] == 288
    assert container["volumeMounts"][0]["subPath"] == "job-a1"
    assert container["volumeMounts"][0]["mountPath"] == "/var/lib/byoc-execution/job-a1"
    assert [item["name"] for item in container["env"]] == ["AWS_ACCESS_KEY_ID", "AWS_SESSION_TOKEN"]
    assert manifest["spec"]["backoffLimit"] == 0


def test_kubernetes_runner_creates_disposable_secret_and_job_and_returns_bounded_output(tmp_path):
    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    workdir = root / "byoc-job-tenant-1"
    workdir.mkdir(mode=0o700)
    api = FakeKubernetesAPI()
    settings = _settings(tmp_path)
    runner = KubernetesTerraformRunner(settings, api=api, sleep=lambda _seconds: None)

    output = runner.run(
        binary="/usr/local/bin/terraform", args=["version"], cwd=workdir,
        env=_aws_env(), timeout=10, allowed_exit_codes=(0,),
        limits={"cpu_seconds": 30, "file_size_bytes": 1024 * 1024, "nofile": 128, "nproc": 64},
    )

    assert output == "terraform output\n"
    secret_call = next(call for call in api.calls if call[0] == "POST" and "/secrets" in call[1])
    job_call = next(call for call in api.calls if call[0] == "POST" and "/jobs" in call[1])
    assert api.calls.index(job_call) < api.calls.index(secret_call)
    secret = secret_call[2]
    assert secret["metadata"]["ownerReferences"][0]["uid"] == "test-job-uid"
    assert secret["immutable"] is True
    assert secret["metadata"]["annotations"]["byoc.io/credential-expected-expiry"]
    aws_secret = secret["data"]["env-aws-access-key-id"]
    assert base64.b64decode(aws_secret).decode() == "ASIA1234567890123456"
    pod_container = job_call[2]["spec"]["template"]["spec"]["containers"][0]
    assert not any("AWS_ACCESS_KEY_ID" in item and "value" in item for item in pod_container["env"])
    assert any(item["valueFrom"]["secretKeyRef"]["key"] == "env-aws-access-key-id" for item in pod_container["env"])
    assert any(call[0] == "DELETE" and "/jobs/" in call[1] for call in api.calls)
    assert any(call[0] == "DELETE" and "/secrets/" in call[1] for call in api.calls)
    assert not list(workdir.glob(".byoc-output-*"))


def test_kubernetes_runner_rejects_non_shared_workspace_claim(tmp_path):
    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    workdir = root / "byoc-job-job"
    workdir.mkdir(mode=0o700)
    api = FakeKubernetesAPI(access_modes=["ReadWriteOnce"])
    runner = KubernetesTerraformRunner(_settings(tmp_path), api=api)

    with pytest.raises(TerraformError) as captured:
        runner.run(
            binary="/usr/local/bin/terraform", args=["version"], cwd=workdir,
            env=_aws_env(), timeout=10, allowed_exit_codes=(0,),
            limits={"cpu_seconds": 30, "file_size_bytes": 1024 * 1024, "nofile": 128, "nproc": 64},
        )
    assert captured.value.code == "EXECUTION_PVC_NOT_SHARED"
    assert not any(call[0] == "POST" for call in api.calls)


def test_kubernetes_runner_maps_failed_container_exit_code_to_terraform_error(tmp_path):
    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    workdir = root / "byoc-job-job"
    workdir.mkdir(mode=0o700)
    api = FakeKubernetesAPI(exit_code=9, output=b"provider error: access denied")
    runner = KubernetesTerraformRunner(_settings(tmp_path), api=api, sleep=lambda _seconds: None)
    with pytest.raises(TerraformError) as captured:
        runner.run(
            binary="/usr/local/bin/terraform", args=["plan"], cwd=workdir,
            env=_aws_env(), timeout=10, allowed_exit_codes=(0,),
            limits={"cpu_seconds": 30, "file_size_bytes": 1024 * 1024, "nofile": 128, "nproc": 64},
        )
    assert captured.value.code == "TERRAFORM_COMMAND_FAILED"
    assert "access denied" in str(captured.value)


def test_kubernetes_runner_rejects_workspace_outside_shared_root(tmp_path):
    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    outside = tmp_path / "not-shared"
    outside.mkdir()
    runner = KubernetesTerraformRunner(_settings(tmp_path), api=FakeKubernetesAPI())
    with pytest.raises(TerraformError) as captured:
        runner._workspace(outside)
    assert captured.value.code == "EXECUTION_WORKSPACE_INVALID"


def test_kubernetes_runner_never_mounts_the_entire_shared_workspace_root(tmp_path):
    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    runner = KubernetesTerraformRunner(_settings(tmp_path), api=FakeKubernetesAPI())
    with pytest.raises(TerraformError) as captured:
        runner._workspace(root)
    assert captured.value.code == "EXECUTION_WORKSPACE_INVALID"


def test_production_settings_fail_closed_without_isolated_runtime(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "i" * 40)
    monkeypatch.setenv("PROVISIONING_EXTERNAL_ID_SECRET", "e" * 40)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://byoc:secret@db:5432/provisioning")
    monkeypatch.setenv("PROVISIONING_KMS_KEY_ID", "arn:aws:kms:ap-south-1:123456789012:key/abc")
    monkeypatch.setenv("PROVISIONING_PLATFORM_PRINCIPAL_ARN", "arn:aws:iam::123456789012:role/byoc-platform-provisioner")
    monkeypatch.setenv("PROVISIONING_EXECUTION_BACKEND", "local")

    settings = Settings.from_env()
    with pytest.raises(RuntimeError, match="isolated Kubernetes execution backend"):
        settings.validate("worker")


def test_production_settings_accept_only_digest_pinned_runtime_and_cilium(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "i" * 40)
    monkeypatch.setenv("PROVISIONING_EXTERNAL_ID_SECRET", "e" * 40)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://byoc:secret@db:5432/provisioning")
    monkeypatch.setenv("PROVISIONING_KMS_KEY_ID", "arn:aws:kms:ap-south-1:123456789012:key/abc")
    monkeypatch.setenv("PROVISIONING_PLATFORM_PRINCIPAL_ARN", "arn:aws:iam::123456789012:role/byoc-platform-provisioner")
    monkeypatch.setenv("PROVISIONING_EXECUTION_BACKEND", "kubernetes")
    monkeypatch.setenv("PROVISIONING_EXECUTION_NAMESPACE", "byoc-execution")
    monkeypatch.setenv("PROVISIONING_EXECUTION_RUNTIME_CLASS", "gvisor")
    monkeypatch.setenv("PROVISIONING_EXECUTION_IMAGE", "registry.example/byoc/provisioner@sha256:" + "a" * 64)
    monkeypatch.setenv("PROVISIONING_EXECUTION_WORKSPACE_PVC", "byoc-execution-workspaces")
    monkeypatch.setenv("PROVISIONING_WORK_ROOT", "/var/lib/byoc-execution")
    monkeypatch.setenv("PROVISIONING_EXECUTION_WORKSPACE_MOUNT_PATH", "/var/lib/byoc-execution")
    monkeypatch.setenv("PROVISIONING_EXECUTION_EGRESS_POLICY", "cilium_fqdn")
    monkeypatch.setenv("PROVISIONING_EXECUTION_SECRET_ENCRYPTION_CONFIRMED", "true")
    monkeypatch.setenv("PROVISIONING_EXECUTION_WORKSPACE_ENCRYPTION_CONFIRMED", "true")
    monkeypatch.setenv("PROVISIONING_EXECUTION_SECRET_AUDIT_REDACTION_CONFIRMED", "true")

    Settings.from_env().validate("worker")


def test_execution_service_account_must_not_mount_a_kubernetes_token():
    from app.kubernetes_execution import validate_execution_service_account
    validate_execution_service_account({"metadata": {"name": "byoc-execution-job"}, "automountServiceAccountToken": False}, "byoc-execution-job")
    with pytest.raises(TerraformError) as captured:
        validate_execution_service_account({"metadata": {"name": "byoc-execution-job"}, "automountServiceAccountToken": True}, "byoc-execution-job")
    assert captured.value.code == "EXECUTION_SERVICE_ACCOUNT_UNSAFE"


def test_runner_releases_workspace_lock_when_credential_handoff_fails(tmp_path):
    from app.execution_workspace_lock import acquire_workspace_lock, release_workspace_lock

    root = tmp_path / "shared-work"
    root.mkdir(mode=0o700)
    workdir = root / "byoc-job-invalid"
    workdir.mkdir(mode=0o700)
    runner = KubernetesTerraformRunner(_settings(tmp_path), api=FakeKubernetesAPI())
    env = _aws_env()
    env["DATABASE_URL"] = "must-not-cross-execution-boundary"
    with pytest.raises(TerraformError) as captured:
        runner.run(
            binary="/usr/local/bin/terraform", args=["version"], cwd=workdir,
            env=env, timeout=10, allowed_exit_codes=(0,),
            limits={"cpu_seconds": 30, "file_size_bytes": 1024 * 1024, "nofile": 128, "nproc": 64},
        )
    assert captured.value.code == "CREDENTIAL_ENVIRONMENT_REJECTED"
    fd = acquire_workspace_lock(root, workdir, blocking=False)
    release_workspace_lock(fd)


def test_kubernetes_api_reloads_rotated_projected_service_account_token(tmp_path):
    from app.kubernetes_execution import KubernetesAPI

    class RecordingClient:
        def __init__(self):
            self.headers_seen = []

        def request(self, method, url, *, json=None, headers=None):
            self.headers_seen.append(headers or {})

            class Response:
                status_code = 200
                content = b'{"ok": true}'

                @staticmethod
                def json():
                    return {"ok": True}

            return Response()

    token_file = tmp_path / "token"
    token_file.write_text("token-one", encoding="utf-8")
    api = KubernetesAPI.__new__(KubernetesAPI)
    api.base_url = "https://kubernetes.default.svc"
    api.token_file = str(token_file)
    api.client = RecordingClient()

    assert api.request("GET", "/api") == {"ok": True}
    token_file.write_text("token-two", encoding="utf-8")
    assert api.request("GET", "/api") == {"ok": True}
    assert api.client.headers_seen[0]["Authorization"] == "Bearer token-one"
    assert api.client.headers_seen[1]["Authorization"] == "Bearer token-two"


def test_kubernetes_runner_rejects_symlinked_workspace_root(tmp_path):
    real_root = tmp_path / "real-work"
    real_root.mkdir(mode=0o700)
    workspace = real_root / "byoc-job-symlink-root"
    workspace.mkdir(mode=0o700)
    root_link = tmp_path / "work-link"
    root_link.symlink_to(real_root, target_is_directory=True)
    settings = _settings(tmp_path, terraform_work_root=str(root_link), execution_workspace_mount_path=str(root_link))
    runner = KubernetesTerraformRunner(settings, api=FakeKubernetesAPI())
    with pytest.raises(TerraformError) as captured:
        runner._workspace(workspace)
    assert captured.value.code == "EXECUTION_WORKSPACE_INVALID"


def test_execution_job_rejects_unpinned_image_digest():
    with pytest.raises(TerraformError) as captured:
        build_execution_job(
            name="byoc-tf-unpinned", namespace="byoc-execution", secret_name="byoc-secret",
            image="registry.example/byoc/provisioning:latest", runtime_class="gvisor",
            service_account="byoc-execution-job", workspace_pvc="byoc-execution-workspaces",
            workspace_mount_path="/var/lib/byoc-execution/job-a", workspace_sub_path="job-a",
            workdir="/var/lib/byoc-execution/job-a", runner_command=["/usr/local/bin/python", "sandbox.py"],
            timeout_seconds=600, cpu_request="500m", cpu_limit="2", memory_request="512Mi",
            memory_limit="2Gi", job_ttl_seconds=300, env_keys=("AWS_SESSION_TOKEN",),
        )
    assert captured.value.code == "EXECUTION_IMAGE_UNPINNED"
