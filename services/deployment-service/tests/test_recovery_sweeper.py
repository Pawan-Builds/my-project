from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Deployment, DeploymentEvent, DeploymentTarget, apply_migrations, build_engine, utc_now
from app.preview_sweeper import reconcile_expired_deployments


def _fixture():
    engine = build_engine("sqlite://")
    apply_migrations(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = utc_now()
    with SessionLocal() as db:
        target = DeploymentTarget(
            id="target_recovery", organization_id="org_a", name="cluster", runtime_type="kubernetes",
            status="connected", created_by_sub="owner", created_at=now, updated_at=now,
        )
        db.add(target)
        db.add(Deployment(
            id="deploy_expired", organization_id="org_a", target_id=target.id,
            pipeline_run_id="run_1234", image_ref="registry.example.test/acme/app",
            image_digest="sha256:" + "a" * 64,
            immutable_image_ref="registry.example.test/acme/app@sha256:" + "a" * 64,
            application_name="app", runtime_type="kubernetes", runtime_config_json={},
            status="deploying", lease_token_hash="b" * 64,
            lease_expires_at=now - timedelta(seconds=1), lease_phase="deploy", attempts=4,
            created_by_sub="owner", created_at=now, updated_at=now,
        ))
        db.commit()
    return engine, SessionLocal, now


def test_expired_apply_is_moved_to_reconciliation_with_system_audit_event():
    engine, SessionLocal, now = _fixture()
    try:
        assert reconcile_expired_deployments(SessionLocal, now=now) == 1
        with SessionLocal() as db:
            row = db.get(Deployment, "deploy_expired")
            assert row.status == "needs_reconciliation"
            assert row.lease_token_hash is None and row.lease_expires_at is None and row.lease_phase is None
            events = db.scalars(select(DeploymentEvent).where(DeploymentEvent.deployment_id == row.id)).all()
            assert len(events) == 1
            assert events[0].event_type == "lease_expired_recovery_queued"
        assert reconcile_expired_deployments(SessionLocal, now=now) == 0
    finally:
        engine.dispose()


def test_live_apply_lease_is_not_modified_by_recovery_sweeper():
    engine, SessionLocal, now = _fixture()
    try:
        with SessionLocal() as db:
            row = db.get(Deployment, "deploy_expired")
            row.lease_expires_at = now + timedelta(minutes=5)
            db.commit()
        assert reconcile_expired_deployments(SessionLocal, now=now) == 0
        with SessionLocal() as db:
            assert db.get(Deployment, "deploy_expired").status == "deploying"
    finally:
        engine.dispose()


def test_expired_read_only_reconciliation_lease_is_requeued_safely():
    engine, SessionLocal, now = _fixture()
    try:
        with SessionLocal() as db:
            row = db.get(Deployment, "deploy_expired")
            row.status = "reconciling"
            row.lease_phase = "reconcile"
            row.lease_token_hash = "c" * 64
            row.lease_expires_at = now - timedelta(seconds=10)
            db.commit()
        assert reconcile_expired_deployments(SessionLocal, now=now) == 1
        with SessionLocal() as db:
            row = db.get(Deployment, "deploy_expired")
            assert row.status == "needs_reconciliation"
            assert row.last_error and "another inspection is safe" in row.last_error
            event = db.scalar(select(DeploymentEvent).where(DeploymentEvent.deployment_id == row.id))
            assert event.event_type == "reconciliation_lease_expired"
    finally:
        engine.dispose()
