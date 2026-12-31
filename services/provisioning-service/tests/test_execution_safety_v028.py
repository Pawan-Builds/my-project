from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db import Base, ProvisioningJob, as_utc, build_engine, utc_now
from app.security import hash_lease
from app.worker import (
    ProvisioningLeaseHeartbeat,
    _set_terminal_job_state,
    claim_job,
    recover_expired_jobs,
    renew_provisioning_job_lease,
)


def _settings(db_url: str) -> Settings:
    return Settings(
        database_url=db_url,
        internal_service_key="test-internal-service-key-not-real",
        organization_service_url="http://organization.test",
        entitlements_url="http://entitlements.test",
        github_integration_url="http://github.test",
        app_env="test",
        external_id_secret="test-external-id-pepper-not-real",
        plan_encryption_key="",
        kms_key_id="",
        platform_principal_arn="arn:aws:iam::111122223333:role/ByocProvisioning",
        terraform_bin="terraform",
        terraform_work_root="/tmp/byoc-v028-tests",
        worker_poll_seconds=1,
        worker_lease_seconds=1800,
        worker_timeout_seconds=120,
        plan_ttl_seconds=1800,
        max_attempts=3,
    )


def _job(job_id: str, *, status: str = "queued", stack_id: str | None = None) -> ProvisioningJob:
    now = utc_now()
    return ProvisioningJob(
        id=job_id,
        organization_id="org-v028",
        kind="plan",
        target_id=None,
        stack_id=stack_id,
        plan_id=None,
        idempotency_key=f"idem-{job_id}",
        request_fingerprint="a" * 64,
        status=status,
        attempts=0,
        lease_token_hash=None,
        lease_generation=0,
        lease_heartbeat_at=None,
        lease_expires_at=None,
        error_code=None,
        error_summary=None,
        created_by_sub="test-subject",
        created_at=now,
        started_at=None,
        completed_at=None,
        context_json={},
    )


def _database(tmp_path):
    engine = build_engine(f"sqlite:///{tmp_path / 'provisioning-v028.db'}")
    Base.metadata.create_all(engine)
    return engine


def test_active_stack_partial_unique_index_blocks_concurrent_terraform_jobs(tmp_path):
    engine = _database(tmp_path)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        assert "uq_provisioning_job_active_stack" in {
            item["name"] for item in inspect(engine).get_indexes("provisioning_jobs")
        }
        with Session() as db:
            db.add(_job("job-active-a", status="queued", stack_id="stack-same"))
            db.commit()
        with Session() as db:
            db.add(_job("job-active-b", status="running", stack_id="stack-same"))
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
        with Session() as db:
            first = db.get(ProvisioningJob, "job-active-a")
            first.status = "failed"
            db.commit()
        with Session() as db:
            db.add(_job("job-active-c", status="queued", stack_id="stack-same"))
            db.commit()
    finally:
        engine.dispose()


def test_lease_renewal_requires_matching_token_generation_and_unexpired_lease(tmp_path):
    engine = _database(tmp_path)
    settings = _settings(str(tmp_path / "provisioning-v028.db"))
    now = utc_now()
    token = "current-worker-token"
    with sessionmaker(bind=engine)() as db:
        job = _job("job-lease", status="running")
        job.lease_generation = 7
        job.lease_token_hash = hash_lease(token, settings.external_id_secret)
        job.lease_expires_at = now + timedelta(minutes=10)
        job.lease_heartbeat_at = now - timedelta(minutes=1)
        db.add(job)
        db.commit()

    assert renew_provisioning_job_lease(engine, settings, "job-lease", token, 7)
    with sessionmaker(bind=engine)() as db:
        row = db.get(ProvisioningJob, "job-lease")
        assert row.lease_heartbeat_at is not None
        assert as_utc(row.lease_expires_at) > now + timedelta(minutes=20)

    # An old worker cannot renew the current generation, even with the job ID.
    assert not renew_provisioning_job_lease(engine, settings, "job-lease", token, 6)
    assert not renew_provisioning_job_lease(engine, settings, "job-lease", "wrong-token", 7)

    with sessionmaker(bind=engine)() as db:
        row = db.get(ProvisioningJob, "job-lease")
        row.lease_expires_at = utc_now() - timedelta(seconds=1)
        db.commit()
    # Expired leases are never revived by a delayed heartbeat.
    assert not renew_provisioning_job_lease(engine, settings, "job-lease", token, 7)
    engine.dispose()


def test_reclaimed_job_increments_fencing_generation_and_old_worker_is_rejected(tmp_path):
    engine = _database(tmp_path)
    settings = _settings(str(tmp_path / "provisioning-v028.db"))
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with Session() as db:
            db.add(_job("job-reclaim"))
            db.commit()
            first, first_token = claim_job(db, settings)
            assert first is not None and first_token
            first_generation = first.lease_generation
            first.lease_expires_at = utc_now() - timedelta(seconds=1)
            db.commit()
            assert recover_expired_jobs(db, settings) == 1
            second, second_token = claim_job(db, settings)
            assert second is not None and second_token
            assert second.lease_generation == first_generation + 1
            assert second.lease_token_hash != hash_lease(first_token, settings.external_id_secret)

        assert not renew_provisioning_job_lease(
            engine, settings, "job-reclaim", first_token, first_generation,
        )
        assert renew_provisioning_job_lease(
            engine, settings, "job-reclaim", second_token, first_generation + 1,
        )
    finally:
        engine.dispose()


def test_heartbeat_thread_renews_postgres_worker_lease(monkeypatch):
    from types import SimpleNamespace
    import time
    import app.worker as worker_module

    calls = []

    def fake_renew(_engine, _settings, job_id, _token, generation):
        calls.append((job_id, generation))
        return True

    monkeypatch.setattr(worker_module, "renew_provisioning_job_lease", fake_renew)
    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    settings = _settings("postgresql://unused")
    heartbeat = ProvisioningLeaseHeartbeat(
        engine, settings, "job-heartbeat", "heartbeat-worker-token", 3,
        interval_seconds=0.05,
    )
    heartbeat.start()
    try:
        time.sleep(0.16)
        assert not heartbeat.lost.is_set()
        assert heartbeat.ensure_owned()
        assert len(calls) >= 3
        assert all(item == ("job-heartbeat", 3) for item in calls)
    finally:
        heartbeat.stop()


def test_sqlite_test_mode_does_not_start_cross_connection_heartbeat():
    from types import SimpleNamespace

    engine = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))
    heartbeat = ProvisioningLeaseHeartbeat(
        engine, _settings("sqlite:///unused.db"), "job-sqlite",
        "test-token", 1, interval_seconds=0.05,
    )
    heartbeat.start()
    try:
        assert heartbeat.ensure_owned()
        assert not heartbeat._thread.is_alive()
    finally:
        heartbeat.stop()


def test_expired_apply_job_is_always_reconciliation_required_not_requeued(tmp_path):
    from app.db import CloudTarget, ProvisioningPlan, ProvisioningStack

    engine = _database(tmp_path)
    settings = _settings(str(tmp_path / "provisioning-v028.db"))
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = utc_now()
    with Session() as db:
        target = CloudTarget(
            id="target-reconcile-v028", organization_id="org-v028", name="Staging AWS",
            provider="aws", account_id="123456789012", region="ap-south-1",
            role_arn="arn:aws:iam::123456789012:role/ByocProvisioning",
            external_id_ciphertext="encrypted-external-id", state_bucket="state-bucket-v028",
            state_key_prefix="byoc/state", idempotency_key="target-reconcile-v028",
            request_fingerprint="d" * 64, status="verified", config_revision=1,
            created_by_sub="test-subject", created_at=now, updated_at=now,
        )
        db.add(target)
        stack = ProvisioningStack(
            id="stack-reconcile-v028", organization_id="org-v028", target_id=target.id,
            name="reconcile-stack", template_key="private_s3_bucket", template_version="0.9.0",
            inputs_json={"bucket_name": "byoc-reconcile-v028"}, state_key="byoc/state/reconcile.tfstate",
            idempotency_key="stack-reconcile-v028", request_fingerprint="e" * 64,
            config_hash="f" * 64, status="applying", outputs_json={}, verified_at=None,
            created_by_sub="test-subject", created_at=now, updated_at=now,
        )
        db.add(stack)
        plan = ProvisioningPlan(
            id="plan-reconcile-v028", organization_id="org-v028", stack_id=stack.id,
            target_id=target.id, plan_sha256="1" * 64, binding_hash="2" * 64,
            encrypted_plan="encrypted-plan", summary_json={"applyable": True, "blocked_addresses": []},
            status="applying", expires_at=now + timedelta(minutes=20),
            approved_by_sub="test-admin", approved_at=now - timedelta(minutes=2),
            apply_started_at=now - timedelta(minutes=1), applied_at=None, created_at=now - timedelta(minutes=2),
        )
        db.add(plan)
        job = _job("job-apply-reconcile-v028", status="running", stack_id=stack.id)
        job.kind = "apply"
        job.target_id = target.id
        job.plan_id = plan.id
        job.lease_generation = 4
        job.lease_token_hash = "3" * 64
        job.lease_expires_at = now - timedelta(seconds=1)
        job.lease_heartbeat_at = now - timedelta(minutes=1)
        job.attempts = 1
        db.add(job)
        db.commit()

        assert recover_expired_jobs(db, settings) == 1
        db.refresh(job)
        db.refresh(plan)
        db.refresh(stack)
        assert job.status == "reconciliation_required"
        assert plan.status == "reconciliation_required"
        assert stack.status == "reconciliation_required"
        assert job.lease_token_hash is None
        assert job.lease_heartbeat_at is None
    engine.dispose()


def test_terminal_job_transition_requires_current_fencing_generation(tmp_path):
    engine = _database(tmp_path)
    settings = _settings(str(tmp_path / "provisioning-v028.db"))
    token = "terminal-worker-token"
    now = utc_now()
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as db:
        job = _job("job-terminal-fenced", status="running")
        job.lease_generation = 9
        job.lease_token_hash = hash_lease(token, settings.external_id_secret)
        job.lease_heartbeat_at = now
        job.lease_expires_at = now + timedelta(minutes=5)
        db.add(job)
        db.commit()

    with Session() as db:
        job = db.get(ProvisioningJob, "job-terminal-fenced")
        assert not _set_terminal_job_state(
            db, job, settings, token, status="succeeded", lease_generation=8,
        )
        assert not _set_terminal_job_state(
            db, job, settings, token, status="succeeded", lease_generation=None,
        )
        db.rollback()

    with Session() as db:
        job = db.get(ProvisioningJob, "job-terminal-fenced")
        assert _set_terminal_job_state(
            db, job, settings, token, status="succeeded", lease_generation=9,
        )
        db.commit()
        db.refresh(job)
        assert job.status == "succeeded"
        assert job.lease_token_hash is None
        assert job.lease_expires_at is None
        assert job.lease_heartbeat_at is None
    engine.dispose()
