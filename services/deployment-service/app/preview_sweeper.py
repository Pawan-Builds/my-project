from __future__ import annotations

import logging
import os
import signal
import time
import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db import Deployment, DeploymentEvent, PreviewEnvironment, apply_migrations, build_engine, utc_now

log = logging.getLogger("byoc.preview-sweeper")


def queue_expired_previews(SessionLocal, *, now=None, batch_size: int = 100) -> int:
    """Queue expired previews safely; never retry a possibly partial deployment blindly."""
    now = now or utc_now()
    queued = 0
    with SessionLocal() as db:
        statement = select(PreviewEnvironment).where(
            PreviewEnvironment.status.in_(["pending", "active"]),
            PreviewEnvironment.expires_at <= now,
        ).order_by(PreviewEnvironment.expires_at.asc()).limit(batch_size)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        rows = db.scalars(statement).all()
        for preview in rows:
            deployment = db.get(Deployment, preview.deployment_id)
            preview.cleanup_requested_at = now
            preview.updated_at = now
            if deployment is not None and deployment.status in {
                "planning_queued", "awaiting_approval", "deployment_queued",
            }:
                # No runtime apply has started; cancel the queued work safely.
                deployment.status = "cancelled"
                deployment.last_error = "Preview TTL expired before apply; queued execution cancelled."
                deployment.updated_at = now
                deployment.lease_token_hash = None
                deployment.lease_expires_at = None
                deployment.lease_phase = None
                preview.status = "cleaned"
                preview.cleaned_at = now
                preview.lease_token_hash = None
                preview.lease_expires_at = None
            else:
                # Failed/cancelled/active states can hide partial runtime effects.
                # Always run idempotent target-side cleanup unless we know apply never began.
                preview.status = "cleanup_queued"
            if deployment is not None:
                db.add(DeploymentEvent(
                    id=f"deve_{uuid.uuid4().hex}", organization_id=preview.organization_id,
                    deployment_id=deployment.id, event_type="preview_ttl_expired",
                    actor_type="system", actor_sub=None,
                    message="Preview TTL expired; cleanup was queued or the unapplied request was cancelled.",
                    details_json={"preview_id": preview.id, "preview_status": preview.status}, created_at=now,
                ))
            queued += 1
        db.commit()
    return queued


def reconcile_expired_deployments(SessionLocal, *, now=None, batch_size: int = 100) -> int:
    """Recover expired apply and read-only reconciliation leases without replaying apply."""
    now = now or utc_now()
    recovered = 0
    with SessionLocal() as db:
        statement = select(Deployment).where(
            Deployment.status.in_(["deploying", "reconciling"]),
            Deployment.lease_expires_at.is_not(None),
            Deployment.lease_expires_at <= now,
        ).order_by(Deployment.lease_expires_at.asc()).limit(batch_size)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        rows = db.scalars(statement).all()
        for deployment in rows:
            expired_phase = deployment.lease_phase or "unknown"
            deployment.status = "needs_reconciliation"
            deployment.lease_token_hash = None
            deployment.lease_expires_at = None
            deployment.lease_phase = None
            if expired_phase == "deploy":
                deployment.last_error = (
                    "Agent lease expired during deployment; a read-only target reconciliation is required before retry."
                )
                event_type = "lease_expired_recovery_queued"
                message = "Expired deployment apply lease was moved to reconciliation; no apply replay was queued."
            else:
                deployment.last_error = "Read-only reconciliation lease expired without evidence; another inspection is safe."
                event_type = "reconciliation_lease_expired"
                message = "Read-only reconciliation lease expired; inspection was requeued without replaying the apply."
            deployment.updated_at = now
            db.add(DeploymentEvent(
                id=f"deve_{uuid.uuid4().hex}", organization_id=deployment.organization_id,
                deployment_id=deployment.id, event_type=event_type,
                actor_type="system", actor_sub=None, message=message,
                details_json={"attempt": deployment.attempts, "expired_phase": expired_phase}, created_at=now,
            ))
            recovered += 1
        db.commit()
    return recovered


def run() -> None:
    settings = Settings.from_env()
    settings.validate()
    engine = build_engine(settings.database_url)
    apply_migrations(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    interval = max(10, int(os.getenv("PREVIEW_SWEEP_INTERVAL_SECONDS", "60")))
    stop = False

    def request_stop(*_args):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    log.info("preview sweeper started; interval=%ss", interval)
    try:
        while not stop:
            try:
                count = queue_expired_previews(SessionLocal)
                recovered = reconcile_expired_deployments(SessionLocal)
                if count:
                    log.info("queued %s expired preview(s)", count)
                if recovered:
                    log.warning("moved %s expired deployment apply lease(s) to reconciliation", recovered)
            except Exception:
                log.exception("preview expiry sweep failed; will retry")
            for _ in range(interval):
                if stop:
                    break
                time.sleep(1)
    finally:
        engine.dispose()
        log.info("preview sweeper stopped")


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    run()
