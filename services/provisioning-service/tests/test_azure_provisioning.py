from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import re
import uuid

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import Settings
from app.crypto import ArtifactCipher
from app.executor import (
    AzureWorkloadIdentityProvider,
    TerraformError,
    TEMPLATES,
    validate_template_inputs,
)
from app.main import create_app
from app.schemas import TargetCreate
from platform_common.auth import get_current_user


def _uuid() -> str:
    return str(uuid.uuid4())


def azure_target_payload(**overrides):
    payload = {
        "name": "Azure sandbox",
        "provider": "azure",
        "account_id": _uuid(),
        "region": "eastus",
        "tenant_id": _uuid(),
        "resource_group_name": "byoc-managed-rg",
        "state_bucket": "byocstate123456",
        "state_key_prefix": "byoc/provisioning",
        "state_resource_group": "byoc-state-rg",
        "state_container": "byoc-tfstate",
        "state_tenant_id": _uuid(),
        "state_subscription_id": _uuid(),
        "state_client_id": _uuid(),
    }
    payload.update(overrides)
    return payload


def settings_for(db_url: str) -> Settings:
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
        terraform_work_root="/tmp/byoc-terraform-azure-tests",
        worker_poll_seconds=1,
        worker_lease_seconds=1800,
        worker_timeout_seconds=120,
        plan_ttl_seconds=1800,
        max_attempts=2,
        azure_client_id=_uuid(),
        azure_managing_tenant_id=_uuid(),
        azure_federated_token_file="/not-mounted-in-api-container",
        azure_state_federated_token_file="/not-mounted-in-api-container",
        azure_enabled=True,
    )


def test_azure_target_schema_accepts_separate_managed_and_state_subscriptions():
    payload = TargetCreate.model_validate(azure_target_payload())
    assert payload.provider == "azure"
    assert payload.account_id != payload.state_subscription_id
    assert payload.role_arn is None


def test_azure_target_schema_defaults_state_subscription_to_managed_subscription():
    body = azure_target_payload()
    body.pop("state_subscription_id")
    payload = TargetCreate.model_validate(body)
    assert payload.state_subscription_id is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"account_id": "not-a-guid"},
        {"tenant_id": "not-a-guid"},
        {"state_client_id": "not-a-guid"},
        {"state_subscription_id": "not-a-guid"},
        {"resource_group_name": "bad/name"},
        {"state_container": "UPPERCASE"},
        {"role_arn": "arn:aws:iam::123456789012:role/should-not-be-here"},
    ],
)
def test_azure_target_schema_rejects_invalid_or_cross_provider_fields(overrides):
    with pytest.raises(Exception):
        TargetCreate.model_validate(azure_target_payload(**overrides))


def test_azure_template_inputs_are_strict_and_sandbox_prefixed():
    assert validate_template_inputs("secure_azure_storage_account", {"storage_account_name": "byocassets1234"}) == {
        "storage_account_name": "byocassets1234"
    }
    assert validate_template_inputs("azure_container_registry", {"registry_name": "byocregistry1234"}) == {
        "registry_name": "byocregistry1234"
    }
    with pytest.raises(TerraformError):
        validate_template_inputs("secure_azure_storage_account", {"storage_account_name": "customerdata123"})
    with pytest.raises(TerraformError):
        validate_template_inputs("azure_container_registry", {"registry_name": "byocregistry1234", "admin_enabled": True})


def test_azure_templates_are_version_pinned_and_have_secure_network_defaults():
    root = Path(__file__).parents[1] / "app" / "templates"
    storage = (root / "secure_azure_storage_account.tf").read_text()
    acr = (root / "azure_container_registry.tf").read_text()
    assert TEMPLATES["secure_azure_storage_account"]["version"] == "0.15.0"
    assert TEMPLATES["azure_container_registry"]["version"] == "0.15.0"
    assert 'version = "= 5.16.0"' in storage
    # Assert the security settings independent of Terraform's canonical spacing.
    assert re.search(r"^\s*shared_access_key_enabled\s*=\s*false\s*$", storage, re.MULTILINE)
    assert re.search(r"^\s*public_network_access_enabled\s*=\s*false\s*$", storage, re.MULTILINE)
    assert re.search(r'^\s*sku\s*=\s*"Premium"\s*$', acr, re.MULTILINE)
    assert re.search(r"^\s*admin_enabled\s*=\s*false\s*$", acr, re.MULTILINE)
    assert re.search(r"^\s*public_network_access_enabled\s*=\s*false\s*$", acr, re.MULTILINE)


def test_azure_target_registration_is_tenant_scoped_and_never_returns_external_id(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'azure-provisioning.db'}"
    settings = settings_for(db_url)
    cipher = ArtifactCipher(settings)
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": "owner"} if org == "org-azure" else None,
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_provisioning": True, "github_integration": True}},
        cipher=cipher,
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "azure-unit-user"}
    with TestClient(app) as client:
        created = client.post(
            "/v1/organizations/org-azure/provisioning/targets",
            headers={"Idempotency-Key": "azure-target-0001"},
            json=azure_target_payload(),
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["provider"] == "azure"
        assert body["status"] == "pending_authorization"
        assert body["role_arn"] is None
        assert "external_id" not in body
        assert body["state_subscription_id"]
        assert body["state_resource_group"] == "byoc-state-rg"
        listed = client.get("/v1/organizations/org-azure/provisioning/targets")
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1
        templates = client.get("/v1/templates").json()
        # The catalogue endpoint intentionally hides providers that are disabled
        # in this service configuration; compare against the enabled provider set.
        enabled_providers = {"aws"} | ({"azure"} if settings.azure_enabled else set()) | ({"gcp"} if settings.gcp_enabled else set())
        expected_templates = {key for key, spec in TEMPLATES.items() if spec["provider"] in enabled_providers}
        assert {x["key"] for x in templates["items"]} == expected_templates
        assert "azure" in client.get("/health").json()["provider_scope"]


def test_azure_target_registration_is_disabled_without_explicit_enablement(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'azure-disabled.db'}"
    settings = replace(settings_for(db_url), azure_enabled=False)
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": "owner"},
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_provisioning": True}},
        cipher=ArtifactCipher(settings),
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "azure-unit-user"}
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org-azure/provisioning/targets",
            headers={"Idempotency-Key": "azure-target-disabled-01"},
            json=azure_target_payload(),
        )
        assert response.status_code == 503


def test_azure_workload_identity_fails_closed_when_token_file_is_missing(tmp_path):
    settings = settings_for("sqlite://")
    provider = AzureWorkloadIdentityProvider(settings)
    with pytest.raises(TerraformError) as error:
        provider._credential(tenant_id=_uuid(), client_id=_uuid(), token_file=str(tmp_path / "missing-token"))
    assert error.value.code == "AZURE_FEDERATED_TOKEN_UNAVAILABLE"


def test_azure_cli_mode_is_development_only_and_does_not_require_federated_files():
    settings = replace(
        settings_for("sqlite://"),
        azure_enabled=True,
        azure_auth_mode="azure_cli",
        azure_client_id="",
        azure_federated_token_file="",
        azure_state_federated_token_file="",
    )
    settings.validate("worker")
    production = replace(
        settings,
        app_env="production",
        database_url="postgresql+psycopg://user:pass@db.example.invalid/provisioning",
        internal_service_key="p" * 48,
        external_id_secret="e" * 48,
        plan_encryption_key="",
        kms_key_id="arn:aws:kms:ap-south-1:111122223333:key/00000000-0000-0000-0000-000000000000",
        platform_principal_arn="arn:aws:iam::111122223333:role/ByocProvisioning",
        azure_auth_mode="azure_cli",
    )
    with pytest.raises(RuntimeError, match="workload identity"):
        production.validate("worker")


def test_azure_workload_identity_environment_propagates_oidc_token_file(tmp_path):
    from app.db import CloudTarget, ProvisioningStack
    from app.executor import AzureWorkloadCredentials, TerraformExecutor

    token = tmp_path / "worker-token"
    token.write_text("test-oidc-assertion")
    target = CloudTarget(
        id="ptgt_test", organization_id="org-test", account_id=_uuid(), region="eastus",
        provider="azure", state_resource_group="byoc-state-rg", state_bucket="byocstate123456",
        state_container="byoc-tfstate", state_tenant_id=_uuid(), state_subscription_id=_uuid(),
    )
    stack = ProvisioningStack(
        id="pstk_" + "a" * 32, template_key="azure_container_registry", state_key="stacks/test.tfstate",
        inputs_json={"registry_name": "byocregistry1234"},
    )
    credentials = AzureWorkloadCredentials(
        account_id=target.account_id, tenant_id=_uuid(), client_id=_uuid(), token_file_path=str(token),
        state_tenant_id=target.state_tenant_id, state_client_id=_uuid(), state_token_file_path=str(token),
    )
    settings = replace(settings_for("sqlite://"), terraform_work_root=str(tmp_path / "work"))
    executor = TerraformExecutor(settings)
    workdir, env = executor._prepare_azure(target, stack, credentials)
    try:
        assert env["ARM_OIDC_TOKEN_FILE_PATH"] == str(token)
        assert env["ARM_CLIENT_ID"] == credentials.client_id
        backend = (workdir / "backend.hcl").read_text()
        assert f'subscription_id = "{target.state_subscription_id}"' in backend
        assert 'use_oidc = true' in backend
    finally:
        import shutil
        shutil.rmtree(workdir, ignore_errors=True)


def test_azure_cli_template_conversion_handles_whitespace_variants(tmp_path):
    from app.db import CloudTarget, ProvisioningStack
    from app.executor import AzureWorkloadCredentials, TerraformExecutor

    target = CloudTarget(
        id="ptgt_cli", organization_id="org-test", account_id=_uuid(), region="eastus",
        provider="azure", state_resource_group="byoc-state-rg", state_bucket="byocstate123456",
        state_container="byoc-tfstate", state_tenant_id=_uuid(), state_subscription_id=_uuid(),
    )
    settings = replace(settings_for("sqlite://"), azure_auth_mode="azure_cli", terraform_work_root=str(tmp_path / "work"))
    credentials = AzureWorkloadCredentials(
        account_id=target.account_id, tenant_id=_uuid(), client_id="", token_file_path="",
        state_tenant_id=target.state_tenant_id, state_client_id="", state_token_file_path="",
    )
    for template_key, inputs in (
        ("secure_azure_storage_account", {"storage_account_name": "byocassets1234"}),
        ("azure_container_registry", {"registry_name": "byocregistry1234"}),
    ):
        stack = ProvisioningStack(
            id="pstk_" + "b" * 32, template_key=template_key, state_key=f"stacks/{template_key}.tfstate",
            inputs_json=inputs,
        )
        workdir, env = TerraformExecutor(settings)._prepare_azure(target, stack, credentials)
        try:
            template = (workdir / "main.tf").read_text()
            assert "use_cli = true" in template
            assert "use_oidc" not in template
            assert env["ARM_USE_CLI"] == "true"
            assert env["HOME"] == str(Path.home())
        finally:
            import shutil
            shutil.rmtree(workdir, ignore_errors=True)
