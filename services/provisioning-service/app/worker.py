from __future__ import annotations

import hashlib
import logging
import secrets
import time
import uuid
import os
import httpx
import threading
from datetime import timedelta

from sqlalchemy import select, text, update
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.crypto import ArtifactCipher
from app.audit_integrity import append_audit_event
from app.db import (
    CloudTarget, ProvisioningAuditEvent, ProvisioningJob, ProvisioningPlan, ProvisioningPlanCostReview,
    ProvisioningStack, GovernancePolicy, DriftAssessment, GovernanceFinding,
    ComplianceMonitor, ComplianceAssessment, ComplianceFinding,
    apply_migrations, as_utc, build_engine, utc_now,
)
from app.executor import MultiCloudRoleProvider, TerraformError, TerraformExecutor
from app.security import hash_lease, safe_error
from app.governance import DEFAULT_POLICY, evaluate_drift, normalize_policy
from app.compliance import evaluate_compliance


def wait_for_database(engine, *, attempts: int = 20, initial_delay_seconds: float = 1.0, max_delay_seconds: float = 15.0, sleep=time.sleep) -> None:
    """Retry transient DNS/database startup races before initializing the worker."""
    delay = max(0.1, initial_delay_seconds)
    last_error: Exception | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except Exception as exc:
            last_error = exc
            logger.warning(
                "Provisioning worker database connection attempt %s/%s failed: %s",
                attempt, max(1, attempts), safe_error(str(exc)) or "database unavailable",
            )
            if attempt < max(1, attempts):
                sleep(delay)
                delay = min(max_delay_seconds, delay * 2)
    raise RuntimeError(
        "Provisioning worker could not reach PostgreSQL. Check the Compose provisioning network, "
        "the provisioning-postgres DNS alias, and DATABASE_URL."
    ) from last_error


def _audit(db, job: ProvisioningJob, event_type: str, summary: str, resource_id: str | None = None):
    append_audit_event(db, ProvisioningAuditEvent(
        id=f"paud_{uuid.uuid4().hex}", organization_id=job.organization_id,
        actor_sub=job.created_by_sub, actor_type="worker", event_type=event_type,
        resource_id=resource_id, summary=summary[:1000], details_json={"job_id": job.id}, created_at=utc_now(),
    ))


def _set_terminal_job_state(
    db, job: ProvisioningJob, settings: Settings, lease_token: str | None,
    *, status: str, error_code: str | None = None, error_summary: str | None = None,
    lease_generation: int | None = None,
) -> bool:
    now = utc_now()
    query = update(ProvisioningJob).where(
        ProvisioningJob.id == job.id,
        ProvisioningJob.status == "running",
    ).execution_options(synchronize_session=False)
    if lease_token is not None:
        # A token without its fencing generation is insufficient: after a
        # reclaim, the old process must not commit a terminal transition.
        if lease_generation is None:
            return False
        query = query.where(
            ProvisioningJob.lease_token_hash == hash_lease(lease_token, settings.external_id_secret),
            ProvisioningJob.lease_generation == int(lease_generation),
            ProvisioningJob.lease_expires_at.is_not(None),
            ProvisioningJob.lease_expires_at > now,
        )
    result = db.execute(query.values(
        status=status, completed_at=now, lease_token_hash=None, lease_expires_at=None,
        lease_heartbeat_at=None, error_code=error_code, error_summary=error_summary,
    ))
    return result.rowcount == 1


def recover_expired_jobs(db, settings: Settings) -> int:
    now = utc_now()
    rows = db.scalars(select(ProvisioningJob).where(
        ProvisioningJob.status == "running",
        ProvisioningJob.lease_expires_at.is_not(None),
        ProvisioningJob.lease_expires_at <= now,
    ).with_for_update(skip_locked=True)).all()
    recovered = 0
    for job in rows:
        plan = db.get(ProvisioningPlan, job.plan_id) if job.plan_id else None
        apply_started = bool(plan and plan.apply_started_at)
        if job.kind == "apply" and apply_started:
            job.status = "reconciliation_required"
            job.error_code = "WORKER_LOST_DURING_APPLY"
            job.error_summary = "Worker lease expired after apply was marked started. Inspect customer AWS resources and Terraform state before retrying."
            if plan:
                plan.status = "reconciliation_required"
                stack = db.get(ProvisioningStack, plan.stack_id)
                if stack:
                    stack.status = "reconciliation_required"
            _audit(db, job, "provisioning.apply_reconciliation_required", job.error_summary, job.stack_id)
        elif job.attempts < settings.max_attempts:
            job.status = "queued"
            job.lease_token_hash = None
            job.lease_expires_at = None
            job.lease_heartbeat_at = None
            job.error_code = "WORKER_LEASE_EXPIRED_REQUEUED"
            job.error_summary = "Worker lease expired before a cloud apply started; job was returned to the queue."
        else:
            job.status = "failed"
            job.error_code = "WORKER_LEASE_EXPIRED"
            job.error_summary = "Worker lease expired and the retry limit was reached."
            if job.kind == "verify_target" and job.target_id:
                target = db.get(CloudTarget, job.target_id)
                if target:
                    target.status = "verification_failed"
                    target.updated_at = now
            if job.kind == "drift_scan":
                assessment_id = (job.context_json or {}).get("assessment_id")
                assessment = db.get(DriftAssessment, assessment_id) if assessment_id else None
                if assessment is not None and assessment.organization_id == job.organization_id:
                    assessment.status = "failed"
                    assessment.risk_level = "unknown"
                    assessment.summary_json = {"error_code": "WORKER_LEASE_EXPIRED", "read_only": True}
                    assessment.completed_at = now
            if job.kind == "compliance_scan":
                assessment_id = (job.context_json or {}).get("assessment_id")
                compliance_assessment = db.get(ComplianceAssessment, assessment_id) if assessment_id else None
                if compliance_assessment is not None and compliance_assessment.organization_id == job.organization_id:
                    compliance_assessment.status = "failed"
                    compliance_assessment.risk_level = "unknown"
                    compliance_assessment.summary_json = {"error_code": "WORKER_LEASE_EXPIRED", "read_only": True}
                    compliance_assessment.completed_at = now
            if job.kind == "plan" and job.stack_id:
                stack = db.get(ProvisioningStack, job.stack_id)
                if stack:
                    stack.status = "plan_failed"
                    stack.updated_at = now
        if job.status in {"failed", "reconciliation_required"}:
            job.lease_token_hash = None
            job.lease_expires_at = None
            job.lease_heartbeat_at = None
        job.completed_at = now if job.status in {"failed", "reconciliation_required"} else None
        recovered += 1
    if recovered:
        db.commit()
    return recovered


def claim_job(db, settings: Settings) -> tuple[ProvisioningJob | None, str | None]:
    now = utc_now()
    query = select(ProvisioningJob).where(ProvisioningJob.status == "queued").order_by(ProvisioningJob.created_at).limit(1)
    try:
        row = db.scalar(query.with_for_update(skip_locked=True))
    except Exception:
        row = db.scalar(query.with_for_update())
    if row is None:
        return None, None
    lease = secrets.token_urlsafe(32)
    row.status = "running"
    row.attempts += 1
    row.lease_generation = int(row.lease_generation or 0) + 1
    row.lease_token_hash = hash_lease(lease, settings.external_id_secret)
    row.lease_heartbeat_at = now
    row.lease_expires_at = now + timedelta(seconds=settings.worker_lease_seconds)
    row.started_at = row.started_at or now
    db.commit()
    db.refresh(row)
    return row, lease


def renew_provisioning_job_lease(
    engine, settings: Settings, job_id: str, lease_token: str, lease_generation: int,
    *, now=None,
) -> bool:
    """Renew only the currently owned, unexpired lease (never resurrect an expired worker).

    The monotonically increasing generation is a fencing token. A process that
    retained an old random token after a queue recovery cannot renew a newer
    worker's lease, even if it still knows the job ID.
    """
    now = now or utc_now()
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        result = db.execute(update(ProvisioningJob).where(
            ProvisioningJob.id == job_id,
            ProvisioningJob.status == "running",
            ProvisioningJob.lease_generation == int(lease_generation),
            ProvisioningJob.lease_token_hash == hash_lease(lease_token, settings.external_id_secret),
            ProvisioningJob.lease_expires_at.is_not(None),
            ProvisioningJob.lease_expires_at > now,
        ).values(
            lease_heartbeat_at=now,
            lease_expires_at=now + timedelta(seconds=settings.worker_lease_seconds),
        ).execution_options(synchronize_session=False))
        db.commit()
        return result.rowcount == 1


class ProvisioningLeaseHeartbeat:
    """Continuously renew a worker lease and fail closed when ownership is uncertain."""

    def __init__(
        self, engine, settings: Settings, job_id: str, lease_token: str,
        lease_generation: int, *, interval_seconds: float | None = None,
    ):
        self.engine = engine
        self.settings = settings
        self.job_id = job_id
        self.lease_token = lease_token
        self.lease_generation = int(lease_generation)
        default_interval = min(30.0, max(5.0, settings.worker_lease_seconds / 3.0))
        self.interval_seconds = max(0.05, float(interval_seconds or default_interval))
        # SQLite is supported only for local/test operation and cannot safely
        # host the independent heartbeat writer while a worker transaction is
        # open. Production Settings.validate rejects SQLite; PostgreSQL always
        # runs the real heartbeat thread.
        self._sqlite_test_mode = getattr(getattr(engine, "dialect", None), "name", None) == "sqlite"
        self.lost = threading.Event()
        self._stop = threading.Event()
        self._last_success = time.monotonic()
        self._thread = threading.Thread(
            target=self._run, name=f"byoc-lease-{job_id[-12:]}", daemon=True,
        )

    def start(self) -> None:
        if not self._sqlite_test_mode:
            self._thread.start()

    def _renew_once(self) -> bool:
        renewed = renew_provisioning_job_lease(
            self.engine, self.settings, self.job_id, self.lease_token,
            self.lease_generation,
        )
        if renewed:
            self._last_success = time.monotonic()
            self.lost.clear()
            return True
        self.lost.set()
        return False

    def ensure_owned(self) -> bool:
        """Perform a synchronous DB fencing check before/after important work."""
        if self._sqlite_test_mode:
            return True
        if self.lost.is_set():
            # A transient heartbeat DB failure may recover, but the DB predicate
            # still refuses any expired, replaced or terminal lease.
            try:
                return self._renew_once()
            except Exception:
                self.lost.set()
                return False
        try:
            return self._renew_once()
        except Exception as exc:
            logger.warning(
                "Provisioning lease ownership check failed for job %s: %s",
                self.job_id, safe_error(str(exc)) or "database unavailable",
            )
            self.lost.set()
            return False

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            try:
                if not self._renew_once():
                    logger.warning("Provisioning worker lost lease for job %s", self.job_id)
                    return
            except Exception as exc:
                logger.warning(
                    "Provisioning lease heartbeat failed for job %s: %s",
                    self.job_id, safe_error(str(exc)) or "database unavailable",
                )
                # Stop doing new work while there is still a safety margin before
                # expiry. In-flight apply is never automatically requeued; lease
                # recovery routes it to reconciliation_required.
                if time.monotonic() - self._last_success >= self.settings.worker_lease_seconds * 0.70:
                    self.lost.set()
                    return

    def stop(self) -> None:
        self._stop.set()
        if not self._sqlite_test_mode and self._thread.is_alive():
            self._thread.join(timeout=max(1.0, self.interval_seconds + 1.0))


def enqueue_due_compliance_scans(db, *, now=None, max_per_tick: int = 20) -> int:
    """Atomically turn due monitor rows into durable, idempotent compliance jobs."""
    now = now or utc_now()
    due_rows = db.scalars(
        select(ComplianceMonitor)
        .where(ComplianceMonitor.enabled.is_(True), ComplianceMonitor.next_run_at.is_not(None), ComplianceMonitor.next_run_at <= now)
        .order_by(ComplianceMonitor.next_run_at, ComplianceMonitor.id)
        .limit(max(1, min(int(max_per_tick), 100)))
        .with_for_update(skip_locked=True)
    ).all()
    queued = 0
    changed = False
    for monitor in due_rows:
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == monitor.stack_id,
            ProvisioningStack.organization_id == monitor.organization_id,
        ))
        target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == stack.target_id,
            CloudTarget.organization_id == monitor.organization_id,
        )) if stack is not None else None
        if stack is None or target is None:
            monitor.enabled = False
            monitor.next_run_at = None
            monitor.updated_at = now
            changed = True
            continue
        scheduled_for = as_utc(monitor.next_run_at)
        key = f"cmon:{monitor.id}:{int(scheduled_for.timestamp())}"
        fingerprint = hashlib.sha256(
            f"{monitor.organization_id}|{monitor.stack_id}|{monitor.interval_minutes}|{int(scheduled_for.timestamp())}".encode()
        ).hexdigest()
        existing = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == monitor.organization_id,
            ProvisioningJob.idempotency_key == key,
        ))
        active_stack_job = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.stack_id == stack.id,
            ProvisioningJob.status.in_(["queued", "running"]),
        ).limit(1))
        if existing is None and active_stack_job is None:
            assessment = ComplianceAssessment(
                id=f"cpa_{uuid.uuid4().hex}", organization_id=monitor.organization_id,
                target_id=target.id, stack_id=stack.id, monitor_id=monitor.id,
                status="queued", posture_score=0, risk_level="unknown",
                passed_count=0, warned_count=0, failed_count=0,
                summary_json={"scheduled": True, "read_only": True},
                created_by_sub=monitor.created_by_sub, created_at=now,
            )
            job = ProvisioningJob(
                id=f"pjob_{uuid.uuid4().hex}", organization_id=monitor.organization_id,
                kind="compliance_scan", target_id=target.id, stack_id=stack.id,
                plan_id=None, idempotency_key=key, request_fingerprint=fingerprint,
                status="queued", attempts=0, created_by_sub=monitor.created_by_sub,
                created_at=now, context_json={"assessment_id": assessment.id, "monitor_id": monitor.id},
            )
            db.add(assessment)
            db.add(job)
            assessment.job_id = job.id
            queued += 1
        # Do not burst through missed intervals after a prolonged outage. One due
        # assessment is queued, then the next deadline is based on the current time.
        monitor.next_run_at = now + timedelta(minutes=monitor.interval_minutes)
        monitor.updated_at = now
        changed = True
    if changed:
        db.commit()
    return queued


def process_job(
    job_id: str, settings: Settings, *, lease_token: str | None = None,
    lease_generation: int | None = None, role_provider=None, executor=None,
    cipher=None, database_url: str | None = None,
) -> dict:
    engine = build_engine(database_url or settings.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    cipher = cipher or ArtifactCipher(settings)
    role_provider = role_provider or MultiCloudRoleProvider(settings, cipher)
    executor = executor or TerraformExecutor(settings)
    heartbeat: ProvisioningLeaseHeartbeat | None = None
    try:
        with SessionLocal() as db:
            job = db.get(ProvisioningJob, job_id)
            if job is None or job.status != "running":
                return {"status": "ignored"}
            if lease_token is not None:
                expected_lease = hash_lease(lease_token, settings.external_id_secret)
                if not job.lease_token_hash or not secrets.compare_digest(job.lease_token_hash, expected_lease):
                    return {"status": "ignored"}
                if lease_generation is None:
                    lease_generation = int(job.lease_generation or 0)
                if int(job.lease_generation or 0) != int(lease_generation):
                    return {"status": "ignored"}
                heartbeat = ProvisioningLeaseHeartbeat(
                    engine, settings, job_id, lease_token, int(lease_generation),
                )
                heartbeat.start()
            target = db.get(CloudTarget, job.target_id) if job.target_id else None
            stack = db.get(ProvisioningStack, job.stack_id) if job.stack_id else None
            plan = db.get(ProvisioningPlan, job.plan_id) if job.plan_id else None
            credentials = None
            assessment = None
            compliance_assessment = None
            try:
                if target is None:
                    raise TerraformError("TARGET_NOT_FOUND", "Provisioning target no longer exists")
                if target.organization_id != job.organization_id:
                    raise TerraformError("TENANT_BINDING_MISMATCH", "Provisioning target does not belong to the job organization")
                if stack is not None and (stack.organization_id != job.organization_id or stack.target_id != target.id):
                    raise TerraformError("TENANT_BINDING_MISMATCH", "Provisioning stack does not belong to the job organization and target")
                if plan is not None and (plan.organization_id != job.organization_id or stack is None or plan.stack_id != stack.id or plan.target_id != target.id):
                    raise TerraformError("TENANT_BINDING_MISMATCH", "Provisioning plan does not belong to the job organization, stack and target")
                if job.kind != "compliance_scan":
                    credentials = role_provider.assume(target)
                if job.kind == "verify_target":
                    target.status = "verified"
                    target.verified_at = utc_now()
                    target.updated_at = utc_now()
                    _audit(db, job, "provisioning.target_verified", f"{target.provider.upper()} identity and target scope were verified", target.id)
                elif job.kind == "compliance_scan":
                    if stack is None:
                        raise TerraformError("STACK_NOT_FOUND", "Compliance assessment stack was not found")
                    context = job.context_json or {}
                    assessment_id = context.get("assessment_id")
                    compliance_assessment = db.get(ComplianceAssessment, assessment_id) if assessment_id else None
                    if (compliance_assessment is None or compliance_assessment.organization_id != job.organization_id
                            or compliance_assessment.stack_id != stack.id or compliance_assessment.target_id != target.id):
                        raise TerraformError("COMPLIANCE_ASSESSMENT_NOT_FOUND", "Compliance assessment context is missing or does not match its stack and target")
                    monitor_id = context.get("monitor_id")
                    monitor = db.get(ComplianceMonitor, monitor_id) if monitor_id else None
                    if monitor_id and (monitor is None or monitor.organization_id != job.organization_id or monitor.stack_id != stack.id):
                        raise TerraformError("COMPLIANCE_MONITOR_NOT_FOUND", "Compliance monitor context does not match its stack and organization")

                    drift_status = None
                    drift_risk = "unknown"
                    drift_count = None
                    if target.status == "verified" and stack.status in {"deployed", "reconciliation_required", "plan_ready"}:
                        credentials = role_provider.assume(target)
                        if credentials.account_id != target.account_id:
                            raise TerraformError("TARGET_ACCOUNT_MISMATCH", "Obtained cloud identity does not match the registered target account")
                        scan = executor.drift_scan(target, stack, credentials, settings.worker_timeout_seconds)
                        drift_records = scan.get("resource_drift", [])
                        drift_count = int(scan.get("drift_count", 0))
                        drift_status = scan.get("status", "drift_detected" if drift_count else "no_drift")
                        policy_row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == job.organization_id))
                        policy = normalize_policy(policy_row.policy_json if policy_row else DEFAULT_POLICY)
                        policy_version = policy_row.version if policy_row else 1
                        drift_items, drift_risk = evaluate_drift(drift_records, policy)
                        drift_row = DriftAssessment(
                            id=f"drift_{uuid.uuid4().hex}", organization_id=job.organization_id,
                            target_id=target.id, stack_id=stack.id, job_id=job.id, provider=target.provider,
                            status=drift_status, risk_level=drift_risk, drift_count=drift_count,
                            summary_json={
                                "provider": target.provider,
                                "resource_drift": drift_records[:1000],
                                "terraform_version": scan.get("terraform_version", "unknown"),
                                "format_version": scan.get("format_version", "unknown"),
                                "refresh_only": True, "read_only": True,
                                "policy_evaluation": {"version": policy_version, "finding_count": len(drift_items), "risk_level": drift_risk},
                                "source": "scheduled_compliance_monitor" if monitor_id else "on_demand_compliance_assessment",
                            },
                            policy_version=policy_version, created_by_sub=job.created_by_sub, created_at=utc_now(),
                            completed_at=utc_now(),
                        )
                        db.add(drift_row)
                        db.flush()
                        compliance_assessment.drift_assessment_id = drift_row.id
                        current_addresses = {item.get("resource_address") for item in drift_items}
                        previous_findings = db.scalars(select(GovernanceFinding).where(
                            GovernanceFinding.organization_id == job.organization_id,
                            GovernanceFinding.stack_id == stack.id,
                            GovernanceFinding.status.in_(["open", "acknowledged"]),
                        )).all()
                        for previous in previous_findings:
                            if previous.resource_address not in current_addresses:
                                previous.status = "resolved"
                        for item in drift_items:
                            db.add(GovernanceFinding(
                                id=f"gfind_{uuid.uuid4().hex}", organization_id=job.organization_id,
                                assessment_id=drift_row.id, stack_id=stack.id,
                                policy_key=item["policy_key"], severity=item["severity"],
                                resource_address=item["resource_address"], resource_type=item["resource_type"],
                                actions_json=item["actions"], summary=item["summary"], status="open", created_at=utc_now(),
                            ))

                    result = evaluate_compliance(
                        target=target, stack=stack, drift_status=drift_status,
                        drift_risk=drift_risk, drift_count=drift_count,
                    )
                    compliance_assessment.status = result["status"]
                    compliance_assessment.posture_score = result["posture_score"]
                    compliance_assessment.risk_level = result["risk_level"]
                    compliance_assessment.passed_count = result["passed_count"]
                    compliance_assessment.warned_count = result["warned_count"]
                    compliance_assessment.failed_count = result["failed_count"]
                    compliance_assessment.summary_json = {
                        "read_only": True, "scope": result["scope"],
                        "check_count": result["check_count"],
                        "checks": result["checks"],
                        "drift_assessment_id": compliance_assessment.drift_assessment_id,
                    }
                    compliance_assessment.completed_at = utc_now()
                    active_findings = db.scalars(select(ComplianceFinding).where(
                        ComplianceFinding.organization_id == job.organization_id,
                        ComplianceFinding.stack_id == stack.id,
                        ComplianceFinding.status.in_(["open", "acknowledged"]),
                    )).all()
                    current_rules = {item["rule_id"] for item in result["checks"] if item["status"] in {"warn", "fail"}}
                    for previous in active_findings:
                        if previous.rule_id not in current_rules:
                            previous.status = "resolved"
                    rule_categories = {
                        "BYOC-IDENTITY-001": "identity", "BYOC-PLATFORM-001": "platform",
                        "BYOC-IAC-001": "configuration", "BYOC-LIFECYCLE-001": "operations",
                        "BYOC-SECRETS-001": "secrets", "BYOC-DRIFT-001": "configuration",
                    }
                    for item in result["checks"]:
                        if item["status"] == "pass":
                            continue
                        db.add(ComplianceFinding(
                            id=f"cfnd_{uuid.uuid4().hex}", organization_id=job.organization_id,
                            assessment_id=compliance_assessment.id, stack_id=stack.id,
                            rule_id=item["rule_id"], category=rule_categories[item["rule_id"]],
                            severity=item["severity"], summary=item["summary"][:1000],
                            evidence_json=item["evidence"], status="open", created_at=utc_now(),
                        ))
                    if monitor is not None:
                        monitor.last_run_at = utc_now()
                        monitor.last_assessment_id = compliance_assessment.id
                        monitor.updated_at = utc_now()
                    _audit(
                        db, job, "governance.compliance_assessment_completed",
                        f"Read-only compliance assessment completed with score {result['posture_score']}/100 and {result['failed_count']} failed check(s)",
                        compliance_assessment.id,
                    )
                elif job.kind == "drift_scan":
                    if stack is None:
                        raise TerraformError("STACK_NOT_FOUND", "Drift assessment stack was not found")
                    if stack.status not in {"deployed", "reconciliation_required", "plan_ready"}:
                        raise TerraformError("STACK_NOT_DEPLOYED", "Drift assessment is available only for an existing deployed or reconciliation-required stack")
                    assessment_id = (job.context_json or {}).get("assessment_id")
                    assessment = db.get(DriftAssessment, assessment_id) if assessment_id else None
                    if assessment is None or assessment.organization_id != job.organization_id or assessment.stack_id != stack.id or assessment.target_id != target.id:
                        raise TerraformError("DRIFT_ASSESSMENT_NOT_FOUND", "Drift assessment job context is missing or does not match its stack and target")
                    if target.status != "verified" or credentials.account_id != target.account_id:
                        raise TerraformError("TARGET_NOT_VERIFIED", "Cloud target is not verified for the registered provider account")
                    policy_row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == job.organization_id))
                    policy = normalize_policy(policy_row.policy_json if policy_row else DEFAULT_POLICY)
                    policy_version = policy_row.version if policy_row else 1
                    scan = executor.drift_scan(target, stack, credentials, settings.worker_timeout_seconds)
                    findings, risk = evaluate_drift(scan.get("resource_drift", []), policy)
                    assessment.status = scan.get("status", "no_drift")
                    assessment.risk_level = risk
                    assessment.drift_count = int(scan.get("drift_count", len(findings)))
                    assessment.policy_version = policy_version
                    assessment.summary_json = {
                        "provider": target.provider,
                        "resource_drift": scan.get("resource_drift", [])[:1000],
                        "terraform_version": scan.get("terraform_version", "unknown"),
                        "format_version": scan.get("format_version", "unknown"),
                        "refresh_only": True,
                        "read_only": True,
                        "policy_evaluation": {"version": policy_version, "finding_count": len(findings), "risk_level": risk},
                    }
                    assessment.completed_at = utc_now()
                    current_addresses = {item.get("resource_address") for item in findings}
                    previous_findings = db.scalars(select(GovernanceFinding).where(
                        GovernanceFinding.organization_id == job.organization_id,
                        GovernanceFinding.stack_id == stack.id,
                        GovernanceFinding.status.in_(["open", "acknowledged"]),
                    )).all()
                    resolved_count = 0
                    for previous in previous_findings:
                        if previous.resource_address not in current_addresses:
                            previous.status = "resolved"
                            resolved_count += 1
                    assessment.summary_json["resolved_previous_findings"] = resolved_count
                    for item in findings:
                        db.add(GovernanceFinding(
                            id=f"gfind_{uuid.uuid4().hex}", organization_id=job.organization_id,
                            assessment_id=assessment.id, stack_id=stack.id,
                            policy_key=item["policy_key"], severity=item["severity"],
                            resource_address=item["resource_address"], resource_type=item["resource_type"],
                            actions_json=item["actions"], summary=item["summary"], status="open", created_at=utc_now(),
                        ))
                    _audit(
                        db, job, "governance.drift_assessment_completed",
                        f"{target.provider.upper()} read-only drift assessment completed: {assessment.drift_count} drifted resource(s)",
                        assessment.id,
                    )
                elif job.kind == "plan":
                    if stack is None or stack.status not in {"draft", "planning", "plan_failed", "plan_ready"}:
                        raise TerraformError("STACK_NOT_PLAN_READY", "Stack is not in a state that permits planning")
                    plan_bytes, summary = executor.plan(target, stack, credentials, settings.worker_timeout_seconds)
                    digest = hashlib.sha256(plan_bytes).hexdigest()
                    now = utc_now()
                    old_plans = db.scalars(select(ProvisioningPlan).where(
                        ProvisioningPlan.organization_id == job.organization_id,
                        ProvisioningPlan.stack_id == stack.id,
                        ProvisioningPlan.status.in_(["planned", "approved"]),
                    )).all()
                    for old in old_plans:
                        old.status = "invalidated"
                        old.encrypted_plan = ""
                    binding_hash = hashlib.sha256((
                        f"{job.organization_id}|{target.id}|{target.account_id}|{target.config_revision}|{stack.config_hash}|{digest}"
                    ).encode()).hexdigest()
                    row = ProvisioningPlan(
                        id=f"ppl_{uuid.uuid4().hex}", organization_id=job.organization_id,
                        stack_id=stack.id, target_id=target.id, plan_sha256=digest, binding_hash=binding_hash,
                        encrypted_plan=cipher.encrypt(plan_bytes), summary_json=summary,
                        status="planned", expires_at=now + timedelta(seconds=settings.plan_ttl_seconds),
                        created_at=now,
                    )
                    db.add(row)
                    stack.status = "plan_ready"
                    stack.updated_at = now
                    _audit(db, job, "provisioning.plan_created", "Create-only Terraform plan generated and stored encrypted", row.id)
                elif job.kind == "apply":
                    if stack is None or plan is None:
                        raise TerraformError("PLAN_NOT_FOUND", "Approved plan or stack was not found")
                    now = utc_now()
                    if target.status != "verified" or credentials.account_id != target.account_id:
                        raise TerraformError("TARGET_NOT_VERIFIED", "Cloud target is not verified for the registered provider account/subscription")
                    if plan.status != "approved" or as_utc(plan.expires_at) <= now:
                        raise TerraformError("PLAN_NOT_APPROVED_OR_EXPIRED", "Plan approval is missing or has expired")
                    cost_review = db.scalar(select(ProvisioningPlanCostReview).where(
                        ProvisioningPlanCostReview.organization_id == job.organization_id,
                        ProvisioningPlanCostReview.plan_id == plan.id,
                    ))
                    if (cost_review is None
                            or not secrets.compare_digest(cost_review.plan_sha256, plan.plan_sha256)
                            or not secrets.compare_digest(cost_review.binding_hash, plan.binding_hash)):
                        raise TerraformError("FINOPS_REVIEW_MISSING_OR_STALE", "A matching FinOps cost review is required before cloud apply")
                    if cost_review.impact_status == "over_budget" and settings.block_over_budget_changes:
                        raise TerraformError("FINOPS_BUDGET_EXCEEDED", "Cloud apply is blocked by the reviewed FinOps budget impact")
                    if settings.finops_preflight_required:
                        try:
                            impact_response = httpx.post(
                                f"{settings.finops_api_url}/v1/internal/finops/change-impact",
                                headers={"X-Internal-Service-Key": settings.internal_service_key},
                                json={
                                    "org_id": job.organization_id, "provider": target.provider,
                                    "account_id": target.account_id, "region": target.region,
                                    "currency": cost_review.currency,
                                    "monthly_cost_delta": str(cost_review.monthly_cost_delta),
                                }, timeout=4.0,
                            )
                        except httpx.RequestError as exc:
                            raise TerraformError("FINOPS_PREFLIGHT_UNAVAILABLE", "FinOps budget recheck is unavailable; cloud apply is blocked") from exc
                        if impact_response.status_code != 200:
                            raise TerraformError("FINOPS_PREFLIGHT_UNAVAILABLE", "FinOps budget recheck failed; cloud apply is blocked")
                        fresh_impact = impact_response.json()
                        if not isinstance(fresh_impact, dict) or fresh_impact.get("status") not in {"within_budget", "over_budget", "no_budget_configured"}:
                            raise TerraformError("FINOPS_PREFLIGHT_INVALID", "FinOps budget recheck returned an invalid response")
                        if fresh_impact["status"] == "over_budget" and settings.block_over_budget_changes:
                            raise TerraformError("FINOPS_BUDGET_EXCEEDED", "The latest FinOps budget recheck blocks this cloud apply")
                    if plan.summary_json.get("blocked_addresses") or not plan.summary_json.get("applyable"):
                        raise TerraformError("PLAN_POLICY_REJECTED", "Plan no longer satisfies the create-only policy")
                    expected_binding = hashlib.sha256((
                        f"{job.organization_id}|{target.id}|{target.account_id}|{target.config_revision}|"
                        f"{stack.config_hash}|{plan.plan_sha256}"
                    ).encode()).hexdigest()
                    if not secrets.compare_digest(plan.binding_hash, expected_binding):
                        raise TerraformError("STALE_PLAN_BINDING", "Target or stack configuration changed after approval")
                    if lease_token is not None:
                        db.refresh(job)
                        expected_lease = hash_lease(lease_token, settings.external_id_secret)
                        if job.status != "running" or not job.lease_token_hash or not job.lease_expires_at or as_utc(job.lease_expires_at) <= utc_now() or not secrets.compare_digest(job.lease_token_hash, expected_lease):
                            return {"status": "lease_lost_before_apply"}
                    if heartbeat is not None and not heartbeat.ensure_owned():
                        db.rollback()
                        return {"status": "lease_lost_before_apply"}
                    plan.apply_started_at = now
                    plan.status = "applying"
                    stack.status = "applying"
                    db.commit()
                    try:
                        verification = executor.apply(target, stack, credentials, plan.encrypted_plan, cipher, settings.worker_timeout_seconds, plan.plan_sha256)
                        if not isinstance(verification, dict) or verification.get("verified") is not True or not isinstance(verification.get("outputs"), dict):
                            raise TerraformError("POST_APPLY_VERIFICATION_FAILED", "The executor did not return a verified resource result")
                        stack.outputs_json = verification["outputs"]
                        stack.verified_at = utc_now()
                    except Exception as exc:
                        # The cloud may have accepted some or all operations. Never auto-retry apply.
                        plan.status = "reconciliation_required"
                        stack.status = "reconciliation_required"
                        error_code = getattr(exc, "code", "APPLY_RESULT_UNCERTAIN")
                        error_summary = safe_error(str(exc)) or "Apply result is uncertain; inspect cloud state and Terraform state."
                        if not _set_terminal_job_state(
                            db, job, settings, lease_token, status="reconciliation_required",
                            error_code=error_code, error_summary=error_summary,
                            lease_generation=lease_generation,
                        ):
                            db.rollback()
                            return {"status": "lease_lost_during_apply"}
                        _audit(db, job, "provisioning.apply_reconciliation_required", error_summary, stack.id)
                        db.commit()
                        return {"status": "reconciliation_required"}
                    if heartbeat is not None and not heartbeat.ensure_owned():
                        db.rollback()
                        return {"status": "lease_lost_during_apply"}
                    db.refresh(job)
                    if job.status != "running" or (lease_token is not None and (
                        not job.lease_token_hash or not job.lease_expires_at
                        or as_utc(job.lease_expires_at) <= utc_now()
                        or int(job.lease_generation or 0) != int(lease_generation or 0)
                        or not secrets.compare_digest(job.lease_token_hash, hash_lease(lease_token, settings.external_id_secret))
                    )):
                        plan.status = "reconciliation_required"
                        stack.status = "reconciliation_required"
                        job.status = "reconciliation_required"
                        job.error_code = "WORKER_LEASE_LOST_AFTER_APPLY"
                        job.error_summary = f"Terraform apply returned after its lease was lost; verify {target.provider.upper()} resources and state before proceeding."
                        job.completed_at = utc_now()
                        job.lease_token_hash = None
                        job.lease_expires_at = None
                        job.lease_heartbeat_at = None
                        _audit(db, job, "provisioning.apply_reconciliation_required", job.error_summary, stack.id)
                        db.commit()
                        return {"status": job.status}
                    plan.status = "applied"
                    plan.applied_at = utc_now()
                    plan.encrypted_plan = ""
                    stack.status = "deployed"
                    stack.updated_at = utc_now()
                    _audit(db, job, "provisioning.apply_succeeded", "Approved Terraform plan applied successfully", stack.id)
                else:
                    raise TerraformError("UNKNOWN_JOB_KIND", "Provisioning job type is not supported")
                if heartbeat is not None and not heartbeat.ensure_owned():
                    db.rollback()
                    return {"status": "lease_lost_before_completion"}
                if not _set_terminal_job_state(
                    db, job, settings, lease_token, status="succeeded",
                    lease_generation=lease_generation,
                ):
                    db.rollback()
                    return {"status": "lease_lost_before_completion"}
                db.commit()
                return {"status": "succeeded"}
            except Exception as exc:
                error_code = getattr(exc, "code", "PROVISIONING_JOB_FAILED")
                error_summary = safe_error(str(exc)) or "Provisioning job failed"
                if stack is not None and job.kind == "plan":
                    stack.status = "plan_failed"
                    stack.updated_at = utc_now()
                if job.kind == "drift_scan":
                    assessment_id = (job.context_json or {}).get("assessment_id")
                    failed_assessment = assessment or (db.get(DriftAssessment, assessment_id) if assessment_id else None)
                    if failed_assessment is not None and failed_assessment.organization_id == job.organization_id:
                        failed_assessment.status = "failed"
                        failed_assessment.risk_level = "unknown"
                        failed_assessment.summary_json = {"error_code": error_code, "error_summary": error_summary, "read_only": True}
                        failed_assessment.completed_at = utc_now()
                if job.kind == "compliance_scan":
                    context = job.context_json or {}
                    assessment_id = context.get("assessment_id")
                    failed_compliance = compliance_assessment or (db.get(ComplianceAssessment, assessment_id) if assessment_id else None)
                    if failed_compliance is not None and failed_compliance.organization_id == job.organization_id:
                        failed_compliance.status = "failed"
                        failed_compliance.risk_level = "unknown"
                        failed_compliance.summary_json = {"error_code": error_code, "error_summary": error_summary, "read_only": True}
                        failed_compliance.completed_at = utc_now()
                    monitor_id = context.get("monitor_id")
                    failed_monitor = db.get(ComplianceMonitor, monitor_id) if monitor_id else None
                    if failed_monitor is not None and failed_monitor.organization_id == job.organization_id:
                        failed_monitor.last_run_at = utc_now()
                        failed_monitor.last_assessment_id = failed_compliance.id if failed_compliance else None
                        failed_monitor.updated_at = utc_now()
                if target is not None and job.kind == "verify_target":
                    target.status = "verification_failed"
                    target.updated_at = utc_now()
                if not _set_terminal_job_state(
                    db, job, settings, lease_token, status="failed",
                    error_code=error_code, error_summary=error_summary,
                    lease_generation=lease_generation,
                ):
                    db.rollback()
                    return {"status": "lease_lost_during_failure"}
                _audit(db, job, f"provisioning.{job.kind}_failed", error_summary, stack.id if stack else target.id if target else None)
                db.commit()
                return {"status": "failed", "error_code": error_code}
            finally:
                # GCP impersonated credentials retain their source ADC/WIF
                # credential until the whole verify/plan/apply job completes.
                close_credentials = getattr(credentials, "close", None)
                if callable(close_credentials):
                    try:
                        close_credentials()
                    except Exception:
                        logger.exception("Failed to close provider credentials for provisioning job %s", job_id)
    finally:
        if heartbeat is not None:
            heartbeat.stop()
        engine.dispose()


def run_once(settings: Settings, *, database_url: str | None = None, role_provider=None, executor=None, cipher=None) -> bool:
    engine = build_engine(database_url or settings.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        with SessionLocal() as db:
            recover_expired_jobs(db, settings)
            enqueue_due_compliance_scans(db)
            job, lease = claim_job(db, settings)
            if job is None:
                return False
            job_id = job.id
            lease_generation = int(job.lease_generation or 0)
        process_job(
            job_id, settings, lease_token=lease, lease_generation=lease_generation,
            role_provider=role_provider, executor=executor, cipher=cipher,
            database_url=database_url,
        )
        return True
    finally:
        engine.dispose()


logger = logging.getLogger("byoc.provisioning.worker")


def main() -> None:
    settings = Settings.from_env()
    settings.validate("worker")
    engine = build_engine(settings.database_url)
    wait_for_database(
        engine,
        attempts=max(1, int(os.getenv("PROVISIONING_DB_CONNECT_ATTEMPTS", "20"))),
        initial_delay_seconds=max(0.1, float(os.getenv("PROVISIONING_DB_CONNECT_INITIAL_DELAY_SECONDS", "1"))),
        max_delay_seconds=max(1.0, float(os.getenv("PROVISIONING_DB_CONNECT_MAX_DELAY_SECONDS", "15"))),
    )
    apply_migrations(engine)
    engine.dispose()
    while True:
        try:
            handled = run_once(settings)
            if not handled:
                time.sleep(settings.worker_poll_seconds)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            # Never emit cloud credentials or raw Terraform output to process logs.
            logger.error("Provisioning worker iteration failed: %s", safe_error(str(exc)) or "unknown error")
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    main()
