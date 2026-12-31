from __future__ import annotations

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import Settings
from app.crypto import ArtifactCipher
from app.db import ProvisioningStack, build_engine
from app.governance import DEFAULT_POLICY, evaluate_drift, normalize_policy, safe_drift_items
from app.main import create_app
from app.worker import run_once
from platform_common.auth import get_current_user


class FakeRoleProvider:
    def assume(self, target):
        return type("Credentials", (), {"account_id": target.account_id, "close": lambda self: None})()


class FakeDriftExecutor:
    def __init__(self, records=None):
        self.records = records or []
        self.called = 0

    def drift_scan(self, target, stack, credentials, timeout):
        self.called += 1
        return {
            "status": "drift_detected" if self.records else "no_drift",
            "drift_count": len(self.records), "resource_drift": self.records,
            "terraform_version": "1.10.5", "format_version": "1.2",
            "refresh_only": True, "read_only": True,
        }


def settings_for(db_url):
    return Settings(
        database_url=db_url, internal_service_key="unit-test-internal-key-not-real",
        organization_service_url="http://organizations.test", entitlements_url="http://entitlements.test",
        github_integration_url="http://github.test", app_env="test",
        external_id_secret="unit-test-external-id-pepper-not-real",
        plan_encryption_key=Fernet.generate_key().decode(), kms_key_id="",
        platform_principal_arn="arn:aws:iam::111122223333:role/ByocProvisioning",
        terraform_bin="terraform", terraform_work_root="/tmp/byoc-governance-tests",
        worker_poll_seconds=1, worker_lease_seconds=1800, worker_timeout_seconds=120,
        plan_ttl_seconds=1800, max_attempts=2,
    )


def test_policy_defaults_and_rejects_unknown_or_non_boolean_values():
    assert normalize_policy(None) == DEFAULT_POLICY
    assert normalize_policy({"critical_on_destroy_drift": False})["critical_on_destroy_drift"] is False
    try:
        normalize_policy({"allow_arbitrary_hcl": True})
        assert False, "unknown setting should be rejected"
    except ValueError:
        pass
    try:
        normalize_policy({"critical_on_destroy_drift": "yes"})
        assert False, "non-boolean setting should be rejected"
    except ValueError:
        pass


def test_drift_metadata_does_not_persist_sensitive_before_after_values():
    raw = {"resource_drift": [{
        "address": "aws_s3_bucket.assets", "type": "aws_s3_bucket",
        "change": {"actions": ["update"], "before": {"secret": "before-secret"}, "after": {"secret": "after-secret"}},
    }]}
    safe = safe_drift_items(raw)
    assert safe == [{"address": "aws_s3_bucket.assets", "type": "aws_s3_bucket", "actions": ["update"]}]
    assert "before-secret" not in str(safe)
    assert "after-secret" not in str(safe)


def test_policy_classifies_destroy_replace_sensitive_and_ordinary_drift():
    records = [
        {"address": "aws_s3_bucket.data", "type": "aws_s3_bucket", "actions": ["delete"]},
        {"address": "google_project_iam_member.admin", "type": "google_project_iam_member", "actions": ["update"]},
        {"address": "azurerm_storage_account.assets", "type": "azurerm_storage_account", "actions": ["update"]},
        {"address": "google_storage_bucket.logs", "type": "google_storage_bucket", "actions": ["delete", "create"]},
        {"address": "google_compute_instance.worker", "type": "google_compute_instance", "actions": ["update"]},
    ]
    findings, risk = evaluate_drift(records)
    assert risk == "critical"
    assert findings[0]["policy_key"] == "destroy_drift"
    assert findings[1]["severity"] == "high"
    assert findings[2]["severity"] == "high"
    assert findings[3]["policy_key"] == "replacement_drift"
    assert findings[3]["severity"] == "critical"
    assert findings[4]["policy_key"] == "configuration_drift"
    assert findings[4]["severity"] == "medium"


def _client(tmp_path, role="owner"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite:///{tmp_path / 'governance.db'}"
    settings = settings_for(db_url)
    cipher = ArtifactCipher(settings)
    app = create_app(
        settings=settings,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": role} if org == "org-governance" else None,
        entitlement_checker=lambda org: {"is_active": True, "features": {
            "infrastructure_provisioning": True, "github_integration": True,
            "governance": True, "compliance_monitoring": True, "audit_logs": True, "audit_export": True,
        }},
        cipher=cipher,
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "governance-user"}
    return TestClient(app), settings, cipher, db_url


def test_drift_scan_and_manual_remediation_proposal_full_cycle_is_tenant_scoped(tmp_path):
    client, settings, cipher, db_url = _client(tmp_path)
    executor = FakeDriftExecutor([
        {"address": "aws_iam_role.admin", "type": "aws_iam_role", "actions": ["update"]},
        {"address": "aws_s3_bucket.assets", "type": "aws_s3_bucket", "actions": ["delete"]},
    ])
    with client:
        target_response = client.post(
            "/v1/organizations/org-governance/provisioning/targets",
            headers={"Idempotency-Key": "gov-target-00001"},
            json={"name": "Governance AWS", "provider": "aws", "account_id": "123456789012", "region": "ap-south-1",
                  "role_arn": "arn:aws:iam::123456789012:role/ByocProvisioning", "state_bucket": "customer-state-bucket-12345", "state_key_prefix": "byoc/state"},
        )
        assert target_response.status_code == 201, target_response.text
        target = target_response.json()
        verify = client.post(f"/v1/organizations/org-governance/provisioning/targets/{target['id']}/verify", headers={"Idempotency-Key": "gov-verify-00001"}, json={})
        assert verify.status_code == 202, verify.text
        assert run_once(settings, role_provider=FakeRoleProvider(), cipher=cipher, database_url=db_url)
        stack_response = client.post(
            "/v1/organizations/org-governance/provisioning/stacks", headers={"Idempotency-Key": "gov-stack-00001"},
            json={"target_id": target["id"], "name": "Governance bucket", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-gov-bucket-12345"}},
        )
        assert stack_response.status_code == 201, stack_response.text
        stack = stack_response.json()
        engine = build_engine(db_url)
        from sqlalchemy.orm import Session
        with Session(engine) as db:
            row = db.get(ProvisioningStack, stack["id"])
            row.status = "deployed"
            db.commit()
        engine.dispose()

        scan = client.post(
            "/v1/organizations/org-governance/governance/drift-scans",
            headers={"Idempotency-Key": "gov-scan-000001"}, json={"stack_id": stack["id"]},
        )
        assert scan.status_code == 202, scan.text
        assessment_id = scan.json()["assessment"]["id"]
        assert scan.json()["assessment"]["job_id"] == scan.json()["job"]["id"]
        replay = client.post(
            "/v1/organizations/org-governance/governance/drift-scans",
            headers={"Idempotency-Key": "gov-scan-000001"}, json={"stack_id": stack["id"]},
        )
        assert replay.status_code == 202
        assert replay.json()["assessment"]["id"] == assessment_id
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher, database_url=db_url)

        detail = client.get(f"/v1/organizations/org-governance/governance/assessments/{assessment_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["assessment"]["status"] == "drift_detected"
        assert detail.json()["assessment"]["risk_level"] == "critical"
        assert len(detail.json()["findings"]) == 2
        assert "before" not in str(detail.json()).lower()

        finding_id = detail.json()["findings"][0]["id"]
        acknowledged = client.post(f"/v1/organizations/org-governance/governance/findings/{finding_id}/acknowledge")
        assert acknowledged.status_code == 200
        assert acknowledged.json()["finding"]["status"] == "acknowledged"

        proposal = client.post(
            "/v1/organizations/org-governance/governance/remediation-proposals",
            headers={"Idempotency-Key": "gov-proposal-0001"},
            json={"assessment_id": assessment_id, "rationale": "Operator will compare the live cloud resource with the approved baseline and plan a reviewed correction."},
        )
        assert proposal.status_code == 201, proposal.text
        assert proposal.json()["execution"] == "not_executed_requires_operator_review"
        proposal_id = proposal.json()["proposal"]["id"]
        # The default policy requires acknowledgement of every finding before proposal acceptance.
        blocked_decision = client.post(
            f"/v1/organizations/org-governance/governance/remediation-proposals/{proposal_id}/decision",
            json={"decision": "accepted", "note": "This must be blocked while a finding remains open"},
        )
        assert blocked_decision.status_code == 409
        remaining = client.get(f"/v1/organizations/org-governance/governance/assessments/{assessment_id}").json()["findings"]
        for finding in remaining:
            if finding["status"] == "open":
                ack = client.post(f"/v1/organizations/org-governance/governance/findings/{finding['id']}/acknowledge")
                assert ack.status_code == 200
        decision = client.post(
            f"/v1/organizations/org-governance/governance/remediation-proposals/{proposal_id}/decision",
            json={"decision": "accepted", "note": "Reviewed by platform owner"},
        )
        assert decision.status_code == 200
        assert decision.json()["proposal"]["status"] == "accepted"
        assert executor.called == 1

        # A later clean read-only assessment resolves previously open/acknowledged findings.
        clean_scan = client.post(
            "/v1/organizations/org-governance/governance/drift-scans",
            headers={"Idempotency-Key": "gov-scan-clean-01"}, json={"stack_id": stack["id"]},
        )
        assert clean_scan.status_code == 202
        clean_executor = FakeDriftExecutor([])
        assert run_once(settings, role_provider=FakeRoleProvider(), executor=clean_executor, cipher=cipher, database_url=db_url)
        refreshed = client.get(f"/v1/organizations/org-governance/governance/assessments/{assessment_id}").json()
        assert all(item["status"] == "resolved" for item in refreshed["findings"])


def test_governance_policy_requires_owner_admin_and_is_versioned(tmp_path):
    client, _settings, _cipher, _db_url = _client(tmp_path)
    with client:
        initial = client.get("/v1/organizations/org-governance/governance/policies")
        assert initial.status_code == 200
        assert initial.json()["version"] == 1
        changed = client.put("/v1/organizations/org-governance/governance/policies", json={"policy": {"critical_on_destroy_drift": False}})
        assert changed.status_code == 200
        assert changed.json()["version"] == 1
        changed = client.put("/v1/organizations/org-governance/governance/policies", json={"policy": {"critical_on_destroy_drift": False, "require_acknowledgement_for_drift": False}})
        assert changed.status_code == 200
        assert changed.json()["version"] == 2
    viewer_client, *_ = _client(tmp_path / "viewer", role="developer")
    with viewer_client:
        response = viewer_client.put("/v1/organizations/org-governance/governance/policies", json={"policy": DEFAULT_POLICY})
        assert response.status_code == 403


def test_terraform_drift_scan_uses_refresh_only_and_never_applies(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from app.executor import TerraformExecutor

    target = SimpleNamespace(
        provider="aws", region="ap-south-1", state_bucket="customer-state-bucket-12345",
        organization_id="org-1",
    )
    stack = SimpleNamespace(
        id="stack-drift-test", template_key="private_s3_bucket", template_version="0.9.0", state_key="byoc/state/drift.tfstate",
        inputs_json={"bucket_name": "byoc-assets-12345"},
    )
    credentials = SimpleNamespace(access_key="fake", secret_key="fake", session_token="fake")
    settings = SimpleNamespace(terraform_bin="terraform", terraform_work_root=str(tmp_path))
    executor = TerraformExecutor(settings)
    monkeypatch.setattr(executor, "_init", lambda *args, **kwargs: None)
    terraform_json = {
        "terraform_version": "1.10.5", "format_version": "1.2",
        "resource_drift": [{
            "address": "aws_s3_bucket.assets", "type": "aws_s3_bucket",
            "change": {"actions": ["update"], "before": {"secret": "never-store-this"}, "after": {"secret": "also-never-store"}},
        }],
    }
    command_calls = []
    # The shared bounded runner allows Terraform's documented detailed exit code 2.
    def fake_run(args, *rest, **kwargs):
        command_calls.append((list(args), dict(kwargs)))
        return json.dumps(terraform_json) if args[:2] == ["show", "-json"] else ""

    monkeypatch.setattr(executor, "_run", fake_run)
    result = executor.drift_scan(target, stack, credentials, 30)
    assert result["status"] == "drift_detected"
    assert result["drift_count"] == 1
    assert result["read_only"] is True
    assert "never-store-this" not in json.dumps(result)
    assert "also-never-store" not in json.dumps(result)
    assert any("-refresh-only" in args and "-detailed-exitcode" in args for args, _kwargs in command_calls)
    assert all("apply" not in args for args, _kwargs in command_calls)
    assert any(kwargs.get("allowed_exit_codes") == (0, 2) for _args, kwargs in command_calls)


def test_active_stack_job_rejects_drift_scan_without_orphan_assessment(tmp_path):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.db import DriftAssessment, ProvisioningJob, utc_now

    client, settings, cipher, db_url = _client(tmp_path)
    with client:
        target_response = client.post(
            "/v1/organizations/org-governance/provisioning/targets",
            headers={"Idempotency-Key": "gov-target-active-lane"},
            json={
                "name": "Governance active-lane target", "provider": "aws",
                "account_id": "123456789012", "region": "ap-south-1",
                "role_arn": "arn:aws:iam::123456789012:role/ByocProvisioning",
                "state_bucket": "customer-state-bucket-12345", "state_key_prefix": "byoc/state",
            },
        )
        assert target_response.status_code == 201, target_response.text
        target = target_response.json()
        verified = client.post(
            f"/v1/organizations/org-governance/provisioning/targets/{target['id']}/verify",
            headers={"Idempotency-Key": "gov-verify-active-lane"}, json={},
        )
        assert verified.status_code == 202, verified.text
        assert run_once(settings, role_provider=FakeRoleProvider(), cipher=cipher, database_url=db_url)
        stack_response = client.post(
            "/v1/organizations/org-governance/provisioning/stacks",
            headers={"Idempotency-Key": "gov-stack-active-lane"},
            json={
                "target_id": target["id"], "name": "Governance active-lane stack",
                "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-governance-active-lane"},
            },
        )
        assert stack_response.status_code == 201, stack_response.text
        stack = stack_response.json()
        engine = build_engine(db_url)
        now = utc_now()
        with Session(engine) as db:
            row = db.get(ProvisioningStack, stack["id"])
            row.status = "deployed"
            db.add(ProvisioningJob(
                id="pjob-governance-active-lane", organization_id="org-governance",
                kind="plan", target_id=target["id"], stack_id=stack["id"], plan_id=None,
                idempotency_key="gov-active-plan-0001", request_fingerprint="f" * 64,
                status="queued", attempts=0, created_by_sub="governance-user",
                created_at=now, context_json={},
            ))
            db.commit()

        conflict = client.post(
            "/v1/organizations/org-governance/governance/drift-scans",
            headers={"Idempotency-Key": "gov-drift-active-lane"},
            json={"stack_id": stack["id"]},
        )
        assert conflict.status_code == 409, conflict.text
        with Session(engine) as db:
            assessment = db.scalar(select(DriftAssessment).where(
                DriftAssessment.organization_id == "org-governance",
                DriftAssessment.stack_id == stack["id"],
            ))
            assert assessment is None
            active = db.scalar(select(ProvisioningJob).where(
                ProvisioningJob.stack_id == stack["id"],
                ProvisioningJob.status.in_(["queued", "running"]),
            ))
            assert active is not None
            assert active.id == "pjob-governance-active-lane"
        engine.dispose()
