from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.credential_handoff import CredentialHandoff
from app.executor import TerraformError


def _aws_env():
    return {
        "AWS_ACCESS_KEY_ID": "ASIA1234567890123456",
        "AWS_SECRET_ACCESS_KEY": "short-lived-secret",
        "AWS_SESSION_TOKEN": "short-lived-session",
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "AWS_EC2_METADATA_DISABLED": "true",
        "PATH": "/usr/bin:/bin", "HOME": "/job/.home", "TMPDIR": "/job/.tmp",
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
        "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "TF_CLI_ARGS": "", "TF_LOG": "off", "CHECKPOINT_DISABLE": "1",
    }


def _handoff(root: Path):
    return CredentialHandoff(SimpleNamespace(execution_credential_roots=(str(root),)))


def test_handoff_accepts_only_ephemeral_aws_credentials_and_secrets_values(tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    bundle = _handoff(tmp_path).prepare(_aws_env(), workdir, ttl_seconds=900)
    values = {key: base64.b64decode(value).decode() for key, value in bundle.secret_data.items() if key.startswith("env-")}
    assert values["env-aws-access-key-id"] == "ASIA1234567890123456"
    assert values["env-aws-secret-access-key"] == "short-lived-secret"
    secret = bundle.secret_manifest(namespace="byoc-execution", name="secret-a", labels={})
    assert secret["immutable"] is True
    assert secret["metadata"]["annotations"]["byoc.io/credential-expected-expiry"].endswith("Z")


def test_handoff_rejects_control_plane_secrets_and_long_lived_aws_keys(tmp_path):
    workdir = tmp_path / "work"
    workdir.mkdir()
    env = _aws_env()
    env["DATABASE_URL"] = "postgresql://must-not-pass"
    with pytest.raises(TerraformError) as captured:
        _handoff(tmp_path).prepare(env, workdir, ttl_seconds=900)
    assert captured.value.code == "CREDENTIAL_ENVIRONMENT_REJECTED"

    env = _aws_env()
    env["AWS_ACCESS_KEY_ID"] = "AKIA1234567890123456"
    with pytest.raises(TerraformError) as captured:
        _handoff(tmp_path).prepare(env, workdir, ttl_seconds=900)
    assert captured.value.code == "AWS_CREDENTIALS_NOT_EPHEMERAL"


def test_handoff_moves_azure_oidc_token_and_rewrites_backend_token_path(tmp_path):
    root = tmp_path / "identity"
    root.mkdir()
    token = root / "azure-token"
    state_token = root / "azure-state-token"
    token.write_text("signed-oidc-token", encoding="utf-8")
    state_token.write_text("signed-state-token", encoding="utf-8")
    token.chmod(0o400)
    state_token.chmod(0o400)
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / "backend.hcl").write_text(f'oidc_token_file_path = "{state_token}"\n', encoding="utf-8")
    env = {
        "PATH": "/usr/bin:/bin", "HOME": str(workdir / ".home"), "TMPDIR": str(workdir / ".tmp"),
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "ARM_TENANT_ID": "tenant",
        "ARM_SUBSCRIPTION_ID": "subscription", "ARM_USE_OIDC": "true", "ARM_USE_CLI": "false",
        "ARM_USE_MSI": "false", "ARM_USE_AZUREAD": "true", "ARM_SKIP_PROVIDER_REGISTRATION": "true",
        "ARM_CLIENT_ID": "client", "ARM_OIDC_TOKEN_FILE_PATH": str(token),
        "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "TF_CLI_ARGS": "", "TF_LOG": "off", "CHECKPOINT_DISABLE": "1",
    }
    bundle = _handoff(root).prepare(env, workdir, ttl_seconds=900)
    assert bundle.env["ARM_OIDC_TOKEN_FILE_PATH"].endswith("/azure-oidc-token")
    assert base64.b64decode(bundle.secret_data["azure-oidc-token"]).decode() == "signed-oidc-token"
    assert base64.b64decode(bundle.secret_data["azure-state-oidc-token"]).decode() == "signed-state-token"
    rewritten = (workdir / "backend.hcl").read_text(encoding="utf-8")
    assert str(state_token) not in rewritten
    assert "/run/byoc-execution-secrets/azure-state-oidc-token" in rewritten


def test_handoff_moves_gcp_external_account_and_subject_token(tmp_path):
    root = tmp_path / "identity"
    root.mkdir()
    token = root / "gcp-subject-token"
    token.write_text("gcp-subject-token", encoding="utf-8")
    token.chmod(0o400)
    config_path = root / "adc.json"
    config_path.write_text(json.dumps({
        "type": "external_account",
        "audience": "//iam.googleapis.com/projects/123/locations/global/workloadIdentityPools/byoc/providers/byoc",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
        "token_url": "https://sts.googleapis.com/v1/token",
        "credential_source": {"file": str(token), "format": {"type": "text"}},
    }), encoding="utf-8")
    config_path.chmod(0o400)
    workdir = tmp_path / "work"
    workdir.mkdir()
    env = {**_aws_env(), "GOOGLE_APPLICATION_CREDENTIALS": str(config_path)}
    # Remove unrelated AWS values to model GCP-only provider execution.
    env = {key: value for key, value in env.items() if not key.startswith("AWS_")}
    bundle = _handoff(root).prepare(env, workdir, ttl_seconds=900)
    assert bundle.env["GOOGLE_APPLICATION_CREDENTIALS"].endswith("/gcp-external-account.json")
    rewritten = json.loads(base64.b64decode(bundle.secret_data["gcp-external-account.json"]))
    assert rewritten["credential_source"]["file"] == "/run/byoc-execution-secrets/gcp-subject-token"
    assert base64.b64decode(bundle.secret_data["gcp-subject-token"]).decode() == "gcp-subject-token"


def test_handoff_rejects_gcp_service_account_key_and_remote_token_source(tmp_path):
    root = tmp_path / "identity"
    root.mkdir()
    workdir = tmp_path / "work"
    workdir.mkdir()
    key_file = root / "key.json"
    key_file.write_text('{"type":"service_account","private_key":"secret"}', encoding="utf-8")
    key_file.chmod(0o400)
    env = {"PATH": "/bin", "HOME": str(workdir), "TMPDIR": str(workdir), "LANG": "C", "LC_ALL": "C",
           "GOOGLE_APPLICATION_CREDENTIALS": str(key_file)}
    with pytest.raises(TerraformError) as captured:
        _handoff(root).prepare(env, workdir, ttl_seconds=900)
    assert captured.value.code == "GCP_WIF_CONFIG_REQUIRED"

    url_file = root / "url.json"
    url_file.write_text(json.dumps({
        "type": "external_account",
        "audience": "//iam.googleapis.com/projects/123/locations/global/workloadIdentityPools/byoc/providers/byoc",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
        "token_url": "https://sts.googleapis.com/v1/token",
        "credential_source": {"url": "http://169.254.169.254/latest/meta-data"},
    }), encoding="utf-8")
    url_file.chmod(0o400)
    env["GOOGLE_APPLICATION_CREDENTIALS"] = str(url_file)
    with pytest.raises(TerraformError) as captured:
        _handoff(root).prepare(env, workdir, ttl_seconds=900)
    assert captured.value.code == "GCP_WIF_SOURCE_UNSUPPORTED"


def test_handoff_rejects_symlink_and_files_outside_approved_roots(tmp_path):
    root = tmp_path / "identity"
    root.mkdir()
    outside = tmp_path / "outside-token"
    outside.write_text("token")
    outside.chmod(0o400)
    link = root / "token"
    link.symlink_to(outside)
    workdir = tmp_path / "work"
    workdir.mkdir()
    env = {
        "PATH": "/bin", "HOME": str(workdir), "TMPDIR": str(workdir), "LANG": "C", "LC_ALL": "C",
        "ARM_TENANT_ID": "tenant", "ARM_SUBSCRIPTION_ID": "sub", "ARM_USE_OIDC": "true",
        "ARM_USE_CLI": "false", "ARM_USE_MSI": "false", "ARM_USE_AZUREAD": "true",
        "ARM_SKIP_PROVIDER_REGISTRATION": "true", "ARM_CLIENT_ID": "client", "ARM_OIDC_TOKEN_FILE_PATH": str(link),
    }
    with pytest.raises(TerraformError) as captured:
        _handoff(root).prepare(env, workdir, ttl_seconds=900)
    assert captured.value.code == "CREDENTIAL_FILE_UNSAFE"
