"""Real PostgreSQL integration checks for migration 0009 and fenced lease renewal.

The standard SQLite test suite intentionally skips this module unless
BYOC_PROVISIONING_TEST_DATABASE_URL is configured. The full-platform CI workflow
starts a disposable PostgreSQL 16 service, applies every SQL migration, and runs
this test against that database.
"""
from __future__ import annotations

import os
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db import CloudTarget, ProvisioningJob, ProvisioningStack, utc_now
from app.worker import hash_lease, renew_provisioning_job_lease


DATABASE_URL = os.getenv("BYOC_PROVISIONING_TEST_DATABASE_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="requires the disposable PostgreSQL database configured by CI",
)


def _settings() -> Settings:
    return Settings(
        database_url=DATABASE_URL,
        internal_service_key="postgres-v028-test-internal-key-not-real",
        organization_service_url="http://organization.test",
        entitlements_url="http://entitlements.test",
        github_integration_url="http://github.test",
        app_env="test",
        external_id_secret="postgres-v028-test-external-id-secret",
        plan_encryption_key="test-plan-encryption-key",
        kms_key_id="",
        platform_principal_arn="arn:aws:iam::111122223333:role/ByocProvisioning",
        terraform_bin="terraform",
        terraform_work_root="/tmp/byoc-v028-postgres-tests",
        worker_poll_seconds=1,
        worker_lease_seconds=1800,
        worker_timeout_seconds=120,
        plan_ttl_seconds=1800,
        max_attempts=3,
    )


def test_postgres_migration_enforces_single_active_stack_and_fenced_lease():
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=2, max_overflow=0)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    suffix = uuid.uuid4().hex
    organization_id = f"org-v028-pg-{suffix}"
    target_id = f"target-v028-{suffix}"
    stack_id = f"stack-v028-{suffix}"
    first_job_id = f"job-v028-a-{suffix}"
    second_job_id = f"job-v028-b-{suffix}"
    token = f"worker-token-{suffix}"
    settings = _settings()
    now = utc_now()

    try:
        columns = {item["name"] for item in inspect(engine).get_columns("provisioning_jobs")}
        assert {"lease_generation", "lease_heartbeat_at"}.issubset(columns)
        indexes = {item["name"] for item in inspect(engine).get_indexes("provisioning_jobs")}
        assert "uq_provisioning_job_active_stack" in indexes

        with Session() as db:
            target = CloudTarget(
                id=target_id,
                organization_id=organization_id,
                name=f"PostgreSQL execution test {suffix[:8]}",
                provider="aws",
                account_id="123456789012",
                region="ap-south-1",
                role_arn="arn:aws:iam::123456789012:role/ByocProvisioning",
                external_id_ciphertext="test-only-encrypted-external-id",
                state_bucket=f"byoc-state-{suffix[:20]}",
                state_key_prefix=f"byoc/{suffix}/state",
                idempotency_key=f"target-{suffix}",
                request_fingerprint="a" * 64,
                status="verified",
                config_revision=1,
                created_by_sub="postgres-integration-test",
                created_at=now,
                updated_at=now,
            )
            db.add(target)
            db.flush()
            stack = ProvisioningStack(
                id=stack_id,
                organization_id=organization_id,
                target_id=target_id,
                name=f"execution lane {suffix[:8]}",
                template_key="private_s3_bucket",
                template_version="0.9.0",
                inputs_json={"bucket_name": f"byoc-test-{suffix[:20]}"},
                state_key=f"byoc/{suffix}/terraform.tfstate",
                idempotency_key=f"stack-{suffix}",
                request_fingerprint="b" * 64,
                config_hash="c" * 64,
                status="deployed",
                outputs_json={},
                created_by_sub="postgres-integration-test",
                created_at=now,
                updated_at=now,
            )
            db.add(stack)
            db.flush()
            first = ProvisioningJob(
                id=first_job_id,
                organization_id=organization_id,
                kind="plan",
                target_id=target_id,
                stack_id=stack_id,
                plan_id=None,
                idempotency_key=f"job-a-{suffix}",
                request_fingerprint="d" * 64,
                status="running",
                attempts=1,
                lease_token_hash=hash_lease(token, settings.external_id_secret),
                lease_generation=11,
                lease_heartbeat_at=now,
                lease_expires_at=now + timedelta(minutes=10),
                created_by_sub="postgres-integration-test",
                created_at=now,
                started_at=now,
                context_json={},
            )
            db.add(first)
            db.commit()

        # The database constraint, not an API pre-check, is the final arbiter
        # when two API instances race to enqueue operations for the same stack.
        with Session() as db:
            duplicate = ProvisioningJob(
                id=second_job_id,
                organization_id=organization_id,
                kind="drift_scan",
                target_id=target_id,
                stack_id=stack_id,
                plan_id=None,
                idempotency_key=f"job-b-{suffix}",
                request_fingerprint="e" * 64,
                status="queued",
                attempts=0,
                created_by_sub="postgres-integration-test",
                created_at=now,
                context_json={},
            )
            db.add(duplicate)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

        # The worker heartbeat is accepted only for the live token and fence.
        assert renew_provisioning_job_lease(engine, settings, first_job_id, token, 11)
        assert not renew_provisioning_job_lease(engine, settings, first_job_id, token, 10)
        assert not renew_provisioning_job_lease(engine, settings, first_job_id, "wrong-token", 11)
        with Session() as db:
            current = db.get(ProvisioningJob, first_job_id)
            assert current is not None
            assert current.lease_heartbeat_at is not None
            current.lease_expires_at = utc_now() - timedelta(seconds=1)
            db.commit()
        assert not renew_provisioning_job_lease(engine, settings, first_job_id, token, 11)

        # A terminal job releases the active lane; historical job rows remain.
        with Session() as db:
            current = db.get(ProvisioningJob, first_job_id)
            assert current is not None
            current.status = "succeeded"
            current.lease_token_hash = None
            current.lease_heartbeat_at = None
            current.lease_expires_at = None
            current.completed_at = utc_now()
            db.commit()
            db.add(ProvisioningJob(
                id=second_job_id,
                organization_id=organization_id,
                kind="drift_scan",
                target_id=target_id,
                stack_id=stack_id,
                plan_id=None,
                idempotency_key=f"job-b-{suffix}",
                request_fingerprint="e" * 64,
                status="queued",
                attempts=0,
                created_by_sub="postgres-integration-test",
                created_at=utc_now(),
                context_json={},
            ))
            db.commit()
            assert db.scalar(select(ProvisioningJob).where(
                ProvisioningJob.stack_id == stack_id,
                ProvisioningJob.status.in_(["queued", "running"]),
            )) is not None
    finally:
        # Keep this test safe to rerun against a shared development PostgreSQL
        # instance: remove only rows with the unique IDs generated above.
        with Session() as db:
            db.query(ProvisioningJob).filter(ProvisioningJob.id.in_([first_job_id, second_job_id])).delete(synchronize_session=False)
            db.query(ProvisioningStack).filter(ProvisioningStack.id == stack_id).delete(synchronize_session=False)
            db.query(CloudTarget).filter(CloudTarget.id == target_id).delete(synchronize_session=False)
            db.commit()
        engine.dispose()
