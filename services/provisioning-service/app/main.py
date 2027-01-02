from __future__ import annotations

import hashlib
import hmac
import json
import zipfile
import re
import secrets
import uuid
import os

import httpx
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import text, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from app.config import Settings
from app.crypto import ArtifactCipher
from app.audit_integrity import GENESIS_HASH, append_audit_event, verify_audit_chain
from app.db import (
    CloudTarget, AuditChainHead, ProvisioningAuditEvent, ProvisioningDelivery, ProvisioningJob, ProvisioningPlan, ProvisioningPlanCostReview,
    ProvisioningStack, GovernancePolicy, DriftAssessment, GovernanceFinding, RemediationProposal,
    ComplianceMonitor, ComplianceAssessment, ComplianceFinding,
    apply_migrations, as_utc, build_engine, utc_now,
)
from app.delivery import build_source_export
from app.executor import TEMPLATES, validate_template_inputs
from app.governance import DEFAULT_POLICY, normalize_policy
from app.compliance import RULE_CATALOG
from app.schemas import (CustomerDeliveryStatus, GitHubPullRequestCreate, PlanApprove, PlanCostReview, StackCreate, TargetCreate,
                         GovernancePolicyUpdate, DriftScanCreate, RemediationProposalCreate, RemediationProposalDecision,
                         ComplianceMonitorCreate, ComplianceMonitorUpdate, ComplianceAssessmentCreate)
from app.security import hash_lease, remote_entitlement_checker, remote_membership_checker, request_fingerprint, safe_error

MembershipChecker = Callable[[str, str], dict[str, Any] | None]
EntitlementChecker = Callable[[str], dict[str, Any]]
FinOpsCostChecker = Callable[[str, str, str, str, str, str], dict[str, Any]]


def _target_payload(row: CloudTarget, external_id: str | None = None) -> dict[str, Any]:
    result = {
        "id": row.id, "name": row.name, "provider": row.provider,
        "account_id": row.account_id, "region": row.region,
        "role_arn": row.role_arn if row.provider == "aws" else None,
        "tenant_id": row.tenant_id, "resource_group_name": row.resource_group_name,
        "state_bucket": row.state_bucket, "state_key_prefix": row.state_key_prefix,
        "state_resource_group": row.state_resource_group, "state_container": row.state_container,
        "state_tenant_id": row.state_tenant_id, "state_subscription_id": row.state_subscription_id,
        "gcp_service_account_email": row.gcp_service_account_email,
        "gcp_state_project_id": row.gcp_state_project_id,
        "gcp_state_service_account_email": row.gcp_state_service_account_email,
        "status": row.status, "config_revision": row.config_revision,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "created_at": row.created_at.isoformat(),
    }
    if external_id is not None:
        result["external_id"] = external_id
    return result


def _stack_payload(row: ProvisioningStack) -> dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "target_id": row.target_id,
        "template_key": row.template_key, "template_version": row.template_version,
        "inputs": row.inputs_json, "state_key": row.state_key,
        "status": row.status, "outputs": row.outputs_json or {},
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _cost_review_payload(row: ProvisioningPlanCostReview | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row.id, "plan_id": row.plan_id, "reviewer_sub": row.reviewer_sub,
        "plan_sha256": row.plan_sha256, "binding_hash": row.binding_hash,
        "provider": row.provider, "currency": row.currency,
        "monthly_cost_delta": str(row.monthly_cost_delta), "rationale": row.rationale,
        "impact_status": row.impact_status, "budget_snapshot": row.budget_snapshot_json or {},
        "review_sha256": row.review_sha256, "created_at": as_utc(row.created_at).isoformat(),
    }


def _plan_payload(row: ProvisioningPlan) -> dict[str, Any]:
    return {
        "id": row.id, "stack_id": row.stack_id, "target_id": row.target_id,
        "plan_sha256": row.plan_sha256, "summary": row.summary_json,
        "status": row.status, "expires_at": as_utc(row.expires_at).isoformat(),
        "approved_by_sub": row.approved_by_sub,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "applied_at": row.applied_at.isoformat() if row.applied_at else None,
        "created_at": row.created_at.isoformat(),
    }


def _job_payload(row: ProvisioningJob, reused: bool = False) -> dict[str, Any]:
    return {
        "id": row.id, "kind": row.kind, "status": row.status,
        "target_id": row.target_id, "stack_id": row.stack_id, "plan_id": row.plan_id,
        "attempts": row.attempts, "error_code": row.error_code,
        "error_summary": row.error_summary,
        "lease_heartbeat_at": row.lease_heartbeat_at.isoformat() if row.lease_heartbeat_at else None,
        "created_at": row.created_at.isoformat(),
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "reused": reused,
    }


def _delivery_payload(row: ProvisioningDelivery) -> dict[str, Any]:
    return {
        "id": row.id,
        "stack_id": row.stack_id,
        "mode": row.mode,
        "package_sha256": row.package_sha256,
        "status": row.status,
        "status_detail": row.status_detail,
        "repository_id": row.repository_id,
        "repository_full_name": row.repository_full_name,
        "branch_name": row.branch_name,
        "pull_request_url": row.pull_request_url,
        "commit_sha": row.commit_sha,
        "latest_run_id": row.latest_run_id,
        "latest_run_attempt": row.latest_run_attempt,
        "latest_run_url": row.latest_run_url,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _audit(db: Session, org_id: str, actor_sub: str, event_type: str, summary: str, resource_id: str | None = None, details: dict | None = None) -> None:
    event = ProvisioningAuditEvent(
        id=f"paud_{uuid.uuid4().hex}", organization_id=org_id,
        actor_sub=actor_sub, actor_type="user", event_type=event_type,
        resource_id=resource_id, summary=summary[:1000], details_json=details or {}, created_at=utc_now(),
    )
    append_audit_event(db, event)


def _expire_old_plans(db: Session, org_id: str | None = None) -> int:
    now = utc_now()
    query = select(ProvisioningPlan).where(
        ProvisioningPlan.status.in_(["planned", "approved"]),
        ProvisioningPlan.expires_at <= now,
    )
    if org_id:
        query = query.where(ProvisioningPlan.organization_id == org_id)
    rows = db.scalars(query).all()
    for row in rows:
        row.status = "expired"
        row.encrypted_plan = ""
    if rows:
        db.commit()
    return len(rows)


def create_app(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
    membership_checker: MembershipChecker | None = None,
    entitlement_checker: EntitlementChecker | None = None,
    cipher: ArtifactCipher | None = None,
    finops_cost_checker: FinOpsCostChecker | None = None,
) -> FastAPI:
    configured = settings or Settings.from_env()
    engine = build_engine(database_url or configured.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    artifact_cipher = cipher

    def get_cipher() -> ArtifactCipher:
        nonlocal artifact_cipher
        if artifact_cipher is None:
            artifact_cipher = ArtifactCipher(configured)
        return artifact_cipher

    def finops_cost_impact(org_id: str, provider: str, account_id: str, region: str, currency: str, amount: str) -> dict[str, Any]:
        if finops_cost_checker is not None:
            return finops_cost_checker(org_id, provider, account_id, region, currency, amount)
        try:
            response = httpx.post(
                f"{configured.finops_api_url}/v1/internal/finops/change-impact",
                headers={"X-Internal-Service-Key": configured.internal_service_key},
                json={"org_id": org_id, "provider": provider, "account_id": account_id,
                      "region": region, "currency": currency, "monthly_cost_delta": amount},
                timeout=4.0,
            )
        except httpx.RequestError as exc:
            if configured.finops_preflight_required:
                raise HTTPException(status_code=503, detail="FinOps cost preflight is unavailable; infrastructure approval is blocked") from exc
            return {"status": "no_budget_configured", "budgets": [], "message": "FinOps preflight unavailable; no-budget policy permits review."}
        if response.status_code != 200:
            if not configured.finops_preflight_required:
                return {"status": "no_budget_configured", "budgets": [], "message": "FinOps preflight returned no usable budget context."}
            raise HTTPException(status_code=503, detail="FinOps could not evaluate the current organization budget; approval is blocked")
        result = response.json()
        if not isinstance(result, dict) or result.get("status") not in {"within_budget", "over_budget", "no_budget_configured"}:
            raise HTTPException(status_code=502, detail="FinOps preflight returned an invalid response")
        return result

    def membership(org_id: str, subject: str):
        if membership_checker:
            return membership_checker(org_id, subject)
        return remote_membership_checker(configured, org_id, subject)

    def get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        nonlocal artifact_cipher
        configured.validate("api")
        if artifact_cipher is None:
            artifact_cipher = ArtifactCipher(configured)
        app.state.cipher = artifact_cipher
        apply_migrations(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Provisioning Service", version="0.21.0",
        description=(
            "Governed AWS, Azure and Google Cloud provisioning with customer-controlled delivery. Managed apply remains hash-bound; "
            "source export and GitHub PR delivery never receive customer cloud credentials."
        ),
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_local = SessionLocal
    app.state.cipher = artifact_cipher
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[x.strip() for x in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if x.strip()],
        allow_methods=["GET", "POST", "PUT", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="provisioning-service", version="0.36.0")

    def require_access(org_id: str, user: dict, *, mutate: bool = False, approve: bool = False, feature: str | None = None) -> str:
        row = membership(org_id, user["sub"])
        role = row.get("role") if isinstance(row, dict) else None
        if role is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if role not in {"owner", "admin", "developer", "viewer"}:
            raise HTTPException(status_code=403, detail="Organization role is not recognized")
        if mutate and role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="A developer or organization administrator role is required")
        if approve and role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin may approve and apply infrastructure plans")
        required_feature = feature or "infrastructure_provisioning"
        entitlement = entitlement_checker(org_id) if entitlement_checker else remote_entitlement_checker(configured, org_id)
        if not entitlement.get("is_active"):
            raise HTTPException(status_code=402, detail="An active paid subscription is required for this feature")
        if not entitlement.get("features", {}).get(required_feature, False):
            raise HTTPException(status_code=403, detail=f"The {required_feature.replace('_', ' ')} feature is not included in this plan")
        return role

    def require_github_feature(org_id: str) -> None:
        entitlement = entitlement_checker(org_id) if entitlement_checker else remote_entitlement_checker(configured, org_id)
        if not entitlement.get("is_active") or not entitlement.get("features", {}).get("github_integration", False):
            raise HTTPException(status_code=403, detail="GitHub integration is not included in this organization's entitlement")

    def delivery_token(row: ProvisioningDelivery) -> str:
        try:
            return get_cipher().decrypt(row.callback_token_ciphertext).decode("utf-8")
        except Exception as exc:
            raise HTTPException(status_code=500, detail="Customer delivery callback token could not be recovered") from exc

    def create_delivery_row(
        db: Session, *, org_id: str, stack: ProvisioningStack, actor: str, mode: str,
        key: str, fingerprint: str, initial_status: str,
    ) -> tuple[ProvisioningDelivery, str, bool]:
        existing = db.scalar(select(ProvisioningDelivery).where(
            ProvisioningDelivery.organization_id == org_id,
            ProvisioningDelivery.idempotency_key == key,
        ))
        if existing:
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different delivery request")
            return existing, delivery_token(existing), True
        token = secrets.token_urlsafe(40)
        now = utc_now()
        row = ProvisioningDelivery(
            id=f"pdlv_{uuid.uuid4().hex}", organization_id=org_id, stack_id=stack.id,
            mode=mode, idempotency_key=key, request_fingerprint=fingerprint,
            package_sha256="pending", status=initial_status,
            callback_token_hash=hash_lease(token, configured.external_id_secret),
            callback_token_ciphertext=get_cipher().encrypt(token.encode("utf-8")),
            created_by_sub=actor, created_at=now, updated_at=now,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(ProvisioningDelivery).where(
                ProvisioningDelivery.organization_id == org_id,
                ProvisioningDelivery.idempotency_key == key,
            ))
            if existing and hmac.compare_digest(existing.request_fingerprint, fingerprint):
                return existing, delivery_token(existing), True
            raise HTTPException(status_code=409, detail="Idempotency-Key conflicts with another delivery request")
        db.refresh(row)
        return row, token, False

    def package_for_delivery(db: Session, row: ProvisioningDelivery) -> tuple[bytes, dict[str, str]]:
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == row.stack_id,
            ProvisioningStack.organization_id == row.organization_id,
        ))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == stack.target_id,
            CloudTarget.organization_id == row.organization_id,
        ))
        if target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="A verified cloud target is required to export this stack")
        if target.provider != "aws":
            raise HTTPException(status_code=409, detail="Azure source-export and GitHub PR generation are not enabled in v0.15.0; use managed hash-bound apply")
        package, digest, files = build_source_export(stack, target, row.id, row.created_at)
        if row.package_sha256 not in {"pending", digest}:
            raise HTTPException(status_code=409, detail="The delivery source package no longer matches its recorded digest")
        if row.package_sha256 == "pending":
            row.package_sha256 = digest
            row.updated_at = utc_now()
            db.commit()
        return package, files

    def require_idempotency(value: str | None) -> str:
        if not value or not re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", value):
            raise HTTPException(status_code=400, detail="Idempotency-Key header (8–128 safe characters) is required")
        return value

    def create_job(db: Session, *, org_id: str, actor: str, kind: str, key: str, fingerprint: str,
                   target_id: str | None = None, stack_id: str | None = None, plan_id: str | None = None,
                   context_json: dict | None = None, related_rows: list[Any] | None = None) -> tuple[ProvisioningJob, bool]:
        existing = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == org_id,
            ProvisioningJob.idempotency_key == key,
        ))
        if existing:
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different provisioning request")
            return existing, True
        row = ProvisioningJob(
            id=f"pjob_{uuid.uuid4().hex}", organization_id=org_id, kind=kind,
            target_id=target_id, stack_id=stack_id, plan_id=plan_id,
            idempotency_key=key, request_fingerprint=fingerprint,
            status="queued", attempts=0, created_by_sub=actor, created_at=utc_now(), context_json=context_json or {},
        )
        db.add(row)
        # Assessment and queue row must commit atomically. In particular, never
        # leave a queued drift/compliance assessment without its durable job if
        # the API process exits immediately after enqueue.
        for related_row in related_rows or []:
            if hasattr(related_row, "job_id"):
                related_row.job_id = row.id
            db.add(related_row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(ProvisioningJob).where(
                ProvisioningJob.organization_id == org_id,
                ProvisioningJob.idempotency_key == key,
            ))
            if existing and hmac.compare_digest(existing.request_fingerprint, fingerprint):
                return existing, True
            if stack_id is not None:
                active = db.scalar(select(ProvisioningJob).where(
                    ProvisioningJob.stack_id == stack_id,
                    ProvisioningJob.status.in_(["queued", "running"]),
                ).limit(1))
                if active is not None and active.organization_id == org_id:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            "Another provisioning operation is already queued or running for this stack "
                            f"(job {active.id}, kind {active.kind}, status {active.status}). Wait for it to finish before retrying."
                        ),
                    )
                raise HTTPException(
                    status_code=409,
                    detail="Another provisioning operation is already queued or running for this stack.",
                )
            raise HTTPException(status_code=409, detail="Idempotency-Key conflicts with another request")
        db.refresh(row)
        return row, False

    def _assessment_payload(row: DriftAssessment) -> dict[str, Any]:
        return {
            "id": row.id, "target_id": row.target_id, "stack_id": row.stack_id,
            "job_id": row.job_id, "provider": row.provider, "status": row.status,
            "risk_level": row.risk_level, "drift_count": row.drift_count,
            "summary": row.summary_json or {}, "policy_version": row.policy_version,
            "created_by_sub": row.created_by_sub, "created_at": row.created_at.isoformat(),
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        }

    def _finding_payload(row: GovernanceFinding) -> dict[str, Any]:
        return {
            "id": row.id, "assessment_id": row.assessment_id, "stack_id": row.stack_id,
            "policy_key": row.policy_key, "severity": row.severity,
            "resource_address": row.resource_address, "resource_type": row.resource_type,
            "actions": row.actions_json or [], "summary": row.summary, "status": row.status,
            "acknowledged_by_sub": row.acknowledged_by_sub,
            "acknowledged_at": row.acknowledged_at.isoformat() if row.acknowledged_at else None,
            "created_at": row.created_at.isoformat(),
        }

    def _proposal_payload(row: RemediationProposal) -> dict[str, Any]:
        return {
            "id": row.id, "assessment_id": row.assessment_id, "stack_id": row.stack_id,
            "rationale": row.rationale, "proposed_action": row.proposed_action,
            "status": row.status, "created_by_sub": row.created_by_sub,
            "created_at": row.created_at.isoformat(),
            "closed_by_sub": row.closed_by_sub,
            "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        }

    def _compliance_monitor_payload(row: ComplianceMonitor) -> dict[str, Any]:
        return {
            "id": row.id, "stack_id": row.stack_id, "interval_minutes": row.interval_minutes,
            "enabled": row.enabled,
            "next_run_at": as_utc(row.next_run_at).isoformat() if row.next_run_at else None,
            "last_run_at": as_utc(row.last_run_at).isoformat() if row.last_run_at else None,
            "last_assessment_id": row.last_assessment_id,
            "created_at": as_utc(row.created_at).isoformat(),
            "updated_at": as_utc(row.updated_at).isoformat(),
        }

    def _compliance_assessment_payload(row: ComplianceAssessment) -> dict[str, Any]:
        return {
            "id": row.id, "target_id": row.target_id, "stack_id": row.stack_id,
            "monitor_id": row.monitor_id, "job_id": row.job_id,
            "drift_assessment_id": row.drift_assessment_id,
            "status": row.status, "posture_score": row.posture_score,
            "risk_level": row.risk_level, "passed_count": row.passed_count,
            "warned_count": row.warned_count, "failed_count": row.failed_count,
            "summary": row.summary_json or {}, "created_by_sub": row.created_by_sub,
            "created_at": as_utc(row.created_at).isoformat(),
            "completed_at": as_utc(row.completed_at).isoformat() if row.completed_at else None,
        }

    def _compliance_finding_payload(row: ComplianceFinding) -> dict[str, Any]:
        return {
            "id": row.id, "assessment_id": row.assessment_id, "stack_id": row.stack_id,
            "rule_id": row.rule_id, "category": row.category,
            "severity": row.severity, "summary": row.summary,
            "evidence": row.evidence_json or {}, "status": row.status,
            "acknowledged_by_sub": row.acknowledged_by_sub,
            "acknowledged_at": as_utc(row.acknowledged_at).isoformat() if row.acknowledged_at else None,
            "created_at": as_utc(row.created_at).isoformat(),
        }

    @app.get("/health")
    def health():
        # Liveness only: this endpoint deliberately does not perform dependencies checks.
        return {"status": "ok", "service": "provisioning-service", "version": "0.19.0", "provider_scope": ["aws"] + (["azure"] if configured.azure_enabled else []) + (["gcp"] if configured.gcp_enabled else []), "templates": sorted(key for key, spec in TEMPLATES.items() if spec["provider"] == "aws" or (spec["provider"] == "azure" and configured.azure_enabled) or (spec["provider"] == "gcp" and configured.gcp_enabled))}

    @app.get("/ready")
    def readiness():
        # Docker and orchestrators should use readiness, not liveness, to decide
        # whether this API can accept work.
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="provisioning database is not reachable") from exc
        return {"status": "ready", "service": "provisioning-service", "version": "0.19.0"}

    @app.get("/v1/templates")
    def list_templates():
        providers = {"aws"} | ({"azure"} if configured.azure_enabled else set()) | ({"gcp"} if configured.gcp_enabled else set())
        return {"items": [
            {"key": key, "version": item["version"], "provider": item["provider"], "description": item["description"]}
            for key, item in TEMPLATES.items() if item["provider"] in providers
        ], "unsupported_providers": [provider for provider in ("azure", "gcp") if provider not in providers]}

    @app.post("/v1/organizations/{org_id}/provisioning/targets", status_code=201)
    def create_target(
        org_id: str, payload: TargetCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        key = require_idempotency(idempotency_key)
        if payload.provider == "aws":
            if not configured.platform_principal_arn:
                raise HTTPException(status_code=503, detail="PROVISIONING_PLATFORM_PRINCIPAL_ARN is not configured; AWS target registration is disabled")
        elif payload.provider == "azure":
            if not configured.azure_enabled:
                raise HTTPException(status_code=503, detail="PROVISIONING_AZURE_ENABLED is false or Azure workload identity is not configured")
            if not configured.azure_managing_tenant_id:
                raise HTTPException(status_code=503, detail="AZURE_TENANT_ID (the BYOC managing tenant) is not configured")
            if configured.azure_auth_mode == "workload_identity" and (not configured.azure_client_id or not configured.azure_federated_token_file or not configured.azure_state_federated_token_file):
                raise HTTPException(status_code=503, detail="Azure managing-tenant and state workload identities are not configured")
            if configured.azure_auth_mode == "workload_identity" and not payload.state_client_id:
                raise HTTPException(status_code=422, detail="Azure workload identity mode requires a customer state identity client ID")
        elif payload.provider == "gcp":
            if not configured.gcp_enabled:
                raise HTTPException(status_code=503, detail="PROVISIONING_GCP_ENABLED is false or GCP workload identity is not configured")
            if not configured.gcp_credentials_file:
                raise HTTPException(status_code=503, detail="GOOGLE_APPLICATION_CREDENTIALS is not configured")
        fingerprint = request_fingerprint(payload.model_dump())
        replay = db.scalar(select(CloudTarget).where(
            CloudTarget.organization_id == org_id,
            CloudTarget.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different target")
            external_id = get_cipher().decrypt(replay.external_id_ciphertext).decode("utf-8") if replay.provider == "aws" and replay.external_id_ciphertext else None
            return _target_payload(replay, external_id)
        existing = db.scalar(select(CloudTarget).where(
            CloudTarget.organization_id == org_id, CloudTarget.name == payload.name,
        ))
        if existing:
            raise HTTPException(status_code=409, detail="A target with this name already exists in the organization")
        state_prefix = payload.state_key_prefix.strip("/")
        if not state_prefix:
            raise HTTPException(status_code=422, detail="state_key_prefix must contain at least one path segment")
        external_id = ("byoc-prov-" + secrets.token_urlsafe(32)) if payload.provider == "aws" else ""
        row = CloudTarget(
            id=f"ptgt_{uuid.uuid4().hex}", organization_id=org_id, name=payload.name,
            provider=payload.provider, account_id=payload.account_id, region=payload.region,
            role_arn=payload.role_arn or "", external_id_ciphertext=get_cipher().encrypt(external_id.encode()) if external_id else "",
            state_bucket=payload.state_bucket, state_key_prefix=state_prefix,
            tenant_id=payload.tenant_id, resource_group_name=payload.resource_group_name,
            state_resource_group=payload.state_resource_group, state_container=payload.state_container,
            state_tenant_id=payload.state_tenant_id, state_subscription_id=payload.state_subscription_id or (payload.account_id if payload.provider == "azure" else None), state_client_id=payload.state_client_id,
            gcp_service_account_email=payload.gcp_service_account_email,
            gcp_state_project_id=payload.gcp_state_project_id or (payload.account_id if payload.provider == "gcp" else None),
            gcp_state_service_account_email=payload.gcp_state_service_account_email,
            idempotency_key=key, request_fingerprint=fingerprint,
            status="pending_authorization", config_revision=1, created_by_sub=user["sub"],
            created_at=utc_now(), updated_at=utc_now(),
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="A target with this name already exists in the organization")
        db.refresh(row)
        note = (
            "AWS target created; configure the IAM trust relationship with the returned ExternalId." if row.provider == "aws"
            else "Azure target created; verify Azure Lighthouse delegation and direct Blob state-container access." if row.provider == "azure"
            else "GCP target created; verify Workload Identity Federation impersonation and the separate GCS state service account."
        )
        _audit(db, org_id, user["sub"], "provisioning.target_created", note, row.id)
        db.commit()
        return _target_payload(row, external_id or None)

    @app.get("/v1/organizations/{org_id}/provisioning/targets")
    def list_targets(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user)
        rows = db.scalars(select(CloudTarget).where(CloudTarget.organization_id == org_id).order_by(CloudTarget.created_at.desc())).all()
        return {"items": [_target_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/provisioning/targets/{target_id}/verify", status_code=202)
    def verify_target(
        org_id: str, target_id: str,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        key = require_idempotency(idempotency_key)
        target = db.scalar(select(CloudTarget).where(CloudTarget.id == target_id, CloudTarget.organization_id == org_id))
        if target is None:
            raise HTTPException(status_code=404, detail="Provisioning target not found")
        fingerprint = request_fingerprint({"kind": "verify_target", "target_id": target.id, "revision": target.config_revision})
        replay = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == org_id,
            ProvisioningJob.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different provisioning request")
            return {"target": _target_payload(target), "job": _job_payload(replay, True)}
        if target.status == "verified":
            return {"target": _target_payload(target), "job": None, "reused": True}
        if target.status == "verification_pending":
            raise HTTPException(status_code=409, detail="Target verification is already queued")
        job, reused = create_job(db, org_id=org_id, actor=user["sub"], kind="verify_target", key=key, fingerprint=fingerprint, target_id=target.id)
        if not reused:
            target.status = "verification_pending"
            target.updated_at = utc_now()
            db.commit()
        return {"target": _target_payload(target), "job": _job_payload(job, reused)}

    @app.post("/v1/organizations/{org_id}/provisioning/stacks", status_code=201)
    def create_stack(
        org_id: str, payload: StackCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        key = require_idempotency(idempotency_key)
        target = db.scalar(select(CloudTarget).where(CloudTarget.id == payload.target_id, CloudTarget.organization_id == org_id))
        if target is None:
            raise HTTPException(status_code=404, detail="Provisioning target not found")
        if target.status != "verified":
            raise HTTPException(status_code=409, detail="A verified cloud target is required before creating a stack")
        template_spec = TEMPLATES.get(payload.template_key)
        if template_spec is None or template_spec["provider"] != target.provider:
            raise HTTPException(status_code=422, detail="The selected Terraform template does not belong to this target provider")
        try:
            inputs = validate_template_inputs(payload.template_key, payload.inputs)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{1,118}[A-Za-z0-9]", payload.name):
            raise HTTPException(status_code=422, detail="Stack name must be 2–120 safe letters, numbers, spaces, dots, underscores or hyphens")
        fingerprint = request_fingerprint({**payload.model_dump(), "inputs": inputs})
        replay = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.organization_id == org_id,
            ProvisioningStack.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different stack")
            return _stack_payload(replay)
        existing = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.organization_id == org_id, ProvisioningStack.name == payload.name,
        ))
        if existing:
            raise HTTPException(status_code=409, detail="A stack with this name already exists in the organization")
        stack_id = f"pstk_{uuid.uuid4().hex}"
        state_filename = "default.tfstate" if target.provider == "gcp" else "terraform.tfstate"
        state_key = f"{target.state_key_prefix}/{hashlib.sha256(org_id.encode()).hexdigest()[:16]}/{stack_id}/{state_filename}"
        config_hash = request_fingerprint({
            "target_id": target.id, "target_revision": target.config_revision,
            "template_key": payload.template_key, "template_version": TEMPLATES[payload.template_key]["version"],
            "inputs": inputs,
        })
        row = ProvisioningStack(
            id=stack_id, organization_id=org_id, target_id=target.id, name=payload.name,
            template_key=payload.template_key, template_version=TEMPLATES[payload.template_key]["version"],
            inputs_json=inputs, state_key=state_key, idempotency_key=key,
            request_fingerprint=fingerprint, config_hash=config_hash,
            status="draft", created_by_sub=user["sub"], created_at=utc_now(), updated_at=utc_now(),
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="Stack name already exists")
        db.refresh(row)
        _audit(db, org_id, user["sub"], "provisioning.stack_created", f"Stack created from approved template {row.template_key}", row.id)
        db.commit()
        return _stack_payload(row)

    @app.get("/v1/organizations/{org_id}/provisioning/stacks")
    def list_stacks(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user)
        _expire_old_plans(db, org_id)
        rows = db.scalars(select(ProvisioningStack).where(ProvisioningStack.organization_id == org_id).order_by(ProvisioningStack.created_at.desc())).all()
        return {"items": [_stack_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/provisioning/stacks/{stack_id}")
    def get_stack(org_id: str, stack_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user)
        _expire_old_plans(db, org_id)
        row = db.scalar(select(ProvisioningStack).where(ProvisioningStack.id == stack_id, ProvisioningStack.organization_id == org_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        plans = db.scalars(select(ProvisioningPlan).where(
            ProvisioningPlan.organization_id == org_id, ProvisioningPlan.stack_id == stack_id,
        ).order_by(ProvisioningPlan.created_at.desc()).limit(10)).all()
        reviews = db.scalars(select(ProvisioningPlanCostReview).where(
            ProvisioningPlanCostReview.organization_id == org_id,
            ProvisioningPlanCostReview.plan_id.in_([plan.id for plan in plans] or ["__none__"]),
        )).all()
        review_by_plan = {review.plan_id: review for review in reviews}
        return {"stack": _stack_payload(row), "plans": [{**_plan_payload(plan), "cost_review": _cost_review_payload(review_by_plan.get(plan.id))} for plan in plans]}

    @app.post("/v1/organizations/{org_id}/provisioning/stacks/{stack_id}/plan", status_code=202)
    def request_plan(
        org_id: str, stack_id: str,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        key = require_idempotency(idempotency_key)
        stack = db.scalar(select(ProvisioningStack).where(ProvisioningStack.id == stack_id, ProvisioningStack.organization_id == org_id))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.get(CloudTarget, stack.target_id)
        if target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="AWS target must be verified before planning")
        fingerprint = request_fingerprint({"kind": "plan", "stack_id": stack.id, "config_hash": stack.config_hash})
        replay = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == org_id,
            ProvisioningJob.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different provisioning request")
            return {"stack": _stack_payload(stack), "job": _job_payload(replay, True)}
        if stack.status in {"planning", "applying", "deployed", "reconciliation_required"}:
            raise HTTPException(status_code=409, detail="A plan is already queued/running or apply has started for this stack")
        job, reused = create_job(db, org_id=org_id, actor=user["sub"], kind="plan", key=key, fingerprint=fingerprint, target_id=target.id, stack_id=stack.id)
        if not reused:
            stack.status = "planning"
            stack.updated_at = utc_now()
            db.commit()
            _audit(db, org_id, user["sub"], "provisioning.plan_requested", "Create-only Terraform plan requested", stack.id)
            db.commit()
        return {"stack": _stack_payload(stack), "job": _job_payload(job, reused)}

    @app.get("/v1/organizations/{org_id}/provisioning/jobs/{job_id}")
    def get_job(org_id: str, job_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user)
        row = db.scalar(select(ProvisioningJob).where(ProvisioningJob.id == job_id, ProvisioningJob.organization_id == org_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Provisioning job not found")
        return _job_payload(row)

    @app.post("/v1/organizations/{org_id}/provisioning/plans/{plan_id}/cost-review")
    def review_plan_cost(
        org_id: str, plan_id: str, payload: PlanCostReview,
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, approve=True)
        if not payload.confirm_customer_estimate:
            raise HTTPException(status_code=400, detail="Confirm that this is a customer-declared planning estimate, not a cloud-provider quote")
        _expire_old_plans(db, org_id)
        plan = db.scalar(select(ProvisioningPlan).where(
            ProvisioningPlan.id == plan_id, ProvisioningPlan.organization_id == org_id,
        ))
        if plan is None:
            raise HTTPException(status_code=404, detail="Provisioning plan not found")
        now = utc_now()
        if plan.status != "planned" or as_utc(plan.expires_at) <= now:
            raise HTTPException(status_code=409, detail="Only an unexpired pending plan can receive a cost review")
        if not hmac.compare_digest(plan.plan_sha256, payload.plan_sha256):
            raise HTTPException(status_code=409, detail="Plan SHA-256 does not match the exact saved Terraform plan")
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == plan.stack_id, ProvisioningStack.organization_id == org_id,
        ))
        target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == plan.target_id, CloudTarget.organization_id == org_id,
        ))
        if stack is None or target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="Stack or verified cloud target is no longer available")
        expected_binding = hashlib.sha256((
            f"{org_id}|{target.id}|{target.account_id}|{target.config_revision}|{stack.config_hash}|{plan.plan_sha256}"
        ).encode()).hexdigest()
        if not hmac.compare_digest(plan.binding_hash, expected_binding):
            raise HTTPException(status_code=409, detail="Plan is stale because its target or stack configuration changed")
        estimate = format(payload.monthly_cost_delta.quantize(Decimal("0.0001")), "f")
        fingerprint = request_fingerprint({
            "org_id": org_id, "plan_id": plan.id, "plan_sha256": plan.plan_sha256,
            "binding_hash": plan.binding_hash, "monthly_cost_delta": estimate,
            "currency": payload.currency, "rationale": payload.rationale,
        })
        existing = db.scalar(select(ProvisioningPlanCostReview).where(
            ProvisioningPlanCostReview.organization_id == org_id,
            ProvisioningPlanCostReview.plan_id == plan.id,
        ))
        if existing is not None:
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="This plan already has an immutable cost review. Generate a new Terraform plan to submit a different estimate.")
            blocking = existing.impact_status == "over_budget" and configured.block_over_budget_changes
            return {"review": _cost_review_payload(existing), "can_approve": not blocking, "reused": True}
        impact = finops_cost_impact(org_id, target.provider, target.account_id, target.region, payload.currency, estimate)
        status = impact.get("status")
        if status not in {"within_budget", "over_budget", "no_budget_configured"}:
            raise HTTPException(status_code=502, detail="FinOps preflight returned an unsupported budget status")
        snapshot = {
            "status": status, "as_of": impact.get("as_of"),
            "budgets": impact.get("budgets", []), "message": str(impact.get("message", ""))[:1000],
            "estimate_source": "customer_declared",
            "disclaimer": "Planning estimate supplied by the customer; not a cloud-provider quote or guaranteed bill.",
        }
        canonical = json.dumps({
            "organization_id": org_id, "plan_id": plan.id, "plan_sha256": plan.plan_sha256,
            "binding_hash": plan.binding_hash, "reviewer_sub": user["sub"],
            "provider": target.provider, "currency": payload.currency,
            "monthly_cost_delta": estimate, "rationale": payload.rationale,
            "budget_snapshot": snapshot,
        }, sort_keys=True, separators=(",", ":"))
        review = ProvisioningPlanCostReview(
            id=f"pcr_{uuid.uuid4().hex}", organization_id=org_id, plan_id=plan.id,
            reviewer_sub=user["sub"], plan_sha256=plan.plan_sha256, binding_hash=plan.binding_hash,
            provider=target.provider, currency=payload.currency, monthly_cost_delta=payload.monthly_cost_delta,
            rationale=payload.rationale, impact_status=status, budget_snapshot_json=snapshot,
            request_fingerprint=fingerprint, review_sha256=hashlib.sha256(canonical.encode()).hexdigest(),
            created_at=now,
        )
        db.add(review)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            concurrent = db.scalar(select(ProvisioningPlanCostReview).where(
                ProvisioningPlanCostReview.organization_id == org_id,
                ProvisioningPlanCostReview.plan_id == plan.id,
            ))
            if concurrent is not None and hmac.compare_digest(concurrent.request_fingerprint, fingerprint):
                blocking = concurrent.impact_status == "over_budget" and configured.block_over_budget_changes
                return {"review": _cost_review_payload(concurrent), "can_approve": not blocking, "reused": True}
            raise HTTPException(status_code=409, detail="A conflicting cost review already exists for this exact plan")
        blocking = status == "over_budget" and configured.block_over_budget_changes
        _audit(db, org_id, user["sub"], "provisioning.plan_cost_reviewed",
               "Customer-declared monthly cost estimate compared with matching FinOps budgets",
               plan.id, {"review_id": review.id, "plan_sha256": plan.plan_sha256,
                         "review_sha256": review.review_sha256, "provider": target.provider,
                         "currency": payload.currency, "monthly_cost_delta": estimate,
                         "impact_status": status, "blocking": blocking})
        db.commit()
        db.refresh(review)
        return {"review": _cost_review_payload(review), "can_approve": not blocking, "reused": False}

    @app.get("/v1/organizations/{org_id}/provisioning/plans/{plan_id}/cost-review")
    def get_plan_cost_review(
        org_id: str, plan_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user)
        review = db.scalar(select(ProvisioningPlanCostReview).where(
            ProvisioningPlanCostReview.organization_id == org_id,
            ProvisioningPlanCostReview.plan_id == plan_id,
        ))
        return {"review": _cost_review_payload(review)}

    @app.post("/v1/organizations/{org_id}/provisioning/plans/{plan_id}/approve")
    def approve_plan(
        org_id: str, plan_id: str, payload: PlanApprove,
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        role = require_access(org_id, user, mutate=True, approve=True)
        _expire_old_plans(db, org_id)
        plan = db.scalar(select(ProvisioningPlan).where(ProvisioningPlan.id == plan_id, ProvisioningPlan.organization_id == org_id))
        if plan is None:
            raise HTTPException(status_code=404, detail="Provisioning plan not found")
        now = utc_now()
        if plan.status != "planned" or as_utc(plan.expires_at) <= now:
            raise HTTPException(status_code=409, detail="Only an unexpired, pending plan can be approved")
        if not hmac.compare_digest(plan.plan_sha256, payload.plan_sha256):
            raise HTTPException(status_code=409, detail="Plan SHA-256 does not match the exact saved Terraform plan")
        if not payload.confirm_resource_actions:
            raise HTTPException(status_code=400, detail="confirm_resource_actions must be true after reviewing the change summary")
        cost_review = db.scalar(select(ProvisioningPlanCostReview).where(
            ProvisioningPlanCostReview.organization_id == org_id,
            ProvisioningPlanCostReview.plan_id == plan.id,
        ))
        if cost_review is None:
            raise HTTPException(status_code=409, detail="Complete the FinOps cost-impact review before approving this plan")
        if (not hmac.compare_digest(cost_review.plan_sha256, plan.plan_sha256)
                or not hmac.compare_digest(cost_review.binding_hash, plan.binding_hash)):
            raise HTTPException(status_code=409, detail="FinOps cost review is bound to a different plan or configuration")
        if cost_review.impact_status == "over_budget" and configured.block_over_budget_changes:
            raise HTTPException(status_code=409, detail="The reviewed change exceeds a matching active FinOps budget. Generate a new plan after addressing the budget impact.")
        review_target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == plan.target_id, CloudTarget.organization_id == org_id,
        ))
        if review_target is None or review_target.status != "verified":
            raise HTTPException(status_code=409, detail="The reviewed cloud target is no longer verified")
        latest_impact = finops_cost_impact(
            org_id, review_target.provider, review_target.account_id, review_target.region,
            cost_review.currency, format(cost_review.monthly_cost_delta, "f"),
        )
        if latest_impact.get("status") == "over_budget" and configured.block_over_budget_changes:
            raise HTTPException(status_code=409, detail="Current FinOps data now predicts a budget breach; approval is blocked. Create a fresh plan after resolving the cost impact.")
        if plan.summary_json.get("blocked_addresses") or not plan.summary_json.get("applyable"):
            raise HTTPException(status_code=409, detail="Only create-only plans with at least one resource creation may be approved")
        stack = db.get(ProvisioningStack, plan.stack_id)
        target = db.get(CloudTarget, plan.target_id)
        if stack is None or target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="Stack or verified AWS target is no longer available")
        expected = hashlib.sha256((
            f"{org_id}|{target.id}|{target.account_id}|{target.config_revision}|{stack.config_hash}|{plan.plan_sha256}"
        ).encode()).hexdigest()
        if not hmac.compare_digest(plan.binding_hash, expected):
            raise HTTPException(status_code=409, detail="Plan is stale because its target or stack configuration changed")
        plan.status = "approved"
        plan.approved_by_sub = user["sub"]
        plan.approved_at = now
        _audit(db, org_id, user["sub"], "provisioning.plan_approved", "Owner/admin approved the exact saved plan SHA-256 after FinOps review", plan.id, {"plan_sha256": plan.plan_sha256, "role": role, "cost_review_id": cost_review.id, "cost_review_sha256": cost_review.review_sha256})
        db.commit()
        return {"plan": _plan_payload(plan), "approval_binding": "exact_plan_sha256_and_target_config"}

    @app.post("/v1/organizations/{org_id}/provisioning/plans/{plan_id}/apply", status_code=202)
    def apply_plan(
        org_id: str, plan_id: str,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, approve=True)
        key = require_idempotency(idempotency_key)
        _expire_old_plans(db, org_id)
        plan = db.scalar(select(ProvisioningPlan).where(ProvisioningPlan.id == plan_id, ProvisioningPlan.organization_id == org_id))
        if plan is None:
            raise HTTPException(status_code=404, detail="Provisioning plan not found")
        cost_review = db.scalar(select(ProvisioningPlanCostReview).where(
            ProvisioningPlanCostReview.organization_id == org_id,
            ProvisioningPlanCostReview.plan_id == plan.id,
        ))
        if cost_review is None or not hmac.compare_digest(cost_review.plan_sha256, plan.plan_sha256) or not hmac.compare_digest(cost_review.binding_hash, plan.binding_hash):
            raise HTTPException(status_code=409, detail="A matching FinOps cost review is required before applying this plan")
        if cost_review.impact_status == "over_budget" and configured.block_over_budget_changes:
            raise HTTPException(status_code=409, detail="Apply is blocked because the reviewed monthly cost estimate exceeds an active FinOps budget")
        fingerprint = request_fingerprint({"kind": "apply", "plan_id": plan.id, "plan_sha256": plan.plan_sha256, "binding_hash": plan.binding_hash, "cost_review_sha256": cost_review.review_sha256})
        replay = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == org_id,
            ProvisioningJob.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different provisioning request")
            return {"job": _job_payload(replay, True), "plan": _plan_payload(plan)}
        if plan.status != "approved" or as_utc(plan.expires_at) <= utc_now():
            raise HTTPException(status_code=409, detail="Only an unexpired owner/admin-approved plan can be applied")
        stack = db.get(ProvisioningStack, plan.stack_id)
        target = db.get(CloudTarget, plan.target_id)
        if stack is None or target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="Stack or AWS target is no longer available")
        expected = hashlib.sha256((
            f"{org_id}|{target.id}|{target.account_id}|{target.config_revision}|{stack.config_hash}|{plan.plan_sha256}"
        ).encode()).hexdigest()
        if not hmac.compare_digest(plan.binding_hash, expected):
            raise HTTPException(status_code=409, detail="Plan became stale; create a new plan and request approval again")
        job, reused = create_job(db, org_id=org_id, actor=user["sub"], kind="apply", key=key, fingerprint=fingerprint,
                                 target_id=target.id, stack_id=stack.id, plan_id=plan.id)
        if not reused:
            _audit(db, org_id, user["sub"], "provisioning.apply_requested", "Owner/admin requested apply of the approved exact saved plan", plan.id)
            db.commit()
        return {"job": _job_payload(job, reused), "plan": _plan_payload(plan)}

    @app.post("/v1/organizations/{org_id}/provisioning/stacks/{stack_id}/exports", status_code=201)
    def create_source_export(
        org_id: str, stack_id: str,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        key = require_idempotency(idempotency_key)
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == stack_id, ProvisioningStack.organization_id == org_id,
        ))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.get(CloudTarget, stack.target_id)
        if target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="A verified cloud target is required to export this stack")
        if target.provider != "aws":
            raise HTTPException(status_code=409, detail="Azure source-export and GitHub PR generation are not enabled in v0.15.0; use managed hash-bound apply")
        fingerprint = request_fingerprint({"mode": "source_export", "stack_id": stack.id, "config_hash": stack.config_hash, "template_version": stack.template_version})
        delivery, callback_token, reused = create_delivery_row(
            db, org_id=org_id, stack=stack, actor=user["sub"], mode="source_export",
            key=key, fingerprint=fingerprint, initial_status="source_exported",
        )
        package, _files = package_for_delivery(db, delivery)
        if not reused:
            _audit(db, org_id, user["sub"], "provisioning.source_export_created", "Customer-controlled Terraform source package generated", delivery.id, {"stack_id": stack.id, "package_sha256": delivery.package_sha256})
            db.commit()
        return {
            "delivery": _delivery_payload(delivery),
            "download_url": f"/v1/organizations/{org_id}/provisioning/deliveries/{delivery.id}/download",
            "callback_token": callback_token,
            "callback_setup": {
                "github_secret": f"BYOC_STATUS_TOKEN_{delivery.id.upper()}",
                "github_variables": ["BYOC_STATUS_URL"],
                "note": "The callback token is shown here for setup. Store it as a GitHub Actions secret; do not commit it.",
            },
            "package_bytes": len(package),
            "reused": reused,
        }

    @app.get("/v1/organizations/{org_id}/provisioning/deliveries")
    def list_deliveries(
        org_id: str, limit: int = Query(default=50, ge=1, le=200),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user)
        rows = db.scalars(select(ProvisioningDelivery).where(
            ProvisioningDelivery.organization_id == org_id,
        ).order_by(ProvisioningDelivery.created_at.desc()).limit(limit)).all()
        return {"items": [_delivery_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/provisioning/deliveries/{delivery_id}/download")
    def download_source_export(
        org_id: str, delivery_id: str,
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user)
        row = db.scalar(select(ProvisioningDelivery).where(
            ProvisioningDelivery.id == delivery_id,
            ProvisioningDelivery.organization_id == org_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="Provisioning delivery not found")
        if row.mode != "source_export":
            raise HTTPException(status_code=409, detail="Only source-export deliveries have a downloadable ZIP")
        package, _files = package_for_delivery(db, row)
        headers = {
            "Content-Disposition": f'attachment; filename="byoc-source-export-{row.stack_id}.zip"',
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
            "X-BYOC-Package-SHA256": row.package_sha256,
        }
        return StreamingResponse(BytesIO(package), media_type="application/zip", headers=headers)

    @app.post("/v1/organizations/{org_id}/provisioning/stacks/{stack_id}/github-pull-request", status_code=201)
    def create_github_provisioning_pr(
        org_id: str, stack_id: str, payload: GitHubPullRequestCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True)
        require_github_feature(org_id)
        key = require_idempotency(idempotency_key)
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == stack_id, ProvisioningStack.organization_id == org_id,
        ))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.get(CloudTarget, stack.target_id)
        if target is None or target.status != "verified":
            raise HTTPException(status_code=409, detail="A verified cloud target is required for customer Git delivery")
        if target.provider != "aws":
            raise HTTPException(status_code=409, detail="Azure customer source export and GitHub Actions delivery are not enabled in v0.15.0; use managed Azure execution")
        fingerprint = request_fingerprint({
            "mode": "github_pr", "stack_id": stack.id, "repository_id": payload.repository_id,
            "base_branch": payload.base_branch, "config_hash": stack.config_hash,
            "template_version": stack.template_version,
        })
        delivery, callback_token, reused = create_delivery_row(
            db, org_id=org_id, stack=stack, actor=user["sub"], mode="github_pr",
            key=key, fingerprint=fingerprint, initial_status="github_pr_pending",
        )
        # Keep the branch stable for idempotent retries. The GitHub integration endpoint
        # recognizes an already-created branch/PR for this delivery and returns it.
        if delivery.status == "github_pr_opened" and delivery.pull_request_url:
            return {
                "delivery": _delivery_payload(delivery),
                "callback_token": callback_token,
                "reused": True,
                "callback_setup": {"github_secret": f"BYOC_STATUS_TOKEN_{delivery.id.upper()}", "github_variables": ["BYOC_STATUS_URL"]},
            }
        package, files = package_for_delivery(db, delivery)
        try:
            metadata_response = httpx.get(
                f"{configured.github_integration_url}/v1/internal/organizations/{org_id}/repositories/{payload.repository_id}",
                headers={"X-Internal-Service-Key": configured.internal_service_key}, timeout=10.0,
            )
            if metadata_response.status_code != 200:
                raise HTTPException(status_code=409, detail="Selected GitHub repository is not connected or available")
            repository = metadata_response.json()
            if not repository.get("selected") or not repository.get("available") or repository.get("installation_status") != "connected":
                raise HTTPException(status_code=409, detail="Select and connect this GitHub repository before creating a provisioning PR")
            base_branch = payload.base_branch or repository.get("default_branch")
            if not isinstance(base_branch, str) or base_branch != repository.get("default_branch"):
                raise HTTPException(status_code=422, detail="base_branch must match the connected repository's default branch")
            branch_name = f"byoc/provisioning/{stack.id}/{delivery.id}"
            pr_files = [{"path": path, "content": content} for path, content in sorted(files.items())]
            pr_body = (
                f"This pull request adds the customer-controlled Terraform source export for BYOC stack `{stack.name}`.\n\n"
                f"- Stack: `{stack.id}`\n- Template: `{stack.template_key}` v{stack.template_version}\n"
                f"- Package SHA-256: `{delivery.package_sha256}`\n- Target AWS account: `{target.account_id}` / `{target.region}`\n\n"
                "No cloud resource is changed by opening this pull request. Review the Terraform files, generated plan, IAM OIDC configuration and protected `production` Environment before dispatching the apply workflow."
            )
            publish_response = httpx.post(
                f"{configured.github_integration_url}/v1/internal/organizations/{org_id}/repositories/{payload.repository_id}/provisioning-pr",
                headers={"X-Internal-Service-Key": configured.internal_service_key},
                json={
                    "repository_id": payload.repository_id,
                    "base_branch": base_branch,
                    "branch_name": branch_name,
                    "title": f"BYOC infrastructure: {stack.name}",
                    "body": pr_body,
                    "files": pr_files,
                },
                timeout=45.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            delivery.status = "github_pr_failed"
            delivery.status_detail = "GitHub integration service is temporarily unavailable"
            delivery.updated_at = utc_now()
            db.commit()
            raise HTTPException(status_code=503, detail="GitHub integration service is temporarily unavailable") from exc
        if publish_response.status_code not in {200, 201}:
            try:
                detail = publish_response.json().get("detail", "GitHub pull request creation failed")
            except Exception:
                detail = "GitHub pull request creation failed"
            delivery.status = "github_pr_failed"
            delivery.status_detail = safe_error(str(detail))
            delivery.updated_at = utc_now()
            db.commit()
            raise HTTPException(status_code=publish_response.status_code, detail=delivery.status_detail)
        published = publish_response.json()
        delivery.status = "github_pr_opened"
        delivery.status_detail = "Customer-controlled Terraform source pull request created"
        delivery.repository_id = payload.repository_id
        delivery.repository_full_name = published.get("repository_full_name") or repository.get("full_name")
        delivery.branch_name = published.get("branch_name")
        delivery.pull_request_url = published.get("pull_request_url")
        delivery.commit_sha = published.get("commit_sha")
        delivery.updated_at = utc_now()
        _audit(db, org_id, user["sub"], "provisioning.github_pr_created", "Customer-controlled Terraform source pull request created", delivery.id, {"repository_full_name": delivery.repository_full_name, "pull_request_url": delivery.pull_request_url, "package_sha256": delivery.package_sha256})
        db.commit()
        return {
            "delivery": _delivery_payload(delivery),
            "callback_token": callback_token,
            "callback_setup": {
                "github_secret": f"BYOC_STATUS_TOKEN_{delivery.id.upper()}",
                "github_variables": ["BYOC_STATUS_URL"],
                "note": "The callback token is shown here for setup. Store it as a GitHub Actions secret; do not commit it.",
            },
            "reused": reused,
        }

    @app.post("/v1/customer-deliveries/{delivery_id}/status")
    def customer_delivery_status(
        delivery_id: str,
        payload: CustomerDeliveryStatus,
        authorization: str = Header(default=""),
        db: Session = Depends(get_db),
    ):
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Customer delivery bearer token is required")
        supplied = authorization[7:].strip()
        if not supplied or len(supplied) > 256:
            raise HTTPException(status_code=401, detail="Customer delivery bearer token is invalid")
        row = db.get(ProvisioningDelivery, delivery_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Provisioning delivery not found")
        supplied_hash = hash_lease(supplied, configured.external_id_secret)
        if not hmac.compare_digest(supplied_hash, row.callback_token_hash):
            raise HTTPException(status_code=401, detail="Customer delivery bearer token is invalid")
        try:
            existing_run = int(row.latest_run_id) if row.latest_run_id and row.latest_run_id.isdigit() else -1
            incoming_run = int(payload.run_id) if payload.run_id.isdigit() else -1
        except ValueError:
            existing_run, incoming_run = -1, -1
        if incoming_run < 0:
            raise HTTPException(status_code=422, detail="Customer CI run ID must be numeric")
        if existing_run >= 0:
            if incoming_run < existing_run or (incoming_run == existing_run and payload.run_attempt < row.latest_run_attempt):
                raise HTTPException(status_code=409, detail="A newer customer CI run has already updated this delivery")
            if incoming_run == existing_run and payload.run_attempt == row.latest_run_attempt:
                terminal = {"ci_succeeded", "ci_failed", "ci_cancelled"}
                incoming_status = f"ci_{payload.status}"
                if row.status in terminal:
                    if row.status != incoming_status:
                        raise HTTPException(status_code=409, detail="A completed customer CI run cannot change its terminal result")
                    return {"delivery": _delivery_payload(row), "replayed": True}
        row.status = f"ci_{payload.status}"
        row.status_detail = safe_error(payload.summary, 1000)
        row.latest_run_id = payload.run_id
        row.latest_run_attempt = payload.run_attempt
        row.latest_run_url = payload.run_url
        if payload.commit_sha:
            row.commit_sha = payload.commit_sha.lower()
        row.updated_at = utc_now()
        append_audit_event(db, ProvisioningAuditEvent(
            id=f"paud_{uuid.uuid4().hex}", organization_id=row.organization_id,
            actor_sub=None, actor_type="customer_ci", event_type="provisioning.customer_ci_status",
            resource_id=row.id, summary=f"Customer CI reported {payload.status}"[:1000],
            details_json={"run_id": payload.run_id, "run_attempt": payload.run_attempt, "run_url": payload.run_url, "commit_sha": payload.commit_sha},
            created_at=utc_now(),
        ))
        db.commit()
        return {"delivery": _delivery_payload(row)}

    @app.get("/v1/organizations/{org_id}/governance/policies")
    def get_governance_policy(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="governance")
        row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == org_id))
        policy = normalize_policy(row.policy_json if row else DEFAULT_POLICY)
        return {"organization_id": org_id, "version": row.version if row else 1, "policy": policy, "updated_at": row.updated_at.isoformat() if row else None}

    @app.put("/v1/organizations/{org_id}/governance/policies")
    def put_governance_policy(org_id: str, payload: GovernancePolicyUpdate, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        role = require_access(org_id, user, mutate=True, approve=True, feature="governance")
        try:
            policy = normalize_policy(payload.policy)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        now = utc_now()
        row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == org_id))
        if row is None:
            row = GovernancePolicy(
                id=f"gpol_{uuid.uuid4().hex}", organization_id=org_id, version=1,
                policy_json=policy, updated_by_sub=user["sub"], created_at=now, updated_at=now,
            )
            db.add(row)
        else:
            row.version += 1
            row.policy_json = policy
            row.updated_by_sub = user["sub"]
            row.updated_at = now
        _audit(db, org_id, user["sub"], "governance.policy_updated", "Workspace governance policy updated", row.id, {"version": row.version, "policy": policy, "role": role})
        db.commit()
        db.refresh(row)
        return {"organization_id": org_id, "version": row.version, "policy": normalize_policy(row.policy_json), "updated_at": row.updated_at.isoformat()}

    @app.post("/v1/organizations/{org_id}/governance/drift-scans", status_code=202)
    def request_drift_scan(
        org_id: str, payload: DriftScanCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, feature="governance")
        key = require_idempotency(idempotency_key)
        stack = db.scalar(select(ProvisioningStack).where(ProvisioningStack.id == payload.stack_id, ProvisioningStack.organization_id == org_id))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.get(CloudTarget, stack.target_id)
        if target is None or target.organization_id != org_id or target.status != "verified":
            raise HTTPException(status_code=409, detail="A verified cloud target is required for drift assessment")
        if stack.status not in {"deployed", "reconciliation_required", "plan_ready"}:
            raise HTTPException(status_code=409, detail="Drift assessment requires an existing deployed stack")
        policy_row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == org_id))
        policy_version = policy_row.version if policy_row else 1
        fingerprint = request_fingerprint({"kind": "drift_scan", "stack_id": stack.id, "config_hash": stack.config_hash, "policy_version": policy_version})
        replay = db.scalar(select(ProvisioningJob).where(ProvisioningJob.organization_id == org_id, ProvisioningJob.idempotency_key == key))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different governance request")
            assessment_id = (replay.context_json or {}).get("assessment_id")
            assessment = db.get(DriftAssessment, assessment_id) if assessment_id else None
            return {"job": _job_payload(replay, True), "assessment": _assessment_payload(assessment) if assessment else None}
        assessment = DriftAssessment(
            id=f"drift_{uuid.uuid4().hex}", organization_id=org_id, target_id=target.id,
            stack_id=stack.id, provider=target.provider, status="queued", risk_level="none",
            drift_count=0, summary_json={"read_only": True}, policy_version=policy_version,
            created_by_sub=user["sub"], created_at=utc_now(),
        )
        job, reused = create_job(
            db, org_id=org_id, actor=user["sub"], kind="drift_scan", key=key, fingerprint=fingerprint,
            target_id=target.id, stack_id=stack.id, context_json={"assessment_id": assessment.id},
            related_rows=[assessment],
        )
        if reused:
            existing_assessment_id = (job.context_json or {}).get("assessment_id")
            existing_assessment = db.get(DriftAssessment, existing_assessment_id) if existing_assessment_id else None
            return {"job": _job_payload(job, True), "assessment": _assessment_payload(existing_assessment) if existing_assessment else None}
        _audit(db, org_id, user["sub"], "governance.drift_scan_requested", "Read-only Terraform refresh-only drift assessment queued", assessment.id, {"stack_id": stack.id, "provider": target.provider, "policy_version": policy_version})
        db.commit()
        return {"job": _job_payload(job, False), "assessment": _assessment_payload(assessment), "execution_mode": "terraform_refresh_only_read_only"}

    @app.get("/v1/organizations/{org_id}/governance/assessments")
    def list_drift_assessments(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="governance")
        rows = db.scalars(select(DriftAssessment).where(DriftAssessment.organization_id == org_id).order_by(DriftAssessment.created_at.desc()).limit(limit)).all()
        return {"items": [_assessment_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/governance/assessments/{assessment_id}")
    def get_drift_assessment(org_id: str, assessment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="governance")
        row = db.scalar(select(DriftAssessment).where(DriftAssessment.id == assessment_id, DriftAssessment.organization_id == org_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Drift assessment not found")
        findings = db.scalars(select(GovernanceFinding).where(GovernanceFinding.assessment_id == row.id, GovernanceFinding.organization_id == org_id).order_by(GovernanceFinding.created_at)).all()
        return {"assessment": _assessment_payload(row), "findings": [_finding_payload(item) for item in findings]}

    @app.post("/v1/organizations/{org_id}/governance/findings/{finding_id}/acknowledge")
    def acknowledge_governance_finding(org_id: str, finding_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, mutate=True, feature="governance")
        row = db.scalar(select(GovernanceFinding).where(GovernanceFinding.id == finding_id, GovernanceFinding.organization_id == org_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Governance finding not found")
        if row.status == "open":
            row.status = "acknowledged"
            row.acknowledged_by_sub = user["sub"]
            row.acknowledged_at = utc_now()
            _audit(db, org_id, user["sub"], "governance.finding_acknowledged", "Governance finding acknowledged for follow-up", row.id, {"assessment_id": row.assessment_id, "policy_key": row.policy_key})
            db.commit()
        return {"finding": _finding_payload(row)}

    @app.post("/v1/organizations/{org_id}/governance/remediation-proposals", status_code=201)
    def create_remediation_proposal(
        org_id: str, payload: RemediationProposalCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, feature="governance")
        key = require_idempotency(idempotency_key)
        assessment = db.scalar(select(DriftAssessment).where(DriftAssessment.id == payload.assessment_id, DriftAssessment.organization_id == org_id))
        if assessment is None:
            raise HTTPException(status_code=404, detail="Drift assessment not found")
        if assessment.status != "drift_detected" or assessment.drift_count < 1:
            raise HTTPException(status_code=409, detail="A remediation proposal requires an assessment with detected drift")
        existing = db.scalar(select(RemediationProposal).where(RemediationProposal.organization_id == org_id, RemediationProposal.idempotency_key == key))
        if existing:
            if existing.assessment_id != assessment.id:
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for another remediation proposal")
            return {"proposal": _proposal_payload(existing), "reused": True}
        row = RemediationProposal(
            id=f"rmp_{uuid.uuid4().hex}", organization_id=org_id, assessment_id=assessment.id,
            stack_id=assessment.stack_id, idempotency_key=key, rationale=payload.rationale,
            proposed_action="operator_review_and_replan", status="proposed",
            created_by_sub=user["sub"], created_at=utc_now(),
        )
        db.add(row)
        _audit(db, org_id, user["sub"], "governance.remediation_proposed", "Manual remediation proposal created; no cloud changes were executed", row.id, {"assessment_id": assessment.id, "action": row.proposed_action})
        db.commit()
        return {"proposal": _proposal_payload(row), "reused": False, "execution": "not_executed_requires_operator_review"}

    @app.get("/v1/organizations/{org_id}/governance/remediation-proposals")
    def list_remediation_proposals(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="governance")
        rows = db.scalars(select(RemediationProposal).where(RemediationProposal.organization_id == org_id).order_by(RemediationProposal.created_at.desc()).limit(limit)).all()
        return {"items": [_proposal_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/governance/remediation-proposals/{proposal_id}/decision")
    def decide_remediation_proposal(org_id: str, proposal_id: str, payload: RemediationProposalDecision, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, mutate=True, approve=True, feature="governance")
        row = db.scalar(select(RemediationProposal).where(RemediationProposal.id == proposal_id, RemediationProposal.organization_id == org_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Remediation proposal not found")
        if row.status != "proposed":
            raise HTTPException(status_code=409, detail="Only an open remediation proposal can receive a decision")
        if payload.decision == "accepted":
            policy_row = db.scalar(select(GovernancePolicy).where(GovernancePolicy.organization_id == org_id))
            policy = normalize_policy(policy_row.policy_json if policy_row else DEFAULT_POLICY)
            if policy["require_acknowledgement_for_drift"]:
                open_findings = db.scalar(select(GovernanceFinding.id).where(
                    GovernanceFinding.organization_id == org_id,
                    GovernanceFinding.assessment_id == row.assessment_id,
                    GovernanceFinding.status == "open",
                ).limit(1))
                if open_findings:
                    raise HTTPException(status_code=409, detail="Acknowledge every finding in this assessment before accepting its remediation proposal")
        row.status = payload.decision
        row.closed_by_sub = user["sub"]
        row.closed_at = utc_now()
        _audit(db, org_id, user["sub"], "governance.remediation_decision", f"Remediation proposal {payload.decision}; no automatic cloud change was performed", row.id, {"note": payload.note or ""})
        db.commit()
        return {"proposal": _proposal_payload(row), "execution": "not_executed_requires_separate_approved_workflow"}

    @app.get("/v1/organizations/{org_id}/governance/compliance/rules")
    def list_compliance_rules(org_id: str, user: dict = Depends(get_current_user)):
        require_access(org_id, user, feature="compliance_monitoring")
        return {"version": "0.19.0", "scope": "byoc_managed_stack_metadata_and_terraform_refresh_only_drift", "items": list(RULE_CATALOG)}

    @app.get("/v1/organizations/{org_id}/governance/compliance/monitors")
    def list_compliance_monitors(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="compliance_monitoring")
        rows = db.scalars(select(ComplianceMonitor).where(
            ComplianceMonitor.organization_id == org_id,
        ).order_by(ComplianceMonitor.created_at.desc()).limit(200)).all()
        return {"items": [_compliance_monitor_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/governance/compliance/monitors", status_code=201)
    def upsert_compliance_monitor(
        org_id: str, payload: ComplianceMonitorCreate,
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, approve=True, feature="compliance_monitoring")
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == payload.stack_id,
            ProvisioningStack.organization_id == org_id,
        ))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == stack.target_id,
            CloudTarget.organization_id == org_id,
        ))
        if target is None:
            raise HTTPException(status_code=409, detail="Stack does not have a valid organization-scoped cloud target")
        now = utc_now()
        row = db.scalar(select(ComplianceMonitor).where(
            ComplianceMonitor.organization_id == org_id,
            ComplianceMonitor.stack_id == stack.id,
        ))
        created = row is None
        if row is None:
            row = ComplianceMonitor(
                id=f"cmon_{uuid.uuid4().hex}", organization_id=org_id,
                stack_id=stack.id, interval_minutes=payload.interval_minutes,
                enabled=payload.enabled, next_run_at=now if payload.enabled else None,
                created_by_sub=user["sub"], created_at=now, updated_at=now,
            )
            db.add(row)
        else:
            changed_schedule = row.interval_minutes != payload.interval_minutes or row.enabled != payload.enabled
            row.interval_minutes = payload.interval_minutes
            row.enabled = payload.enabled
            if not payload.enabled:
                row.next_run_at = None
            elif changed_schedule or row.next_run_at is None:
                row.next_run_at = now
            row.updated_at = now
        _audit(db, org_id, user["sub"], "governance.compliance_monitor_saved", "Continuous compliance monitor configured", row.id, {
            "stack_id": stack.id, "interval_minutes": payload.interval_minutes, "enabled": payload.enabled,
        })
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="A compliance monitor for this stack was concurrently created; refresh and retry")
        db.refresh(row)
        return {"monitor": _compliance_monitor_payload(row), "created": created}

    @app.put("/v1/organizations/{org_id}/governance/compliance/monitors/{monitor_id}")
    def update_compliance_monitor(
        org_id: str, monitor_id: str, payload: ComplianceMonitorUpdate,
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, approve=True, feature="compliance_monitoring")
        row = db.scalar(select(ComplianceMonitor).where(
            ComplianceMonitor.id == monitor_id,
            ComplianceMonitor.organization_id == org_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="Compliance monitor not found")
        now = utc_now()
        old_enabled = row.enabled
        old_interval = row.interval_minutes
        if payload.interval_minutes is not None:
            row.interval_minutes = payload.interval_minutes
        if payload.enabled is not None:
            row.enabled = payload.enabled
        if not row.enabled:
            row.next_run_at = None
        elif (not old_enabled) or old_interval != row.interval_minutes or row.next_run_at is None:
            row.next_run_at = now
        row.updated_at = now
        _audit(db, org_id, user["sub"], "governance.compliance_monitor_updated", "Continuous compliance monitor updated", row.id, {
            "interval_minutes": row.interval_minutes, "enabled": row.enabled,
        })
        db.commit()
        db.refresh(row)
        return {"monitor": _compliance_monitor_payload(row)}

    @app.post("/v1/organizations/{org_id}/governance/compliance/assessments", status_code=202)
    def request_compliance_assessment(
        org_id: str, payload: ComplianceAssessmentCreate,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, mutate=True, feature="compliance_monitoring")
        key = require_idempotency(idempotency_key)
        stack = db.scalar(select(ProvisioningStack).where(
            ProvisioningStack.id == payload.stack_id,
            ProvisioningStack.organization_id == org_id,
        ))
        if stack is None:
            raise HTTPException(status_code=404, detail="Provisioning stack not found")
        target = db.scalar(select(CloudTarget).where(
            CloudTarget.id == stack.target_id,
            CloudTarget.organization_id == org_id,
        ))
        if target is None:
            raise HTTPException(status_code=409, detail="Stack does not have a valid organization-scoped cloud target")
        fingerprint = request_fingerprint({"kind": "compliance_scan", "stack_id": stack.id, "config_hash": stack.config_hash})
        replay = db.scalar(select(ProvisioningJob).where(
            ProvisioningJob.organization_id == org_id,
            ProvisioningJob.idempotency_key == key,
        ))
        if replay:
            if not hmac.compare_digest(replay.request_fingerprint, fingerprint):
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different compliance request")
            assessment_id = (replay.context_json or {}).get("assessment_id")
            previous = db.get(ComplianceAssessment, assessment_id) if assessment_id else None
            if previous is None or previous.organization_id != org_id:
                raise HTTPException(status_code=409, detail="The previous compliance request has no matching assessment record")
            return {"job": _job_payload(replay, True), "assessment": _compliance_assessment_payload(previous)}
        assessment = ComplianceAssessment(
            id=f"cpa_{uuid.uuid4().hex}", organization_id=org_id,
            target_id=target.id, stack_id=stack.id, status="queued",
            posture_score=0, risk_level="unknown", passed_count=0,
            warned_count=0, failed_count=0,
            summary_json={"read_only": True, "source": "on_demand"},
            created_by_sub=user["sub"], created_at=utc_now(),
        )
        db.add(assessment)
        job, reused = create_job(
            db, org_id=org_id, actor=user["sub"], kind="compliance_scan",
            key=key, fingerprint=fingerprint, target_id=target.id, stack_id=stack.id,
            context_json={"assessment_id": assessment.id},
        )
        if reused:
            prior_assessment_id = (job.context_json or {}).get("assessment_id")
            prior_assessment = db.get(ComplianceAssessment, prior_assessment_id) if prior_assessment_id else None
            if prior_assessment is None or prior_assessment.organization_id != org_id:
                raise HTTPException(status_code=409, detail="The existing idempotent job has no matching compliance assessment")
            return {"job": _job_payload(job, True), "assessment": _compliance_assessment_payload(prior_assessment)}
        assessment.job_id = job.id
        db.commit()
        db.refresh(assessment)
        _audit(db, org_id, user["sub"], "governance.compliance_assessment_requested", "Read-only continuous-compliance assessment queued", assessment.id, {"stack_id": stack.id})
        db.commit()
        return {"job": _job_payload(job, reused), "assessment": _compliance_assessment_payload(assessment), "execution_mode": "read_only_refresh_only_and_metadata_checks"}

    @app.get("/v1/organizations/{org_id}/governance/compliance/assessments")
    def list_compliance_assessments(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="compliance_monitoring")
        rows = db.scalars(select(ComplianceAssessment).where(
            ComplianceAssessment.organization_id == org_id,
        ).order_by(ComplianceAssessment.created_at.desc()).limit(limit)).all()
        return {"items": [_compliance_assessment_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/governance/compliance/assessments/{assessment_id}")
    def get_compliance_assessment(org_id: str, assessment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="compliance_monitoring")
        row = db.scalar(select(ComplianceAssessment).where(
            ComplianceAssessment.id == assessment_id,
            ComplianceAssessment.organization_id == org_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="Compliance assessment not found")
        findings = db.scalars(select(ComplianceFinding).where(
            ComplianceFinding.assessment_id == row.id,
            ComplianceFinding.organization_id == org_id,
        ).order_by(ComplianceFinding.created_at)).all()
        return {"assessment": _compliance_assessment_payload(row), "findings": [_compliance_finding_payload(item) for item in findings]}

    @app.post("/v1/organizations/{org_id}/governance/compliance/findings/{finding_id}/acknowledge")
    def acknowledge_compliance_finding(org_id: str, finding_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, mutate=True, feature="compliance_monitoring")
        row = db.scalar(select(ComplianceFinding).where(
            ComplianceFinding.id == finding_id,
            ComplianceFinding.organization_id == org_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="Compliance finding not found")
        if row.status == "open":
            row.status = "acknowledged"
            row.acknowledged_by_sub = user["sub"]
            row.acknowledged_at = utc_now()
            _audit(db, org_id, user["sub"], "governance.compliance_finding_acknowledged", "Compliance finding acknowledged for follow-up", row.id, {"assessment_id": row.assessment_id, "rule_id": row.rule_id})
            db.commit()
        return {"finding": _compliance_finding_payload(row)}

    @app.get("/v1/organizations/{org_id}/governance/compliance/posture")
    def get_compliance_posture(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="compliance_monitoring")
        rows = db.scalars(select(ComplianceAssessment).where(
            ComplianceAssessment.organization_id == org_id,
            ComplianceAssessment.completed_at.is_not(None),
        ).order_by(ComplianceAssessment.created_at.desc()).limit(500)).all()
        latest_by_stack: dict[str, ComplianceAssessment] = {}
        for item in rows:
            latest_by_stack.setdefault(item.stack_id, item)
        latest = list(latest_by_stack.values())
        score = round(sum(item.posture_score for item in latest) / len(latest)) if latest else None
        return {
            "assessed_stack_count": len(latest), "average_posture_score": score,
            "compliant_count": sum(item.status == "compliant" for item in latest),
            "attention_required_count": sum(item.status == "attention_required" for item in latest),
            "non_compliant_count": sum(item.status == "non_compliant" for item in latest),
            "failed_assessment_count": sum(item.status == "failed" for item in rows),
        }

    @app.get("/v1/organizations/{org_id}/provisioning/audit")
    def list_audit(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="audit_logs")
        rows = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == org_id,
        ).order_by(ProvisioningAuditEvent.created_at.desc()).limit(limit)).all()
        return {"items": [{
            "id": row.id, "event_type": row.event_type, "summary": row.summary,
            "actor_sub": row.actor_sub, "actor_type": row.actor_type,
            "resource_id": row.resource_id, "details": row.details_json,
            "created_at": row.created_at.isoformat(),
            "chain_sequence": row.chain_sequence, "previous_hash": row.previous_hash, "event_hash": row.event_hash,
        } for row in rows]}


    @app.get("/v1/organizations/{org_id}/provisioning/audit/integrity")
    def audit_integrity(org_id: str, limit: int = Query(default=10000, ge=1, le=10000), user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
        require_access(org_id, user, feature="audit_logs")
        total = db.scalar(select(text("count(*)")).select_from(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == org_id,
            ProvisioningAuditEvent.chain_sequence.is_not(None),
        )) or 0
        rows_desc = db.scalars(select(ProvisioningAuditEvent).where(
            ProvisioningAuditEvent.organization_id == org_id,
            ProvisioningAuditEvent.chain_sequence.is_not(None),
        ).order_by(ProvisioningAuditEvent.chain_sequence.desc()).limit(limit)).all()
        rows = list(reversed(rows_desc))
        head = db.get(AuditChainHead, org_id)
        result = verify_audit_chain(
            rows, total_count=int(total),
            head_sequence=head.last_sequence if head else 0,
            head_hash=head.last_hash if head else GENESIS_HASH,
        )
        result.update({
            "organization_id": org_id,
            "chain_head_sequence": head.last_sequence if head else 0,
            "chain_head_hash": head.last_hash if head else None,
            "window_limit": limit,
            "legacy_unchained_events": int(db.scalar(select(text("count(*)")).select_from(ProvisioningAuditEvent).where(
                ProvisioningAuditEvent.organization_id == org_id,
                ProvisioningAuditEvent.chain_sequence.is_(None),
            )) or 0),
        })
        return result

    @app.get("/v1/organizations/{org_id}/provisioning/audit/export")
    def export_audit_evidence(
        org_id: str,
        start_at: datetime | None = Query(default=None),
        end_at: datetime | None = Query(default=None),
        limit: int = Query(default=5000, ge=1, le=5000),
        user: dict = Depends(get_current_user), db: Session = Depends(get_db),
    ):
        require_access(org_id, user, approve=True, feature="audit_export")
        if start_at and end_at and as_utc(end_at) <= as_utc(start_at):
            raise HTTPException(status_code=422, detail="end_at must be later than start_at")
        if start_at and end_at and (as_utc(end_at) - as_utc(start_at)).days > 366:
            raise HTTPException(status_code=422, detail="Audit export date range cannot exceed 366 days")
        query = select(ProvisioningAuditEvent).where(ProvisioningAuditEvent.organization_id == org_id)
        if start_at:
            query = query.where(ProvisioningAuditEvent.created_at >= as_utc(start_at))
        if end_at:
            query = query.where(ProvisioningAuditEvent.created_at <= as_utc(end_at))
        rows = db.scalars(query.order_by(
            ProvisioningAuditEvent.chain_sequence.asc().nulls_last(),
            ProvisioningAuditEvent.created_at.asc(), ProvisioningAuditEvent.id.asc(),
        ).limit(limit + 1)).all()
        if len(rows) > limit:
            raise HTTPException(status_code=413, detail=f"Export exceeds the {limit} event limit; narrow the date range")

        event_lines: list[str] = []
        total_bytes = 0
        for row in rows:
            record = {
                "id": row.id, "organization_id": row.organization_id,
                "actor_sub": row.actor_sub, "actor_type": row.actor_type,
                "event_type": row.event_type, "resource_id": row.resource_id,
                "summary": row.summary, "details": row.details_json or {},
                "created_at": as_utc(row.created_at).isoformat(),
                "chain_sequence": row.chain_sequence, "previous_hash": row.previous_hash, "event_hash": row.event_hash,
            }
            line = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
            total_bytes += len(line.encode("utf-8")) + 1
            if total_bytes > 25 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Audit evidence export exceeds 25 MiB; narrow the date range")
            event_lines.append(line)
        events_blob = ("\n".join(event_lines) + ("\n" if event_lines else "")).encode("utf-8")
        manifest = {
            "format": "byoc-audit-evidence-v1",
            "export_event_recorded_after_generation": True,
            "organization_id": org_id,
            "generated_at": utc_now().isoformat(),
            "requested_range": {"start_at": as_utc(start_at).isoformat() if start_at else None, "end_at": as_utc(end_at).isoformat() if end_at else None},
            "event_count": len(rows),
            "events_file": "audit-events.jsonl",
            "events_sha256": hashlib.sha256(events_blob).hexdigest(),
            "integrity_note": "Each event includes its chain metadata when available. Legacy events created before v0.19 may have null chain metadata. Use the audit integrity endpoint to verify the complete per-organization chain; this filtered export is not itself a full-chain verification.",
            "chain_metadata_present_count": sum(row.event_hash is not None for row in rows),
            "legacy_unchained_count": sum(row.event_hash is None for row in rows),
        }
        manifest_blob = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
        sums = (
            f"{hashlib.sha256(events_blob).hexdigest()}  audit-events.jsonl\n"
            f"{hashlib.sha256(manifest_blob).hexdigest()}  manifest.json\n"
        ).encode("ascii")
        archive = BytesIO()
        with zipfile.ZipFile(archive, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            bundle.writestr("audit-events.jsonl", events_blob)
            bundle.writestr("manifest.json", manifest_blob)
            bundle.writestr("SHA256SUMS.txt", sums)
        archive.seek(0)
        safe_org_filename = re.sub(r"[^A-Za-z0-9_-]", "_", org_id)[:64] or "workspace"
        headers = {
            "Content-Disposition": f'attachment; filename="byoc-audit-evidence-{safe_org_filename}.zip"',
            "Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff",
            "X-BYOC-Event-Count": str(len(rows)),
            "X-BYOC-Events-SHA256": hashlib.sha256(events_blob).hexdigest(),
        }
        _audit(db, org_id, user["sub"], "audit.evidence_exported", "Organization audit evidence bundle exported", None, {
            "event_count": len(rows), "events_sha256": manifest["events_sha256"],
            "start_at": manifest["requested_range"]["start_at"], "end_at": manifest["requested_range"]["end_at"],
        })
        db.commit()
        return StreamingResponse(archive, media_type="application/zip", headers=headers)

    return app


app = create_app()
