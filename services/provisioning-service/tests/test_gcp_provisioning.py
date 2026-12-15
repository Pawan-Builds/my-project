from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import Settings
from app.crypto import ArtifactCipher
from app.db import CloudTarget, ProvisioningStack
from app.executor import (
    GCPWorkloadCredentials,
    GCPWorkloadIdentityProvider,
    MultiCloudRoleProvider,
    TerraformError,
    TerraformExecutor,
    TEMPLATES,
    validate_template_inputs,
)
from app.main import create_app
from app.schemas import TargetCreate
from platform_common.auth import get_current_user


def gcp_target_payload(**overrides):
    payload = {
        "name": "GCP sandbox",
        "provider": "gcp",
        "account_id": "customer-gcp-12345",
        "region": "asia-south1",
        "state_bucket": "customer-byoc-tfstate-12345",
        "state_key_prefix": "byoc/provisioning",
        "gcp_service_account_email": "byoc-provisioner@customer-gcp-12345.iam.gserviceaccount.com",
        "gcp_state_project_id": "customer-state-12345",
        "gcp_state_service_account_email": "byoc-tfstate@customer-state-12345.iam.gserviceaccount.com",
    }
    payload.update(overrides)
    return payload


def settings_for(db_url: str, credentials_file: str = "/run/gcp/credentials.json") -> Settings:
    return Settings(
        database_url=db_url,
        internal_service_key="unit-test-internal-service-key-not-real",
        organization_service_url="http://organizations.test",
        entitlements_url="http://entitlements.test",
        github_integration_url="http://github.test",
        app_env="test",
        external_id_secret="unit-test-external-id-pepper-not-real",
        plan_encryption_key=Fernet.generate_key().decode("ascii"),
        kms_key_id="",
        platform_principal_arn="arn:aws:iam::111122223333:role/ByocProvisioning",
        terraform_bin="terraform",
        terraform_work_root="/tmp/byoc-terraform-gcp-tests",
        worker_poll_seconds=1,
        worker_lease_seconds=1800,
        worker_timeout_seconds=120,
        plan_ttl_seconds=1800,
        max_attempts=2,
        gcp_enabled=True,
        gcp_auth_mode="workload_identity",
        gcp_credentials_file=credentials_file,
    )


def test_gcp_target_schema_accepts_separate_target_and_state_service_accounts():
    payload = TargetCreate.model_validate(gcp_target_payload())
    assert payload.provider == "gcp"
    assert payload.account_id == "customer-gcp-12345"
    assert payload.gcp_state_project_id == "customer-state-12345"
    assert payload.gcp_service_account_email != payload.gcp_state_service_account_email
    assert payload.role_arn is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"account_id": "INVALID_Project"},
        {"account_id": "short"},
        {"gcp_state_project_id": "bad/project"},
        {"gcp_service_account_email": "not-an-email"},
        {"gcp_state_service_account_email": "not-an-email"},
        {"gcp_state_service_account_email": "byoc-provisioner@customer-gcp-12345.iam.gserviceaccount.com"},
        {"gcp_service_account_email": "byoc-provisioner@another-project.iam.gserviceaccount.com"},
        {"gcp_state_service_account_email": "byoc-tfstate@wrong-project.iam.gserviceaccount.com"},
        {"state_bucket": "Invalid_Bucket"},
        {"state_bucket": "1.2.3.4"},
        {"state_bucket": "bad.-bucket-name"},
        {"role_arn": "arn:aws:iam::123456789012:role/wrong-provider"},
        {"tenant_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_gcp_target_schema_rejects_invalid_identifiers_and_cross_provider_fields(overrides):
    with pytest.raises(Exception):
        TargetCreate.model_validate(gcp_target_payload(**overrides))


def test_gcp_template_inputs_are_strict_and_sandbox_prefixed():
    assert validate_template_inputs("secure_gcp_storage_bucket", {"bucket_name": "byoc-assets-12345"}) == {
        "bucket_name": "byoc-assets-12345"
    }
    assert validate_template_inputs("gcp_artifact_registry", {"repository_id": "byoc-api"}) == {
        "repository_id": "byoc-api"
    }
    with pytest.raises(TerraformError):
        validate_template_inputs("secure_gcp_storage_bucket", {"bucket_name": "customer-assets-12345"})
    with pytest.raises(TerraformError):
        validate_template_inputs("gcp_artifact_registry", {"repository_id": "byoc-api", "format": "MAVEN"})
    with pytest.raises(TerraformError):
        validate_template_inputs("secure_gcp_storage_bucket", {"bucket_name": "byoc-" + "a" * 63})
    with pytest.raises(TerraformError):
        validate_template_inputs("gcp_artifact_registry", {"repository_id": "byoc-" + "a" * 59})


def test_gcp_templates_are_version_pinned_and_security_hardened():
    root = Path(__file__).parents[1] / "app" / "templates"
    storage = (root / "secure_gcp_storage_bucket.tf").read_text()
    artifact = (root / "gcp_artifact_registry.tf").read_text()
    assert TEMPLATES["secure_gcp_storage_bucket"]["version"] == "0.16.0"
    assert TEMPLATES["gcp_artifact_registry"]["version"] == "0.16.0"
    assert 'version = "= 8.12.0"' in storage
    assert "uniform_bucket_level_access = true" in storage
    assert 'public_access_prevention    = "enforced"' in storage
    assert "versioning" in storage
    assert 'version = "= 8.12.0"' in artifact
    assert 'format        = "DOCKER"' in artifact
    assert "immutable_tags = true" in artifact
    assert "prevent_destroy" in storage and "prevent_destroy" in artifact


def test_gcp_target_registration_is_tenant_scoped_and_hides_internal_credentials(tmp_path):
    settings = settings_for(f"sqlite:///{tmp_path / 'gcp-provisioning.db'}")
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": "owner"} if org == "org-gcp" else None,
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_provisioning": True}},
        cipher=ArtifactCipher(settings),
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "gcp-unit-user"}
    with TestClient(app) as client:
        created = client.post(
            "/v1/organizations/org-gcp/provisioning/targets",
            headers={"Idempotency-Key": "gcp-target-0001"},
            json=gcp_target_payload(),
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["provider"] == "gcp"
        assert body["status"] == "pending_authorization"
        assert body["role_arn"] is None
        assert body["gcp_state_project_id"] == "customer-state-12345"
        assert body["gcp_service_account_email"].startswith("byoc-provisioner@")
        assert "credentials" not in json.dumps(body).lower()
        templates = client.get("/v1/templates").json()
        gcp_templates = {item["key"] for item in templates["items"] if item["provider"] == "gcp"}
        assert gcp_templates == {"secure_gcp_storage_bucket", "gcp_artifact_registry"}
        assert "gcp" in client.get("/health").json()["provider_scope"]


def test_gcp_target_registration_is_disabled_without_explicit_enablement(tmp_path):
    settings = replace(settings_for("sqlite://"), gcp_enabled=False)
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": "owner"},
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_provisioning": True}},
        cipher=ArtifactCipher(settings),
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "gcp-unit-user"}
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org-gcp/provisioning/targets",
            headers={"Idempotency-Key": "gcp-target-disabled-01"},
            json=gcp_target_payload(),
        )
        assert response.status_code == 503


def test_gcp_settings_reject_service_account_private_key(tmp_path):
    credentials = tmp_path / "credentials.json"
    credentials.write_text(json.dumps({"type": "service_account", "private_key": "must-never-be-used"}))
    settings = settings_for("sqlite://", str(credentials))
    with pytest.raises(RuntimeError, match="private-key JSON"):
        settings.validate("worker")


def test_gcp_workload_identity_rejects_missing_or_invalid_credential_configuration(tmp_path):
    settings = settings_for("sqlite://", str(tmp_path / "missing.json"))
    provider = GCPWorkloadIdentityProvider(settings)
    with pytest.raises(TerraformError) as missing:
        provider._source_credentials()
    assert missing.value.code == "GCP_CREDENTIALS_UNAVAILABLE"

    bad = tmp_path / "bad.json"
    bad.write_text("not-json")
    with pytest.raises(TerraformError) as invalid:
        GCPWorkloadIdentityProvider(replace(settings, gcp_credentials_file=str(bad)))._source_credentials()
    assert invalid.value.code == "GCP_CREDENTIALS_INVALID"


def test_gcp_terraform_backend_uses_gcs_locking_and_separate_state_impersonation(tmp_path):
    target = CloudTarget(
        id="ptgt_gcp_test", organization_id="org-gcp", name="GCP", provider="gcp",
        account_id="customer-gcp-12345", region="asia-south1", role_arn="", external_id_ciphertext="",
        state_bucket="customer-byoc-tfstate-12345", state_key_prefix="byoc/provisioning",
        gcp_service_account_email="byoc-provisioner@customer-gcp-12345.iam.gserviceaccount.com",
        gcp_state_project_id="customer-state-12345",
        gcp_state_service_account_email="byoc-tfstate@customer-state-12345.iam.gserviceaccount.com",
        idempotency_key="test", request_fingerprint="f" * 64, status="verified", config_revision=1,
        created_by_sub="tester", created_at=__import__("datetime").datetime.now(), updated_at=__import__("datetime").datetime.now(),
    )
    stack = ProvisioningStack(
        id="pstk_" + "a" * 32, organization_id="org-gcp", target_id=target.id, name="Test bucket",
        template_key="secure_gcp_storage_bucket", template_version="0.16.0", inputs_json={"bucket_name": "byoc-assets-12345"},
        state_key="byoc/provisioning/org-hash/pstk-test/default.tfstate", idempotency_key="stack-1",
        request_fingerprint="a" * 64, config_hash="b" * 64, status="draft", outputs_json={}, created_by_sub="tester",
        created_at=__import__("datetime").datetime.now(), updated_at=__import__("datetime").datetime.now(),
    )
    settings = settings_for("sqlite://", "/run/gcp/credentials.json")
    executor = TerraformExecutor(settings)
    credentials = GCPWorkloadCredentials(
        account_id=target.account_id, project_id=target.account_id,
        target_service_account_email=target.gcp_service_account_email,
        state_project_id=target.gcp_state_project_id,
        state_service_account_email=target.gcp_state_service_account_email,
        target_credentials=object(), state_credentials=object(),
    )
    workdir, env = executor._prepare_gcp(target, stack, credentials)
    try:
        backend = (workdir / "backend.hcl").read_text()
        assert 'bucket = "customer-byoc-tfstate-12345"' in backend
        assert 'impersonate_service_account = "byoc-tfstate@customer-state-12345.iam.gserviceaccount.com"' in backend
        assert 'prefix = "byoc/provisioning/org-hash/pstk-test"' in backend
        assert stack.state_key.endswith("/default.tfstate")
        assert env["GOOGLE_APPLICATION_CREDENTIALS"] == "/run/gcp/credentials.json"
        assert "credentials" not in env
    finally:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)


def test_multicloud_role_provider_rejects_gcp_when_disabled():
    settings = replace(settings_for("sqlite://"), gcp_enabled=False)
    provider = MultiCloudRoleProvider(settings, ArtifactCipher(settings))
    target = CloudTarget(
        id="ptgt_gcp_disabled", organization_id="org", name="GCP", provider="gcp",
        account_id="customer-gcp-12345", region="asia-south1", role_arn="", external_id_ciphertext="",
        state_bucket="customer-byoc-tfstate-12345", state_key_prefix="byoc",
        gcp_service_account_email="byoc-provisioner@customer-gcp-12345.iam.gserviceaccount.com",
        gcp_state_project_id="customer-state-12345",
        gcp_state_service_account_email="byoc-tfstate@customer-state-12345.iam.gserviceaccount.com",
        idempotency_key="test", request_fingerprint="f" * 64, status="verified", config_revision=1,
        created_by_sub="tester", created_at=__import__("datetime").datetime.now(), updated_at=__import__("datetime").datetime.now(),
    )
    with pytest.raises(TerraformError) as error:
        provider.assume(target)
    assert error.value.code == "GCP_PROVISIONING_DISABLED"


def test_gcp_state_bucket_project_must_match_registered_state_project():
    # Project number is the authoritative link between a project ID and a bucket owner.
    state_project = {"projectId": "customer-state-12345", "projectNumber": "123456789012", "state": "ACTIVE"}
    class Bucket:
        project_number = "123456789012"
    assert GCPWorkloadIdentityProvider._state_bucket_belongs_to_project(state_project, Bucket()) is True
    class WrongBucket:
        project_number = "999999999999"
    assert GCPWorkloadIdentityProvider._state_bucket_belongs_to_project(state_project, WrongBucket()) is False


def test_gcp_external_account_rejects_embedded_service_account_impersonation(tmp_path):
    credentials = tmp_path / "external-account.json"
    credentials.write_text(json.dumps({
        "type": "external_account",
        "audience": "//iam.googleapis.com/projects/123/locations/global/workloadIdentityPools/byoc/providers/aws",
        "subject_token_type": "urn:ietf:params:aws:token-type:aws4_request",
        "token_url": "https://sts.googleapis.com/v1/token",
        "service_account_impersonation_url": "https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/example:generateAccessToken",
    }))
    provider = GCPWorkloadIdentityProvider(settings_for("sqlite://", str(credentials)))
    with pytest.raises(TerraformError) as error:
        provider._source_credentials()
    assert error.value.code == "GCP_DOUBLE_IMPERSONATION_CONFIG"


def test_gcp_workload_credentials_close_target_state_and_source_objects():
    class Closeable:
        def __init__(self):
            self.closed = False
        def close(self):
            self.closed = True
    target = Closeable()
    state = Closeable()
    source = Closeable()
    creds = GCPWorkloadCredentials(
        account_id="customer-gcp-12345", project_id="customer-gcp-12345",
        target_service_account_email="byoc-provisioner@customer-gcp-12345.iam.gserviceaccount.com",
        state_project_id="customer-state-12345",
        state_service_account_email="byoc-tfstate@customer-state-12345.iam.gserviceaccount.com",
        target_credentials=target, state_credentials=state, source_credentials=source,
    )
    creds.close()
    assert target.closed and state.closed and source.closed
