from __future__ import annotations

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from io import BytesIO
import zipfile

from app.config import Settings
from app.crypto import ArtifactCipher
from app.executor import AssumedCredentials, AwsRoleProvider, TerraformError, TerraformExecutor, validate_template_inputs
from app.main import create_app
from app.worker import run_once
from platform_common.auth import get_current_user


class FakeRoleProvider:
    def assume(self, target):
        return AssumedCredentials("fake-access", "fake-secret", "fake-session", target.account_id)


class FakeTerraformExecutor:
    def __init__(self):
        self.applied = 0

    def plan(self, target, stack, credentials, timeout):
        return b"fake-saved-terraform-plan", {
            "resource_changes": [{"address": "aws_s3_bucket.main", "actions": ["create"]}],
            "create_count": 1, "no_op_count": 0, "blocked_addresses": [],
            "terraform_version": "1.10.5", "format_version": "1.2", "applyable": True,
        }

    def apply(self, target, stack, credentials, encrypted_plan, cipher, timeout, expected_sha256):
        import hashlib
        assert cipher.decrypt(encrypted_plan) == b"fake-saved-terraform-plan"
        assert hashlib.sha256(cipher.decrypt(encrypted_plan)).hexdigest() == expected_sha256
        self.applied += 1
        if stack.template_key == "private_s3_bucket":
            return {"verified": True, "outputs": {"bucket_name": stack.inputs_json["bucket_name"], "bucket_arn": "arn:aws:s3:::" + stack.inputs_json["bucket_name"]}}
        return {"verified": True, "outputs": {"repository_url": "123456789012.dkr.ecr.ap-south-1.amazonaws.com/" + stack.inputs_json["repository_name"], "repository_arn": "arn:aws:ecr:ap-south-1:123456789012:repository/" + stack.inputs_json["repository_name"]}}


def settings_for(db_url):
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
        terraform_work_root="/tmp/byoc-terraform-tests",
        worker_poll_seconds=1,
        worker_lease_seconds=1800,
        worker_timeout_seconds=120,
        plan_ttl_seconds=1800,
        max_attempts=2,
        finops_preflight_required=False,
        block_over_budget_changes=True,
    )


def client_for(tmp_path, role="owner", enabled=True, impact_checker=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{tmp_path / 'provisioning.db'}"
    settings = settings_for(db_url)
    cipher = ArtifactCipher(settings)
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": role} if org == "org-1" else None,
        entitlement_checker=lambda org: {"is_active": True, "features": {"infrastructure_provisioning": enabled, "github_integration": True}},
        cipher=cipher,
        finops_cost_checker=impact_checker or (lambda org, provider, account, region, currency, amount: {
            "status": "no_budget_configured", "budgets": [], "message": "Unit-test workspace has no configured FinOps budgets"
        }),
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "unit-user"}
    return TestClient(app), settings, cipher


def create_target(client):
    return client.post(
        "/v1/organizations/org-1/provisioning/targets",
        headers={"Idempotency-Key": "target-request-0001"},
        json={
            "name": "Sandbox AWS", "provider": "aws", "account_id": "123456789012",
            "region": "ap-south-1", "role_arn": "arn:aws:iam::123456789012:role/ByocProvisioning",
            "state_bucket": "customer-state-bucket-12345", "state_key_prefix": "byoc/state",
        },
    )


def test_supported_template_inputs_are_strict():
    assert validate_template_inputs("private_s3_bucket", {"bucket_name": "byoc-assets-12345"}) == {"bucket_name": "byoc-assets-12345"}
    assert validate_template_inputs("private_ecr_repository", {"repository_name": "byoc-api"}) == {"repository_name": "byoc-api"}
    try:
        validate_template_inputs("private_s3_bucket", {"bucket_name": "bad", "extra": "arbitrary"})
        assert False, "extra input should be rejected"
    except TerraformError as exc:
        assert exc.code == "INVALID_TEMPLATE_INPUT"
    try:
        validate_template_inputs("private_s3_bucket", {"bucket_name": "unscoped-bucket-123"})
        assert False, "bucket outside the policy prefix should be rejected"
    except TerraformError as exc:
        assert exc.code == "INVALID_TEMPLATE_INPUT"


def test_target_external_id_is_idempotent_but_not_in_target_listing(tmp_path):
    client, _settings, _cipher = client_for(tmp_path)
    with client:
        created = create_target(client)
        assert created.status_code == 201, created.text
        first = created.json()
        replay = create_target(client)
        assert replay.status_code == 201, replay.text
        assert replay.json()["id"] == first["id"]
        assert replay.json()["external_id"] == first["external_id"]
        listed = client.get("/v1/organizations/org-1/provisioning/targets")
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1
        assert "external_id" not in listed.json()["items"][0]


def test_target_role_account_must_match_and_entitlement_is_required(tmp_path):
    client, _settings, _cipher = client_for(tmp_path)
    with client:
        invalid = client.post(
            "/v1/organizations/org-1/provisioning/targets",
            headers={"Idempotency-Key": "target-request-0002"},
            json={
                "name": "Wrong account", "account_id": "123456789012", "region": "ap-south-1",
                "role_arn": "arn:aws:iam::999999999999:role/ByocProvisioning",
                "state_bucket": "customer-state-bucket-12345", "state_key_prefix": "byoc/state",
            },
        )
        assert invalid.status_code == 422
    client, _settings, _cipher = client_for(tmp_path / "noentitlement", enabled=False)
    with client:
        response = create_target(client)
        assert response.status_code == 403


def test_full_target_plan_owner_approval_and_apply_flow(tmp_path):
    client, settings, cipher = client_for(tmp_path)
    executor = FakeTerraformExecutor()
    with client:
        target_response = create_target(client)
        assert target_response.status_code == 201, target_response.text
        target = target_response.json()
        verify_path = f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify"
        verify = client.post(verify_path, headers={"Idempotency-Key": "verify-target-0001"}, json={})
        assert verify.status_code == 202, verify.text
        verify_replay = client.post(verify_path, headers={"Idempotency-Key": "verify-target-0001"}, json={})
        assert verify_replay.status_code == 202, verify_replay.text
        assert verify_replay.json()["job"]["reused"] is True
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        targets = client.get("/v1/organizations/org-1/provisioning/targets").json()["items"]
        assert targets[0]["status"] == "verified"

        stack_response = client.post(
            "/v1/organizations/org-1/provisioning/stacks",
            headers={"Idempotency-Key": "create-stack-0001"},
            json={"target_id": target["id"], "name": "Assets bucket", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-assets-12345"}},
        )
        assert stack_response.status_code == 201, stack_response.text
        stack = stack_response.json()
        plan_path = f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/plan"
        plan_response = client.post(plan_path, headers={"Idempotency-Key": "create-plan-0001"}, json={})
        assert plan_response.status_code == 202, plan_response.text
        plan_replay = client.post(plan_path, headers={"Idempotency-Key": "create-plan-0001"}, json={})
        assert plan_replay.status_code == 202, plan_replay.text
        assert plan_replay.json()["job"]["reused"] is True
        blocked_duplicate = client.post(plan_path, headers={"Idempotency-Key": "create-plan-0002"}, json={})
        assert blocked_duplicate.status_code == 409
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        stack_detail = client.get(f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}").json()
        plan = stack_detail["plans"][0]
        assert plan["status"] == "planned"
        assert plan["summary"]["create_count"] == 1
        approve_path = f"/v1/organizations/org-1/provisioning/plans/{plan['id']}/approve"
        approve_payload = {"plan_sha256": plan["plan_sha256"], "confirm_resource_actions": True}
        missing_review = client.post(approve_path, json=approve_payload)
        assert missing_review.status_code == 409
        review_path = f"/v1/organizations/org-1/provisioning/plans/{plan['id']}/cost-review"
        review_payload = {
            "plan_sha256": plan["plan_sha256"], "monthly_cost_delta": "25.00",
            "currency": "INR", "rationale": "Customer estimate for initial cloud storage infrastructure",
            "confirm_customer_estimate": True,
        }
        reviewed = client.post(review_path, json=review_payload)
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["review"]["impact_status"] == "no_budget_configured"
        assert reviewed.json()["can_approve"] is True
        review_replay = client.post(review_path, json=review_payload)
        assert review_replay.status_code == 200 and review_replay.json()["reused"] is True
        conflicting_review = client.post(review_path, json={**review_payload, "monthly_cost_delta": "35.00"})
        assert conflicting_review.status_code == 409
        approved = client.post(approve_path, json=approve_payload)
        assert approved.status_code == 200, approved.text
        apply_path = f"/v1/organizations/org-1/provisioning/plans/{plan['id']}/apply"
        apply = client.post(apply_path, headers={"Idempotency-Key": "apply-plan-0001"}, json={})
        assert apply.status_code == 202, apply.text
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        apply_replay = client.post(apply_path, headers={"Idempotency-Key": "apply-plan-0001"}, json={})
        assert apply_replay.status_code == 202, apply_replay.text
        assert apply_replay.json()["job"]["reused"] is True
        assert apply_replay.json()["job"]["status"] == "succeeded"
        final_stack = client.get(f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}").json()
        assert final_stack["stack"]["status"] == "deployed"
        assert final_stack["stack"]["outputs"]["bucket_name"] == "byoc-assets-12345"
        assert final_stack["stack"]["verified_at"] is not None
        assert final_stack["plans"][0]["status"] == "applied"
        assert executor.applied == 1


def test_only_owner_or_admin_can_approve(tmp_path):
    client, _settings, _cipher = client_for(tmp_path, role="developer")
    with client:
        response = client.post(
            "/v1/organizations/org-1/provisioning/plans/fake-plan/approve",
            json={"plan_sha256": "a" * 64, "confirm_resource_actions": True},
        )
        assert response.status_code == 403
        review = client.post(
            "/v1/organizations/org-1/provisioning/plans/fake-plan/cost-review",
            json={"plan_sha256": "a" * 64, "monthly_cost_delta": "20.00", "currency": "INR",
                  "rationale": "Customer estimate for planned cloud infrastructure", "confirm_customer_estimate": True},
        )
        assert review.status_code == 403


def test_health_and_provider_scope_are_explicit(tmp_path):
    client, _settings, _cipher = client_for(tmp_path)
    with client:
        assert client.get("/health").json()["version"] == "0.19.0"
        assert client.get("/ready").status_code == 200
        payload = client.get("/v1/templates").json()
        assert {item["key"] for item in payload["items"]} == {"private_s3_bucket", "private_ecr_repository"}
        assert payload["unsupported_providers"] == ["azure", "gcp"]


def test_terraform_environment_does_not_inherit_platform_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "must-not-leak")
    monkeypatch.setenv("DATABASE_URL", "postgresql://must-not-leak")
    monkeypatch.setenv("PROVISIONING_PLAN_ENCRYPTION_KEY", "must-not-leak")
    target = type("Target", (), {"region": "ap-south-1"})()
    credentials = AssumedCredentials("customer-access", "customer-secret", "customer-session", "123456789012")
    workdir = tmp_path / "isolated"
    workdir.mkdir()
    env = TerraformExecutor(settings_for("sqlite://"))._environment(target, credentials, workdir)
    assert env["AWS_ACCESS_KEY_ID"] == "customer-access"
    assert env["AWS_SECRET_ACCESS_KEY"] == "customer-secret"
    assert env["AWS_SESSION_TOKEN"] == "customer-session"
    assert "INTERNAL_SERVICE_KEY" not in env
    assert "DATABASE_URL" not in env
    assert "PROVISIONING_PLAN_ENCRYPTION_KEY" not in env
    assert "AWS_PROFILE" not in env
    assert env["PATH"] == "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    assert (tmp_path / "isolated" / ".home").is_dir()
    assert (tmp_path / "isolated" / ".tmp").is_dir()


class FakeStateBucketClient:
    def __init__(
        self, *, versioning="Enabled", public_access=None, region="ap-south-1",
        encrypted=True, ownership="BucketOwnerEnforced", public_policy=False,
        tls_policy=True,
    ):
        self.versioning = versioning
        self.public_access = public_access or {
            "BlockPublicAcls": True, "IgnorePublicAcls": True,
            "BlockPublicPolicy": True, "RestrictPublicBuckets": True,
        }
        self.region = region
        self.encrypted = encrypted
        self.ownership = ownership
        self.public_policy = public_policy
        self.tls_policy = tls_policy
        self.expected_owner = "123456789012"
        self.calls = []

    def _record(self, operation, kwargs):
        self.calls.append((operation, kwargs))
        assert kwargs.get("ExpectedBucketOwner") == self.expected_owner

    def head_bucket(self, **kwargs):
        self._record("head_bucket", kwargs)
        return {}

    def get_bucket_location(self, **kwargs):
        self._record("get_bucket_location", kwargs)
        return {"LocationConstraint": self.region}

    def get_bucket_versioning(self, **kwargs):
        self._record("get_bucket_versioning", kwargs)
        return {"Status": self.versioning}

    def get_public_access_block(self, **kwargs):
        self._record("get_public_access_block", kwargs)
        return {"PublicAccessBlockConfiguration": self.public_access}

    def get_bucket_ownership_controls(self, **kwargs):
        self._record("get_bucket_ownership_controls", kwargs)
        return {"OwnershipControls": {"Rules": [{"ObjectOwnership": self.ownership}]}}

    def get_bucket_encryption(self, **kwargs):
        self._record("get_bucket_encryption", kwargs)
        if not self.encrypted:
            return {"ServerSideEncryptionConfiguration": {"Rules": []}}
        return {"ServerSideEncryptionConfiguration": {"Rules": [
            {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
        ]}}

    def get_bucket_policy_status(self, **kwargs):
        self._record("get_bucket_policy_status", kwargs)
        return {"PolicyStatus": {"IsPublic": self.public_policy}}

    def get_bucket_policy(self, **kwargs):
        self._record("get_bucket_policy", kwargs)
        import json
        resources = [
            "arn:aws:s3:::customer-state-bucket",
            "arn:aws:s3:::customer-state-bucket/*",
        ]
        statement = {
            "Effect": "Deny", "Principal": "*", "Action": "s3:*",
            "Resource": resources,
            "Condition": {"Bool": {"aws:SecureTransport": "false"}},
        }
        if not self.tls_policy:
            statement["Condition"] = {"Bool": {"aws:SecureTransport": "true"}}
        return {"Policy": json.dumps({"Version": "2012-10-17", "Statement": [statement]})}


class FakeAwsSession:
    def __init__(self, client):
        self.s3 = client

    def client(self, service, **kwargs):
        assert service == "s3"
        return self.s3


def test_state_backend_preflight_requires_private_versioned_encrypted_bucket():
    target = type("Target", (), {
        "state_bucket": "customer-state-bucket", "region": "ap-south-1",
        "account_id": "123456789012",
        "role_arn": "arn:aws:iam::123456789012:role/ByocProvisioning",
    })()
    client = FakeStateBucketClient()
    checks = AwsRoleProvider._verify_state_backend(FakeAwsSession(client), target)
    assert checks == [
        "bucket_owner", "bucket_region", "versioning", "block_public_access",
        "bucket_owner_enforced", "default_encryption", "non_public_bucket_policy",
        "deny_insecure_transport",
    ]
    assert len(client.calls) == 8

    try:
        AwsRoleProvider._verify_state_backend(FakeAwsSession(FakeStateBucketClient(versioning="Suspended")), target)
        assert False, "disabled state bucket versioning must be rejected"
    except TerraformError as exc:
        assert exc.code == "STATE_BUCKET_VERSIONING_REQUIRED"

    try:
        AwsRoleProvider._verify_state_backend(FakeAwsSession(FakeStateBucketClient(encrypted=False)), target)
        assert False, "unencrypted state bucket must be rejected"
    except TerraformError as exc:
        assert exc.code == "STATE_BUCKET_ENCRYPTION_REQUIRED"


    failing_cases = [
        (FakeStateBucketClient(ownership="BucketOwnerPreferred"), "STATE_BUCKET_OWNERSHIP_REQUIRED"),
        (FakeStateBucketClient(public_policy=True), "STATE_BUCKET_PUBLIC_POLICY"),
        (FakeStateBucketClient(tls_policy=False), "STATE_BUCKET_TLS_REQUIRED"),
        (FakeStateBucketClient(region="us-west-2"), "STATE_BUCKET_REGION_MISMATCH"),
    ]
    for fake_client, expected_code in failing_cases:
        try:
            AwsRoleProvider._verify_state_backend(FakeAwsSession(fake_client), target)
            assert False, f"unsafe state backend must be rejected: {expected_code}"
        except TerraformError as exc:
            assert exc.code == expected_code



def create_verified_stack(client):
    target_response = create_target(client)
    assert target_response.status_code == 201, target_response.text
    target = target_response.json()
    verify = client.post(
        f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify",
        headers={"Idempotency-Key": "delivery-verify-0001"}, json={},
    )
    assert verify.status_code == 202, verify.text
    # Use the same worker function as service component tests to mark the target verified.
    # The helper settings/cipher are attached by the caller and passed explicitly in its test.
    return target


def test_source_export_contains_customer_source_only_and_callback_updates_delivery(tmp_path):
    client, settings, cipher = client_for(tmp_path)
    executor = FakeTerraformExecutor()
    with client:
        target = create_target(client).json()
        verify = client.post(
            f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify",
            headers={"Idempotency-Key": "export-verify-0001"}, json={},
        )
        assert verify.status_code == 202
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        stack_response = client.post(
            "/v1/organizations/org-1/provisioning/stacks",
            headers={"Idempotency-Key": "export-stack-0001"},
            json={"target_id": target["id"], "name": "Exported assets", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-assets-12345"}},
        )
        assert stack_response.status_code == 201, stack_response.text
        stack = stack_response.json()
        export = client.post(
            f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/exports",
            headers={"Idempotency-Key": "export-package-0001"}, json={},
        )
        assert export.status_code == 201, export.text
        result = export.json()
        assert result["delivery"]["mode"] == "source_export"
        assert result["delivery"]["status"] == "source_exported"
        assert result["delivery"]["package_sha256"]
        assert result["callback_token"]
        download = client.get(result["download_url"])
        assert download.status_code == 200
        assert download.headers["x-byoc-package-sha256"] == result["delivery"]["package_sha256"]
        with zipfile.ZipFile(BytesIO(download.content)) as archive:
            names = set(archive.namelist())
            assert any(name.endswith("/main.tf") for name in names)
            assert any(name.endswith("/CUSTOMER-OIDC.md") for name in names)
            assert any("byoc-plan-" in name for name in names)
            assert not any("tfplan" in name or "terraform.tfstate" in name or name.endswith(".tfstate") for name in names)
            all_text = b"\n".join(archive.read(name) for name in names)
            apply_workflows = [name for name in names if name.endswith(".yml") and "byoc-apply-" in name]
            plan_workflows = [name for name in names if name.endswith(".yml") and "byoc-plan-" in name]
            assert len(apply_workflows) == len(plan_workflows) == 1
            apply_text = archive.read(apply_workflows[0]).decode("utf-8")
            plan_text = archive.read(plan_workflows[0]).decode("utf-8")
            assert "pull-requests: read" in apply_text
            assert "environment: production" in apply_text
            assert "gh run download" in apply_text
            assert "sha256sum -c tfplan.sha256" in apply_text
            assert "github.event.pull_request.head.sha" in plan_text
            assert b"AWS_ACCESS_KEY_ID" not in all_text
            assert b"PROVISIONING_EXTERNAL_ID_SECRET" not in all_text
        bad_callback = client.post(
            f"/v1/customer-deliveries/{result['delivery']['id']}/status",
            headers={"Authorization": "Bearer not-the-token"},
            json={"status": "succeeded", "run_id": "123456", "run_attempt": 1},
        )
        assert bad_callback.status_code == 401
        callback = client.post(
            f"/v1/customer-deliveries/{result['delivery']['id']}/status",
            headers={"Authorization": f"Bearer {result['callback_token']}"},
            json={"status": "succeeded", "run_id": "123456", "run_attempt": 1,
                  "run_url": "https://github.com/acme/demo/actions/runs/123456", "commit_sha": "a" * 40,
                  "summary": "Terraform apply completed"},
        )
        assert callback.status_code == 200, callback.text
        assert callback.json()["delivery"]["status"] == "ci_succeeded"
        listed = client.get("/v1/organizations/org-1/provisioning/deliveries")
        assert listed.status_code == 200
        assert listed.json()["items"][0]["id"] == result["delivery"]["id"]


def test_source_export_idempotency_and_tenant_boundary(tmp_path):
    client, settings, cipher = client_for(tmp_path)
    executor = FakeTerraformExecutor()
    with client:
        target = create_target(client).json()
        client.post(
            f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify",
            headers={"Idempotency-Key": "export-verify-0002"}, json={},
        )
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        stack = client.post(
            "/v1/organizations/org-1/provisioning/stacks",
            headers={"Idempotency-Key": "export-stack-0002"},
            json={"target_id": target["id"], "name": "Export second", "template_key": "private_ecr_repository", "inputs": {"repository_name": "byoc-api"}},
        ).json()
        path = f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/exports"
        first = client.post(path, headers={"Idempotency-Key": "export-package-0002"}, json={})
        replay = client.post(path, headers={"Idempotency-Key": "export-package-0002"}, json={})
        assert first.status_code == replay.status_code == 201
        assert first.json()["delivery"]["id"] == replay.json()["delivery"]["id"]
        assert first.json()["delivery"]["package_sha256"] == replay.json()["delivery"]["package_sha256"]
        cross_tenant = client.get(f"/v1/organizations/org-other/provisioning/deliveries/{first.json()['delivery']['id']}/download")
        assert cross_tenant.status_code == 404


def test_github_pr_delivery_calls_only_selected_repository_internal_contract(tmp_path, monkeypatch):
    client, settings, cipher = client_for(tmp_path)
    executor = FakeTerraformExecutor()
    with client:
        target = create_target(client).json()
        client.post(
            f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify",
            headers={"Idempotency-Key": "github-verify-0001"}, json={},
        )
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        stack = client.post(
            "/v1/organizations/org-1/provisioning/stacks",
            headers={"Idempotency-Key": "github-stack-0001"},
            json={"target_id": target["id"], "name": "GitHub PR stack", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-assets-12345"}},
        ).json()

        class FakeResponse:
            def __init__(self, status_code, payload):
                self.status_code, self._payload = status_code, payload
            def json(self):
                return self._payload

        calls = []
        def fake_get(url, **kwargs):
            calls.append(("GET", url, kwargs))
            return FakeResponse(200, {"selected": True, "available": True, "installation_status": "connected", "default_branch": "main", "full_name": "acme/demo"})
        def fake_post(url, **kwargs):
            calls.append(("POST", url, kwargs))
            return FakeResponse(200, {"repository_full_name": "acme/demo", "branch_name": "byoc/provisioning/demo", "commit_sha": "b" * 40, "pull_request_url": "https://github.com/acme/demo/pull/9"})
        from importlib import import_module
        provisioning_main = import_module("app.main")
        monkeypatch.setattr(provisioning_main.httpx, "get", fake_get)
        monkeypatch.setattr(provisioning_main.httpx, "post", fake_post)
        response = client.post(
            f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/github-pull-request",
            headers={"Idempotency-Key": "github-delivery-0001"}, json={"repository_id": "12345"},
        )
        assert response.status_code == 201, response.text
        result = response.json()
        assert result["delivery"]["status"] == "github_pr_opened"
        assert result["delivery"]["pull_request_url"].endswith("/pull/9")
        assert result["callback_token"]
        sent_files = calls[-1][2]["json"]["files"]
        assert any(item["path"].endswith("main.tf") for item in sent_files)
        assert not any("tfplan" in item["path"] for item in sent_files)
        call_count = len(calls)
        replay = client.post(
            f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/github-pull-request",
            headers={"Idempotency-Key": "github-delivery-0001"}, json={"repository_id": "12345"},
        )
        assert replay.status_code == 201 and replay.json()["reused"] is True
        assert len(calls) == call_count


def test_free_workspace_cannot_read_provisioning_targets(tmp_path):
    client, _settings, _cipher = client_for(tmp_path / "free_read", enabled=False)
    with client:
        response = client.get("/v1/organizations/org-1/provisioning/targets")
        assert response.status_code == 403, response.text


def test_over_budget_cost_review_blocks_approval(tmp_path):
    client, settings, cipher = client_for(
        tmp_path, impact_checker=lambda *args: {"status": "over_budget", "budgets": [{"budget_id": "budget-1"}], "message": "Budget exceeded"},
    )
    executor = FakeTerraformExecutor()
    with client:
        target = create_target(client).json()
        path = f"/v1/organizations/org-1/provisioning/targets/{target['id']}/verify"
        assert client.post(path, headers={"Idempotency-Key": "v044-verify"}, json={}).status_code == 202
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        stack = client.post("/v1/organizations/org-1/provisioning/stacks", headers={"Idempotency-Key": "v044-stack"},
                            json={"target_id": target["id"], "name": "Over budget stack", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-overbudget-123"}}).json()
        plan_job = client.post(f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}/plan",
                               headers={"Idempotency-Key": "v044-plan"}, json={})
        assert plan_job.status_code == 202
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher)
        plan = client.get(f"/v1/organizations/org-1/provisioning/stacks/{stack['id']}").json()["plans"][0]
        review = client.post(f"/v1/organizations/org-1/provisioning/plans/{plan['id']}/cost-review", json={
            "plan_sha256": plan["plan_sha256"], "monthly_cost_delta": "250.00", "currency": "INR",
            "rationale": "Expected cost for production storage and application resources", "confirm_customer_estimate": True,
        })
        assert review.status_code == 200
        assert review.json()["can_approve"] is False
        approval = client.post(f"/v1/organizations/org-1/provisioning/plans/{plan['id']}/approve", json={
            "plan_sha256": plan["plan_sha256"], "confirm_resource_actions": True,
        })
        assert approval.status_code == 409
