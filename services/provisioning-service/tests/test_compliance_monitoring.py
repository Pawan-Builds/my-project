from __future__ import annotations

from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import ComplianceMonitor, ProvisioningStack, as_utc, build_engine, utc_now
from app.worker import enqueue_due_compliance_scans, run_once
from test_governance import FakeDriftExecutor, FakeRoleProvider, _client


def _prepare_deployed_stack(client, settings, cipher, db_url):
    target_response = client.post(
        "/v1/organizations/org-governance/provisioning/targets",
        headers={"Idempotency-Key": "cmp-target-0001"},
        json={"name": "Compliance AWS", "provider": "aws", "account_id": "123456789012", "region": "ap-south-1",
              "role_arn": "arn:aws:iam::123456789012:role/ByocProvisioning", "state_bucket": "customer-state-bucket-12345", "state_key_prefix": "byoc/state"},
    )
    assert target_response.status_code == 201, target_response.text
    target = target_response.json()
    verify = client.post(
        f"/v1/organizations/org-governance/provisioning/targets/{target['id']}/verify",
        headers={"Idempotency-Key": "cmp-verify-001"}, json={},
    )
    assert verify.status_code == 202, verify.text
    assert run_once(settings, role_provider=FakeRoleProvider(), cipher=cipher, database_url=db_url)
    stack_response = client.post(
        "/v1/organizations/org-governance/provisioning/stacks",
        headers={"Idempotency-Key": "cmp-stack-0001"},
        json={"target_id": target["id"], "name": "Compliance stack", "template_key": "private_s3_bucket", "inputs": {"bucket_name": "byoc-compliance-bucket-1"}},
    )
    assert stack_response.status_code == 201, stack_response.text
    stack = stack_response.json()
    engine = build_engine(db_url)
    with Session(engine) as db:
        row = db.get(ProvisioningStack, stack["id"])
        row.status = "deployed"
        db.commit()
    engine.dispose()
    return stack


def test_monitor_schedules_durable_assessment_and_worker_records_findings(tmp_path):
    client, settings, cipher, db_url = _client(tmp_path)
    executor = FakeDriftExecutor([{"address": "aws_s3_bucket.assets", "type": "aws_s3_bucket", "actions": ["delete"]}])
    with client:
        stack = _prepare_deployed_stack(client, settings, cipher, db_url)
        created = client.post(
            "/v1/organizations/org-governance/governance/compliance/monitors",
            json={"stack_id": stack["id"], "interval_minutes": 30, "enabled": True},
        )
        assert created.status_code == 201, created.text
        monitor = created.json()["monitor"]
        assert monitor["enabled"] is True
        assert monitor["interval_minutes"] == 30

        assert run_once(settings, role_provider=FakeRoleProvider(), executor=executor, cipher=cipher, database_url=db_url)
        history = client.get("/v1/organizations/org-governance/governance/compliance/assessments")
        assert history.status_code == 200, history.text
        assessment = history.json()["items"][0]
        assert assessment["status"] == "non_compliant"
        assert assessment["posture_score"] < 100
        detail = client.get(f"/v1/organizations/org-governance/governance/compliance/assessments/{assessment['id']}")
        assert detail.status_code == 200
        assert any(item["rule_id"] == "BYOC-DRIFT-001" for item in detail.json()["findings"])
        assert executor.called == 1

        engine = build_engine(db_url)
        with Session(engine) as db:
            stored = db.scalar(select(ComplianceMonitor).where(ComplianceMonitor.id == monitor["id"]))
            assert stored.last_assessment_id == assessment["id"]
            assert stored.next_run_at is not None
            assert as_utc(stored.next_run_at) > utc_now()
        engine.dispose()


def test_monitor_scheduler_queues_only_due_rows_and_is_idempotent(tmp_path):
    client, settings, cipher, db_url = _client(tmp_path)
    with client:
        stack = _prepare_deployed_stack(client, settings, cipher, db_url)
        created = client.post(
            "/v1/organizations/org-governance/governance/compliance/monitors",
            json={"stack_id": stack["id"], "interval_minutes": 60, "enabled": True},
        )
        assert created.status_code == 201
        engine = build_engine(db_url)
        with Session(engine) as db:
            monitor = db.scalar(select(ComplianceMonitor).where(ComplianceMonitor.stack_id == stack["id"]))
            monitor.next_run_at = utc_now() - timedelta(minutes=1)
            db.commit()
            assert enqueue_due_compliance_scans(db, now=utc_now()) == 1
            assert enqueue_due_compliance_scans(db, now=utc_now()) == 0
        engine.dispose()


def test_on_demand_assessment_is_idempotent_and_developer_can_run_it(tmp_path):
    client, settings, cipher, db_url = _client(tmp_path, role="developer")
    with client:
        stack = _prepare_deployed_stack(client, settings, cipher, db_url)
        monitor_denied = client.post(
            "/v1/organizations/org-governance/governance/compliance/monitors",
            json={"stack_id": stack["id"], "interval_minutes": 60, "enabled": True},
        )
        assert monitor_denied.status_code == 403

        headers = {"Idempotency-Key": "compliance-manual-01"}
        first = client.post(
            "/v1/organizations/org-governance/governance/compliance/assessments",
            headers=headers, json={"stack_id": stack["id"]},
        )
        assert first.status_code == 202, first.text
        replay = client.post(
            "/v1/organizations/org-governance/governance/compliance/assessments",
            headers=headers, json={"stack_id": stack["id"]},
        )
        assert replay.status_code == 202, replay.text
        assert replay.json()["assessment"]["id"] == first.json()["assessment"]["id"]
        assert replay.json()["job"]["reused"] is True


def test_active_stack_job_serializes_compliance_request_and_rolls_back_assessment(tmp_path):
    from app.db import ComplianceAssessment, ProvisioningJob

    client, settings, cipher, db_url = _client(tmp_path)
    with client:
        stack = _prepare_deployed_stack(client, settings, cipher, db_url)
        engine = build_engine(db_url)
        with Session(engine) as db:
            db.add(ProvisioningJob(
                id="pjob-active-plan-v028", organization_id="org-governance",
                kind="plan", target_id=None, stack_id=stack["id"], plan_id=None,
                idempotency_key="active-plan-v028", request_fingerprint="b" * 64,
                status="queued", attempts=0, lease_token_hash=None,
                lease_generation=0, lease_heartbeat_at=None, lease_expires_at=None,
                error_code=None, error_summary=None, created_by_sub="unit-user",
                created_at=utc_now(), started_at=None, completed_at=None, context_json={},
            ))
            db.commit()

        response = client.post(
            "/v1/organizations/org-governance/governance/compliance/assessments",
            headers={"Idempotency-Key": "compliance-active-stack-01"},
            json={"stack_id": stack["id"]},
        )
        assert response.status_code == 409, response.text
        assert "already queued or running" in response.text
        with Session(engine) as db:
            assessment = db.scalar(select(ComplianceAssessment).where(
                ComplianceAssessment.organization_id == "org-governance",
                ComplianceAssessment.stack_id == stack["id"],
            ))
            assert assessment is None
        engine.dispose()


def test_due_monitor_waits_until_existing_stack_job_finishes(tmp_path):
    from app.db import ProvisioningJob

    client, settings, cipher, db_url = _client(tmp_path)
    with client:
        stack = _prepare_deployed_stack(client, settings, cipher, db_url)
        created = client.post(
            "/v1/organizations/org-governance/governance/compliance/monitors",
            json={"stack_id": stack["id"], "interval_minutes": 30, "enabled": True},
        )
        assert created.status_code == 201, created.text
        engine = build_engine(db_url)
        with Session(engine) as db:
            monitor = db.scalar(select(ComplianceMonitor).where(ComplianceMonitor.stack_id == stack["id"]))
            monitor.next_run_at = utc_now() - timedelta(minutes=1)
            db.add(ProvisioningJob(
                id="pjob-active-stack-v028", organization_id="org-governance",
                kind="plan", target_id=None, stack_id=stack["id"], plan_id=None,
                idempotency_key="active-plan-scheduler-v028", request_fingerprint="c" * 64,
                status="running", attempts=1, lease_token_hash=None,
                lease_generation=1, lease_heartbeat_at=utc_now(),
                lease_expires_at=utc_now() + timedelta(minutes=10),
                error_code=None, error_summary=None, created_by_sub="unit-user",
                created_at=utc_now(), started_at=utc_now(), completed_at=None, context_json={},
            ))
            db.commit()
            queued = enqueue_due_compliance_scans(db)
            assert queued == 0
            db.refresh(monitor)
            assert as_utc(monitor.next_run_at) > utc_now()
            assert db.scalar(select(ProvisioningJob).where(
                ProvisioningJob.stack_id == stack["id"],
                ProvisioningJob.kind == "compliance_scan",
            )) is None
        engine.dispose()
