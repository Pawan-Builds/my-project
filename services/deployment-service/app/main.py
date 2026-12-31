from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta, timezone
from typing import Any, Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from app.config import Settings
from app.db import Deployment, DeploymentEvent, DeploymentReconciliationEvidence, DeploymentTarget, DeploymentTargetEvent, PreviewEnvironment, apply_migrations, build_engine, utc_iso, utc_now
from app.schemas import (
    AgentEnroll, ApprovalInput, DeployResult, DeploymentCreate, HeartbeatInput,
    PlanResult, PreviewCloseInput, ReconciliationResult, RuntimeConfigValidator, TargetCreate,
)
from app.security import (
    hash_agent_token, remote_entitlement_checker, remote_membership_checker,
    remote_pipeline_artifact,
)

MembershipChecker = Callable[[str, str], dict[str, Any] | None]
EntitlementChecker = Callable[[str], dict[str, Any]]
ArtifactChecker = Callable[[str, str], dict[str, Any]]
_agent_bearer = HTTPBearer(auto_error=False)


def _as_utc(value):
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _canonical_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _safe_text(value: str, limit: int = 20000) -> str:
    value = value.replace("\x00", "")
    value = re.sub(r"(?i)(authorization:\s*bearer\s+)[^\s]+", r"\1[REDACTED]", value)
    value = re.sub(r"(?i)(password|token|secret|api[_-]?key)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", value)
    value = re.sub(r"gh[pousr]_[A-Za-z0-9]{20,}", "[REDACTED_GITHUB_TOKEN]", value)
    value = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", value)
    return value[:limit]


def _event(
    db: Session, deployment: Deployment, event_type: str, actor_type: str,
    message: str, *, actor_sub: str | None = None, details: dict[str, Any] | None = None,
) -> None:
    db.add(DeploymentEvent(
        id=f"deve_{uuid.uuid4().hex}", organization_id=deployment.organization_id,
        deployment_id=deployment.id, event_type=event_type, actor_type=actor_type,
        actor_sub=actor_sub, message=_safe_text(message, 1000),
        details_json=details or {}, created_at=utc_now(),
    ))


def create_app(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
    membership_checker: MembershipChecker | None = None,
    entitlement_checker: EntitlementChecker | None = None,
    artifact_checker: ArtifactChecker | None = None,
) -> FastAPI:
    configured = settings or Settings.from_env()
    engine = build_engine(database_url or configured.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def member(org_id: str, subject: str) -> dict[str, Any] | None:
        if membership_checker:
            return membership_checker(org_id, subject)
        return remote_membership_checker(configured, org_id, subject)

    def entitlement(org_id: str) -> dict[str, Any]:
        if entitlement_checker:
            value = entitlement_checker(org_id)
        else:
            value = remote_entitlement_checker(configured, org_id)
        if not value.get("is_active"):
            raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
        features = value.get("features", {})
        if not features.get("managed_execution", False):
            raise HTTPException(status_code=403, detail="Managed deployment is not included in this entitlement")
        return value

    def artifact(org_id: str, run_id: str) -> dict[str, Any]:
        if artifact_checker:
            value = artifact_checker(org_id, run_id)
        else:
            value = remote_pipeline_artifact(configured, org_id, run_id)
        if value.get("status") != "succeeded":
            raise HTTPException(status_code=409, detail="Only successful, real image builds can be deployed")
        image_ref = str(value.get("image_ref") or "")
        image_digest = str(value.get("image_digest") or "")
        if not image_ref or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_digest):
            raise HTTPException(status_code=409, detail="The build does not have a valid immutable image digest")
        if configured.app_env == "production":
            if not re.fullmatch(r"[0-9a-f]{64}", str(value.get("sbom_sha256") or "")):
                raise HTTPException(status_code=409, detail="A verified SBOM is required before production deployment")
            provenance = value.get("provenance")
            if not isinstance(provenance, dict) or provenance.get("schema_version") != "byoc.build-provenance.v1":
                raise HTTPException(status_code=409, detail="Build provenance is required before production deployment")
            provenance_artifact = provenance.get("artifact") if isinstance(provenance.get("artifact"), dict) else {}
            provenance_source = provenance.get("source") if isinstance(provenance.get("source"), dict) else {}
            provenance_sbom = provenance.get("sbom") if isinstance(provenance.get("sbom"), dict) else {}
            if provenance_artifact.get("digest") != image_digest:
                raise HTTPException(status_code=409, detail="Build provenance digest does not match the selected image")
            if provenance_source.get("commit_sha") != value.get("commit_sha") or provenance_source.get("repository") != value.get("repository_full_name"):
                raise HTTPException(status_code=409, detail="Build provenance does not match the source repository and commit")
            if provenance_sbom.get("sha256") != value.get("sbom_sha256"):
                raise HTTPException(status_code=409, detail="Build provenance does not match the stored SBOM hash")
        return {
            "image_ref": image_ref, "image_digest": image_digest,
            "event_type": value.get("event_type"),
            "event_action": value.get("event_action"),
            "pull_request_number": value.get("pull_request_number"),
            "repository_id": value.get("repository_id"),
            "repository_full_name": value.get("repository_full_name"),
            "commit_sha": value.get("commit_sha"),
            "sbom_sha256": value.get("sbom_sha256"),
            "provenance": value.get("provenance") if isinstance(value.get("provenance"), dict) else {},
        }

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        configured.validate()
        apply_migrations(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Deployment Service", version="0.14.0",
        description="Organization-scoped deployment orchestration, approval workflow and customer-side agent protocol.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_local = SessionLocal
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in __import__("os").getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if item.strip()],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="deployment-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def require_access(org_id: str, user: dict, *, mutate: bool = False) -> str:
        record = member(org_id, user["sub"])
        role = record.get("role") if isinstance(record, dict) else None
        if role is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if role not in {"owner", "admin", "developer", "viewer"}:
            raise HTTPException(status_code=403, detail="Organization role is not recognized")
        if mutate and role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="A developer or organization administrator role is required")
        # Deployment targets, status and logs are private paid product data.
        # A read-only API path must not bypass subscription checks.
        entitlement(org_id)
        return role

    def require_target(db: Session, org_id: str, target_id: str) -> DeploymentTarget:
        row = db.get(DeploymentTarget, target_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment target not found")
        return row

    def agent_target(credentials: HTTPAuthorizationCredentials | None = Depends(_agent_bearer), db: Session = Depends(get_session)) -> DeploymentTarget:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Agent authentication is required", headers={"WWW-Authenticate": "Bearer"})
        digest = hash_agent_token(credentials.credentials, configured.agent_token_pepper)
        target = db.scalar(select(DeploymentTarget).where(DeploymentTarget.agent_token_hash == digest))
        if target is None or target.status not in {"connected", "offline"}:
            raise HTTPException(status_code=401, detail="Invalid or revoked agent credential", headers={"WWW-Authenticate": "Bearer"})
        if not hmac.compare_digest(target.agent_token_hash or "", digest):
            raise HTTPException(status_code=401, detail="Invalid agent credential", headers={"WWW-Authenticate": "Bearer"})
        return target

    def active_lease(db: Session, target: DeploymentTarget, deployment_id: str, lease_token: str, phase: str) -> Deployment:
        row = db.get(Deployment, deployment_id)
        if row is None or row.target_id != target.id or row.organization_id != target.organization_id:
            raise HTTPException(status_code=404, detail="Deployment job not found")
        now = utc_now()
        supplied = hash_agent_token(lease_token, configured.agent_token_pepper)
        if row.lease_phase != phase or row.lease_token_hash is None or not hmac.compare_digest(row.lease_token_hash, supplied):
            raise HTTPException(status_code=409, detail="Deployment job lease is invalid or has been superseded")
        if row.lease_expires_at is None or _as_utc(row.lease_expires_at) < now:
            raise HTTPException(status_code=409, detail="Deployment job lease has expired; request a fresh job plan")
        expected_status = {"plan": "planning", "deploy": "deploying", "reconcile": "reconciling"}.get(phase)
        if expected_status is None:
            raise HTTPException(status_code=409, detail="Deployment job lease phase is invalid")
        if row.status != expected_status:
            raise HTTPException(status_code=409, detail="Deployment job is no longer in the expected state")
        return row

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "deployment-service", "version": "0.14.0"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        from sqlalchemy import text as sql_text
        try:
            with engine.connect() as connection:
                connection.execute(sql_text("SELECT 1"))
            if "deployment_reconciliation_evidence" not in __import__("sqlalchemy").inspect(engine).get_table_names():
                raise RuntimeError("Required reconciliation evidence schema is missing")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Deployment database or required schema is not ready") from exc
        return {"status": "ready", "service": "deployment-service", "version": "0.14.0"}

    # Customer-facing target management. Every record is organization-scoped and attributed to the authenticated subject.
    @app.post("/v1/organizations/{org_id}/deployment-targets", status_code=status.HTTP_201_CREATED)
    def create_target(
        org_id: str, payload: TargetCreate, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        entitlement(org_id)
        now = utc_now()
        target_id = f"dtgt_{uuid.uuid4().hex}"
        enrollment_token = "byoc_enroll_" + secrets.token_urlsafe(36)
        row = DeploymentTarget(
            id=target_id, organization_id=org_id, name=payload.name,
            runtime_type=payload.runtime_type, description=payload.description,
            status="pending_enrollment",
            enrollment_token_hash=hash_agent_token(enrollment_token, configured.agent_token_pepper),
            enrollment_expires_at=now + timedelta(seconds=configured.agent_enrollment_ttl_seconds),
            agent_token_hash=None, agent_id=None, agent_version=None,
            capabilities_json=[], metadata_json={}, last_seen_at=None,
            created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        db.add(row)
        db.flush()
        _event_for_target(db, row, "target_created", user["sub"], "Deployment target created")
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="A deployment target with this name already exists in the organization") from exc
        db.refresh(row)
        return {**target_payload(row), "enrollment_token": enrollment_token, "enrollment_expires_at": utc_iso(row.enrollment_expires_at)}

    @app.get("/v1/organizations/{org_id}/deployment-targets")
    def list_targets(
        org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(DeploymentTarget).where(
            DeploymentTarget.organization_id == org_id
        ).order_by(DeploymentTarget.created_at.desc())).all()
        return {"items": [target_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/deployment-targets/{target_id}/events")
    def list_target_events(
        org_id: str, target_id: str, limit: int = Query(default=100, ge=1, le=500),
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        require_target(db, org_id, target_id)
        rows = db.scalars(select(DeploymentTargetEvent).where(
            DeploymentTargetEvent.organization_id == org_id,
            DeploymentTargetEvent.target_id == target_id,
        ).order_by(DeploymentTargetEvent.created_at.desc()).limit(limit)).all()
        return {"items": [{
            "id": row.id, "event_type": row.event_type, "actor_sub": row.actor_sub,
            "message": row.message, "details": row.details_json, "created_at": utc_iso(row.created_at),
        } for row in rows]}

    @app.post("/v1/organizations/{org_id}/deployment-targets/{target_id}/rotate-enrollment")
    def rotate_enrollment(
        org_id: str, target_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user, mutate=True)
        if role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin can rotate an agent credential")
        entitlement(org_id)
        row = require_target(db, org_id, target_id)
        token = "byoc_enroll_" + secrets.token_urlsafe(36)
        now = utc_now()
        row.enrollment_token_hash = hash_agent_token(token, configured.agent_token_pepper)
        row.enrollment_expires_at = now + timedelta(seconds=configured.agent_enrollment_ttl_seconds)
        row.agent_token_hash = None  # immediately revoke the old agent credential
        row.agent_id = None
        row.status = "pending_enrollment"
        row.updated_at = now
        _event_for_target(db, row, "agent_credential_rotated", user["sub"], "Agent credential rotated; previous credential revoked")
        db.commit()
        return {"target_id": row.id, "enrollment_token": token, "expires_at": utc_iso(row.enrollment_expires_at), "status": row.status}

    @app.delete("/v1/organizations/{org_id}/deployment-targets/{target_id}")
    def revoke_target(
        org_id: str, target_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, str]:
        role = require_access(org_id, user, mutate=True)
        if role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin can revoke a target")
        row = require_target(db, org_id, target_id)
        active_previews = db.scalars(select(PreviewEnvironment).where(
            PreviewEnvironment.target_id == target_id,
            PreviewEnvironment.status.in_(["pending", "active", "cleanup_queued", "cleaning", "cleanup_failed"]),
        ).limit(1)).first()
        if active_previews is not None:
            raise HTTPException(status_code=409, detail="Clean up all preview environments before revoking this target; otherwise customer runtime resources could be orphaned")
        row.status = "revoked"
        row.agent_token_hash = None
        row.enrollment_token_hash = None
        row.updated_at = utc_now()
        _event_for_target(db, row, "target_revoked", user["sub"], "Deployment target revoked; agent credential invalidated")
        # Queued jobs cannot run after revocation. An already running deployment is marked for reconciliation.
        jobs = db.scalars(select(Deployment).where(
            Deployment.target_id == target_id,
            Deployment.status.in_(["planning_queued", "awaiting_approval", "deployment_queued"]),
        )).all()
        for job in jobs:
            job.status = "cancelled"
            job.lease_token_hash = None
            job.lease_expires_at = None
            job.updated_at = utc_now()
            _event(db, job, "target_revoked", "user", "Target revoked; queued deployment cancelled", actor_sub=user["sub"])
        db.commit()
        return {"status": "revoked", "target_id": target_id}

    def preview_scoped_config(runtime_type: str, config: dict[str, Any], pr_number: int, scope_key: str) -> dict[str, Any]:
        """Give each target/repository/PR a distinct runtime identity."""
        scoped = dict(config)
        suffix = f"-pr-{pr_number}-{scope_key}"
        if runtime_type == "docker_compose":
            scoped["project_name"] = str(config["project_name"])[:63-len(suffix)] + suffix
            # Bind preview ports to loopback; customer ingress belongs to their proxy.
            scoped["host_port"] = 30000 + (int(scope_key[:4], 16) % 20000)
        elif runtime_type == "kubernetes":
            # Reuse a customer-precreated, namespace-scoped preview namespace. This
            # lets the agent use namespace Role/RoleBinding instead of cluster-admin
            # permissions to create arbitrary namespaces. PR names remain unique.
            scoped["deployment_name"] = str(config["deployment_name"])[:63-len(suffix)] + suffix
            scoped["service_name"] = str(config["service_name"])[:63-len(suffix)] + suffix
            scoped["service_type"] = "ClusterIP"
        elif runtime_type == "helm":
            raise HTTPException(status_code=422, detail="Helm pull-request previews are disabled until chart cluster-scope resources can be policy-validated")
        return RuntimeConfigValidator.validate(runtime_type, scoped)

    def request_preview_cleanup_state(db: Session, preview: PreviewEnvironment, *, now, actor_type: str, actor_sub: str | None = None, message: str) -> None:
        """Cancel work that has not started applying; otherwise queue target-side cleanup."""
        deployment = db.get(Deployment, preview.deployment_id)
        if deployment is not None and deployment.status in {"planning_queued", "awaiting_approval", "deployment_queued"}:
            deployment.status = "cancelled"
            deployment.last_error = "Preview closed or expired before apply; queued execution cancelled."
            deployment.lease_token_hash = None
            deployment.lease_expires_at = None
            deployment.lease_phase = None
            deployment.updated_at = now
            preview.status = "cleaned"
            preview.cleaned_at = now
            preview.lease_token_hash = None
            preview.lease_expires_at = None
            _event(db, deployment, "preview_execution_cancelled", actor_type, message, actor_sub=actor_sub, details={"preview_id": preview.id})
        elif preview.status == "cleaning" and preview.lease_expires_at is not None and _as_utc(preview.lease_expires_at) > now:
            # Preserve an in-flight cleanup lease; the operation is idempotent.
            pass
        else:
            preview.status = "cleanup_queued"
            preview.cleanup_requested_at = now
            preview.lease_token_hash = None
            preview.lease_expires_at = None
            if deployment is not None:
                _event(db, deployment, "preview_cleanup_queued", actor_type, message, actor_sub=actor_sub, details={"preview_id": preview.id})
        preview.updated_at = now

    def preview_active_count(db: Session, org_id: str) -> int:
        return len(db.scalars(select(PreviewEnvironment.id).where(
            PreviewEnvironment.organization_id == org_id,
            PreviewEnvironment.status.in_(["pending", "active", "cleanup_queued", "cleaning"]),
        )).all())

    # Customer creates a deployment from a successful, immutable build artifact.
    @app.post("/v1/organizations/{org_id}/deployments", status_code=status.HTTP_202_ACCEPTED)
    def create_deployment(
        org_id: str, payload: DeploymentCreate,
        idempotency_key: str = Header(default="", alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        entitlement(org_id)
        idempotency_key = idempotency_key.strip()
        if idempotency_key and not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", idempotency_key):
            raise HTTPException(status_code=422, detail="Idempotency-Key must be 16-128 safe characters")
        target = require_target(db, org_id, payload.target_id)
        if target.status not in {"connected", "offline"} or not target.agent_token_hash:
            raise HTTPException(status_code=409, detail="Deployment target must be enrolled before use")
        try:
            runtime_config = RuntimeConfigValidator.validate(target.runtime_type, payload.runtime_config)
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if idempotency_key:
            existing = db.scalar(select(Deployment).where(
                Deployment.organization_id == org_id, Deployment.idempotency_key == idempotency_key,
            ))
            if existing is not None:
                same_request = (
                    existing.target_id == payload.target_id
                    and existing.pipeline_run_id == payload.pipeline_run_id
                    and existing.application_name == payload.application_name
                    and existing.is_preview == payload.is_preview
                )
                if payload.is_preview:
                    existing_preview = db.scalar(select(PreviewEnvironment).where(PreviewEnvironment.deployment_id == existing.id))
                    same_request = same_request and existing_preview is not None and existing_preview.preview_ttl_hours == payload.preview_ttl_hours
                    if same_request:
                        scope_key = _canonical_hash({"target_id": target.id, "repository_id": existing_preview.repository_id})[:8]
                        expected_config = preview_scoped_config(
                            target.runtime_type, runtime_config, int(existing.pull_request_number or -1), scope_key,
                        )
                        same_request = existing.runtime_config_json == expected_config
                else:
                    same_request = same_request and existing.runtime_config_json == runtime_config
                if not same_request:
                    raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different deployment request")
                return deployment_payload(existing, include_output=True)
        artifact_record = artifact(org_id, payload.pipeline_run_id)
        image_ref = artifact_record["image_ref"].strip()
        digest = artifact_record["image_digest"].strip().lower()
        immutable_ref = f"{image_ref.split('@', 1)[0]}@{digest}"
        pr_number = artifact_record.get("pull_request_number")
        repository_id = str(artifact_record.get("repository_id") or "")
        if payload.is_preview:
            if artifact_record.get("event_type") != "pull_request" or artifact_record.get("event_action") not in {"opened", "synchronize", "reopened"}:
                raise HTTPException(status_code=422, detail="Preview environments require a successful same-repository pull-request build")
            if not isinstance(pr_number, int) or pr_number < 1 or not repository_id:
                raise HTTPException(status_code=409, detail="The build artifact is missing its verified pull-request identity")
            if preview_active_count(db, org_id) >= int(__import__("os").getenv("PREVIEW_MAX_ACTIVE_PER_ORG", "10")):
                raise HTTPException(status_code=429, detail="The organization's concurrent preview limit has been reached")
            if target.runtime_type == "helm":
                raise HTTPException(status_code=422, detail="Helm pull-request previews are disabled until chart cluster-scope resources can be policy-validated")
            scope_key = _canonical_hash({"target_id": target.id, "repository_id": repository_id})[:8]
            runtime_config = preview_scoped_config(target.runtime_type, runtime_config, pr_number, scope_key)
        now = utc_now()
        row = Deployment(
            id=f"dpl_{uuid.uuid4().hex}", organization_id=org_id, target_id=target.id,
            pipeline_run_id=payload.pipeline_run_id, idempotency_key=idempotency_key or None, image_ref=image_ref,
            image_digest=digest, immutable_image_ref=immutable_ref,
            application_name=payload.application_name, runtime_type=target.runtime_type,
            runtime_config_json=runtime_config, status="planning_queued", plan_hash=None,
            plan_summary_json=None, plan_output=None, approval_by_sub=None, approved_at=None,
            lease_token_hash=None, lease_expires_at=None, lease_phase=None, attempts=0,
            last_error=None, created_by_sub=user["sub"], created_at=now, updated_at=now, completed_at=None,
            rollback_of_deployment_id=None, rollback_to_deployment_id=None,
            is_preview=payload.is_preview, pull_request_number=pr_number if payload.is_preview else None,
        )
        db.add(row)
        db.flush()
        if payload.is_preview:
            preview_key = f"{target.id}:{repository_id}:pr-{pr_number}"
            preview = db.scalar(select(PreviewEnvironment).where(
                PreviewEnvironment.target_id == target.id,
                PreviewEnvironment.repository_id == repository_id,
                PreviewEnvironment.pull_request_number == pr_number,
            ))
            expires_at = now + timedelta(hours=payload.preview_ttl_hours)
            if preview is not None and preview.status in {"cleanup_queued", "cleaning", "cleanup_failed"}:
                raise HTTPException(status_code=409, detail="This pull-request preview is being cleaned up; wait until cleanup completes before recreating it")
            if preview is None:
                preview = PreviewEnvironment(
                    id=f"prev_{uuid.uuid4().hex}", organization_id=org_id, target_id=target.id,
                    deployment_id=row.id, repository_id=repository_id, pull_request_number=pr_number,
                    preview_key=preview_key, status="pending", expires_at=expires_at,
                    preview_ttl_hours=payload.preview_ttl_hours, cleanup_requested_at=None, lease_token_hash=None, lease_expires_at=None,
                    attempts=0, last_error=None, created_at=now, updated_at=now, cleaned_at=None,
                )
                db.add(preview)
            else:
                preview.deployment_id = row.id
                preview.preview_key = preview_key
                preview.status = "pending"
                preview.expires_at = expires_at
                preview.preview_ttl_hours = payload.preview_ttl_hours
                preview.cleanup_requested_at = None
                preview.lease_token_hash = None
                preview.lease_expires_at = None
                preview.last_error = None
                preview.cleaned_at = None
                preview.updated_at = now
        _event(db, row, "deployment_requested", "user", "Deployment requested; waiting for target agent to generate a plan", actor_sub=user["sub"],
               details={"runtime_type": target.runtime_type, "pipeline_run_id": payload.pipeline_run_id, "image_digest": digest, "is_preview": payload.is_preview, "pull_request_number": pr_number if payload.is_preview else None})
        db.commit()
        db.refresh(row)
        return deployment_payload(row, include_output=True)

    @app.get("/v1/organizations/{org_id}/deployments")
    def list_deployments(
        org_id: str, target_id: str | None = None, limit: int = Query(default=50, ge=1, le=100),
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        query = select(Deployment).where(Deployment.organization_id == org_id)
        if target_id:
            query = query.where(Deployment.target_id == target_id)
        rows = db.scalars(query.order_by(Deployment.created_at.desc()).limit(limit)).all()
        return {"items": [deployment_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/deployments/{deployment_id}")
    def get_deployment(
        org_id: str, deployment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.get(Deployment, deployment_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        events = db.scalars(select(DeploymentEvent).where(
            DeploymentEvent.deployment_id == deployment_id,
            DeploymentEvent.organization_id == org_id,
        ).order_by(DeploymentEvent.created_at.asc())).all()
        result = deployment_payload(row, include_output=True)
        result["events"] = [event_payload(item) for item in events]
        evidence = db.scalars(select(DeploymentReconciliationEvidence).where(
            DeploymentReconciliationEvidence.organization_id == org_id,
            DeploymentReconciliationEvidence.deployment_id == deployment_id,
        ).order_by(DeploymentReconciliationEvidence.created_at.asc())).all()
        result["reconciliation_evidence"] = [reconciliation_payload(item) for item in evidence]
        return result

    @app.post("/v1/organizations/{org_id}/deployments/{deployment_id}/approve")
    def approve_deployment(
        org_id: str, deployment_id: str, payload: ApprovalInput,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        entitlement(org_id)
        row = db.get(Deployment, deployment_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if row.status != "awaiting_approval" or not row.plan_hash:
            raise HTTPException(status_code=409, detail="Deployment does not have a plan awaiting approval")
        if not hmac.compare_digest(row.plan_hash, payload.plan_hash):
            raise HTTPException(status_code=409, detail="The plan changed after it was displayed. Request and review a new plan.")
        row.status = "deployment_queued"
        row.approval_by_sub = user["sub"]
        row.approved_at = utc_now()
        row.updated_at = utc_now()
        _event(db, row, "plan_approved", "user", "Exact deployment plan approved", actor_sub=user["sub"], details={"plan_hash": row.plan_hash})
        db.commit()
        db.refresh(row)
        return deployment_payload(row)

    @app.post("/v1/organizations/{org_id}/deployments/{deployment_id}/retry", status_code=status.HTTP_202_ACCEPTED)
    def retry_deployment(
        org_id: str, deployment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        entitlement(org_id)
        row = db.get(Deployment, deployment_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if row.status not in {"failed", "needs_reconciliation"}:
            raise HTTPException(status_code=409, detail="Only failed or reconciliation-required deployments can be replanned")
        if row.status == "needs_reconciliation":
            latest_evidence = db.scalar(select(DeploymentReconciliationEvidence).where(
                DeploymentReconciliationEvidence.deployment_id == row.id,
                DeploymentReconciliationEvidence.organization_id == org_id,
            ).order_by(DeploymentReconciliationEvidence.created_at.desc()).limit(1))
            if latest_evidence is None or latest_evidence.runtime_state != "absent":
                raise HTTPException(
                    status_code=409,
                    detail="A target-side reconciliation must verify that the deployment is absent before a new plan can be queued",
                )
        row.status = "planning_queued"
        row.plan_hash = None
        row.plan_summary_json = None
        row.plan_output = None
        row.approval_by_sub = None
        row.approved_at = None
        row.lease_token_hash = None
        row.lease_expires_at = None
        row.lease_phase = None
        row.last_error = None
        row.completed_at = None
        row.updated_at = utc_now()
        _event(db, row, "deployment_replanned", "user", "Deployment reset for a fresh plan; previous approval cleared", actor_sub=user["sub"])
        db.commit()
        db.refresh(row)
        return deployment_payload(row)

    @app.post("/v1/organizations/{org_id}/deployments/{deployment_id}/reconcile", status_code=status.HTTP_202_ACCEPTED)
    def request_reconciliation(
        org_id: str, deployment_id: str,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user, mutate=True)
        if role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin can request runtime reconciliation")
        row = db.get(Deployment, deployment_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if row.status != "needs_reconciliation":
            raise HTTPException(status_code=409, detail="Only deployments awaiting reconciliation can be inspected")
        if row.lease_expires_at is not None and _as_utc(row.lease_expires_at) > utc_now():
            raise HTTPException(status_code=409, detail="A reconciliation lease is already active")
        latest = db.scalar(select(DeploymentReconciliationEvidence).where(
            DeploymentReconciliationEvidence.deployment_id == row.id,
            DeploymentReconciliationEvidence.organization_id == org_id,
        ).order_by(DeploymentReconciliationEvidence.created_at.desc()).limit(1))
        row.attempts = max(row.attempts, latest.attempt if latest else 0) + 1
        row.updated_at = utc_now()
        _event(db, row, "reconciliation_requested", "user",
               "Organization owner requested another read-only runtime inspection",
               actor_sub=user["sub"], details={"previous_evidence_id": latest.id if latest else None})
        db.commit()
        db.refresh(row)
        return deployment_payload(row)

    @app.post("/v1/organizations/{org_id}/deployments/{deployment_id}/rollback", status_code=status.HTTP_202_ACCEPTED)
    def rollback_deployment(
        org_id: str, deployment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        entitlement(org_id)
        original = db.get(Deployment, deployment_id)
        if original is None or original.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if original.status != "succeeded" or original.is_preview:
            raise HTTPException(status_code=409, detail="Only a successful non-preview deployment can be selected for rollback")
        target = require_target(db, org_id, original.target_id)
        if target.status == "revoked":
            raise HTTPException(status_code=409, detail="Deployment target is revoked")
        previous = db.scalar(select(Deployment).where(
            Deployment.organization_id == org_id,
            Deployment.target_id == original.target_id,
            Deployment.application_name == original.application_name,
            Deployment.status == "succeeded",
            Deployment.is_preview.is_(False),
            Deployment.id != original.id,
            Deployment.created_at < original.created_at,
        ).order_by(Deployment.completed_at.desc().nullslast(), Deployment.created_at.desc()).limit(1))
        if previous is None:
            raise HTTPException(status_code=409, detail="No earlier successful release exists for this application and target")
        now = utc_now()
        row = Deployment(
            id=f"dpl_{uuid.uuid4().hex}", organization_id=org_id, target_id=target.id,
            pipeline_run_id=previous.pipeline_run_id, image_ref=previous.image_ref,
            image_digest=previous.image_digest, immutable_image_ref=previous.immutable_image_ref,
            application_name=original.application_name, runtime_type=previous.runtime_type,
            runtime_config_json=dict(previous.runtime_config_json), status="planning_queued",
            plan_hash=None, plan_summary_json=None, plan_output=None,
            approval_by_sub=None, approved_at=None, lease_token_hash=None,
            lease_expires_at=None, lease_phase=None, attempts=0, last_error=None,
            created_by_sub=user["sub"], created_at=now, updated_at=now, completed_at=None,
            rollback_of_deployment_id=original.id, rollback_to_deployment_id=previous.id,
            is_preview=False, pull_request_number=None,
        )
        db.add(row)
        db.flush()
        _event(db, row, "rollback_requested", "user", "Rollback to the preceding known-good immutable release requested; plan approval is required",
               actor_sub=user["sub"], details={"failed_or_current_deployment_id": original.id, "rollback_to_deployment_id": previous.id, "image_digest": previous.image_digest})
        db.commit()
        db.refresh(row)
        return deployment_payload(row)

    @app.post("/v1/organizations/{org_id}/deployments/{deployment_id}/cancel")
    def cancel_deployment(
        org_id: str, deployment_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        row = db.get(Deployment, deployment_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Deployment not found")
        if row.status not in {"planning_queued", "awaiting_approval", "deployment_queued", "failed", "needs_reconciliation"}:
            raise HTTPException(status_code=409, detail="An executing or completed deployment cannot be cancelled through this endpoint")
        if row.status == "needs_reconciliation":
            latest_evidence = db.scalar(select(DeploymentReconciliationEvidence).where(
                DeploymentReconciliationEvidence.deployment_id == row.id,
                DeploymentReconciliationEvidence.organization_id == org_id,
            ).order_by(DeploymentReconciliationEvidence.created_at.desc()).limit(1))
            if latest_evidence is None or latest_evidence.runtime_state != "absent":
                raise HTTPException(
                    status_code=409,
                    detail="A deployment with an uncertain target state cannot be cancelled until reconciliation proves it is absent",
                )
        row.status = "cancelled"
        row.lease_token_hash = None
        row.lease_expires_at = None
        row.lease_phase = None
        row.updated_at = utc_now()
        _event(db, row, "deployment_cancelled", "user", "Deployment cancelled", actor_sub=user["sub"])
        db.commit()
        db.refresh(row)
        return deployment_payload(row)

    # Agent enrollment and pull-based job protocol. Agent credentials are stored only as keyed hashes.
    @app.post("/v1/agent/enroll")
    def enroll_agent(payload: AgentEnroll, db: Session = Depends(get_session)) -> dict[str, Any]:
        target = db.get(DeploymentTarget, payload.target_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Enrollment target not found")
        now = utc_now()
        supplied = hash_agent_token(payload.enrollment_token, configured.agent_token_pepper)
        if target.status != "pending_enrollment" or target.enrollment_token_hash is None:
            raise HTTPException(status_code=409, detail="Target is not awaiting enrollment")
        if target.enrollment_expires_at is None or _as_utc(target.enrollment_expires_at) < now:
            target.enrollment_token_hash = None
            target.status = "pending_enrollment"
            db.commit()
            raise HTTPException(status_code=410, detail="Enrollment token has expired; generate a new one")
        if not hmac.compare_digest(target.enrollment_token_hash, supplied):
            raise HTTPException(status_code=401, detail="Invalid enrollment token")
        if target.runtime_type not in payload.capabilities and payload.capabilities:
            raise HTTPException(status_code=422, detail="Agent does not declare the target runtime capability")
        agent_token = "byoc_agent_" + secrets.token_urlsafe(48)
        target.agent_token_hash = hash_agent_token(agent_token, configured.agent_token_pepper)
        target.enrollment_token_hash = None  # one-time enrollment code
        target.enrollment_expires_at = None
        target.agent_id = f"agent_{uuid.uuid4().hex}"
        target.agent_version = payload.agent_version
        target.capabilities_json = list(dict.fromkeys(payload.capabilities))
        target.status = "connected"
        target.last_seen_at = now
        target.updated_at = now
        _event_for_target(db, target, "agent_enrolled", f"agent:{target.agent_id}", "Customer-side agent enrolled successfully")
        db.commit()
        return {"target_id": target.id, "agent_id": target.agent_id, "agent_token": agent_token,
                "status": "connected", "token_warning": "Store this token securely. It will not be shown again."}

    @app.post("/v1/agent/heartbeat")
    def agent_heartbeat(
        payload: HeartbeatInput, target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if target.runtime_type not in payload.capabilities:
            raise HTTPException(status_code=422, detail="Agent no longer declares the target runtime capability")
        target.last_seen_at = utc_now()
        target.agent_version = payload.agent_version
        target.capabilities_json = list(dict.fromkeys(payload.capabilities))
        target.status = "connected"
        target.updated_at = utc_now()
        db.commit()
        return {"status": "ok", "target_id": target.id, "server_time": utc_iso(utc_now())}

    @app.post("/v1/agent/jobs/claim")
    def claim_agent_job(
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        entitlement(target.organization_id)
        now = utc_now()
        # Expired deploy leases are not replayed: an interrupted apply may have changed the target.
        stale_statement = select(Deployment).where(
            Deployment.target_id == target.id, Deployment.status == "deploying",
            Deployment.lease_expires_at < now,
        )
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            stale_statement = stale_statement.with_for_update(skip_locked=True)
        stale_deploys = db.scalars(stale_statement).all()
        for stale in stale_deploys:
            stale.status = "needs_reconciliation"
            stale.lease_token_hash = None
            stale.lease_expires_at = None
            stale.lease_phase = None
            stale.last_error = "Agent lease expired during deployment; target state must be reconciled before retry."
            stale.updated_at = now
            _event(db, stale, "lease_expired", "agent", "Deployment lease expired during apply; automatic replay blocked")

        stale_reconcile_stmt = select(Deployment).where(
            Deployment.target_id == target.id, Deployment.status == "reconciling",
            Deployment.lease_expires_at < now,
        )
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            stale_reconcile_stmt = stale_reconcile_stmt.with_for_update(skip_locked=True)
        for stale in db.scalars(stale_reconcile_stmt).all():
            stale.status = "needs_reconciliation"
            stale.lease_token_hash = None
            stale.lease_expires_at = None
            stale.lease_phase = None
            stale.last_error = "Read-only reconciliation lease expired without evidence; another inspection is safe."
            stale.updated_at = now
            _event(db, stale, "reconciliation_lease_expired", "agent",
                   "Read-only reconciliation lease expired; inspection was requeued without replaying the apply")

        # Preview cleanup is a separate idempotent agent phase and is prioritized
        # so expired resources are not left running behind normal release traffic.
        expired_cleanup = db.scalars(select(PreviewEnvironment).where(
            PreviewEnvironment.target_id == target.id,
            PreviewEnvironment.status == "cleaning",
            PreviewEnvironment.lease_expires_at < now,
        )).all()
        for preview in expired_cleanup:
            preview.status = "cleanup_queued"
            preview.lease_token_hash = None
            preview.lease_expires_at = None
            preview.last_error = "Cleanup agent lease expired; cleanup can safely be retried."
            preview.updated_at = now
        preview_stmt = select(PreviewEnvironment).join(
            Deployment, Deployment.id == PreviewEnvironment.deployment_id,
        ).where(
            PreviewEnvironment.target_id == target.id,
            PreviewEnvironment.status == "cleanup_queued",
            Deployment.status.notin_(["planning", "deploying"]),
        ).order_by(PreviewEnvironment.cleanup_requested_at.asc().nullsfirst(), PreviewEnvironment.created_at.asc()).limit(1)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            preview_stmt = preview_stmt.with_for_update(skip_locked=True)
        preview_job = db.scalar(preview_stmt)
        target.last_seen_at = now
        target.status = "connected"
        if preview_job is not None:
            deployment = db.get(Deployment, preview_job.deployment_id)
            if deployment is not None:
                lease_token = "byoc_lease_" + secrets.token_urlsafe(36)
                preview_job.status = "cleaning"
                preview_job.lease_token_hash = hash_agent_token(lease_token, configured.agent_token_pepper)
                preview_job.lease_expires_at = now + timedelta(seconds=configured.agent_lease_seconds)
                preview_job.attempts += 1
                preview_job.updated_at = now
                _event(db, deployment, "preview_cleanup_claimed", "agent", "Agent claimed preview cleanup job", details={"preview_id": preview_job.id, "attempt": preview_job.attempts})
                db.commit()
                return {"job": {
                    "id": preview_job.id, "phase": "cleanup_preview", "lease_token": lease_token,
                    "runtime_type": deployment.runtime_type, "application_name": deployment.application_name,
                    "image_ref": deployment.immutable_image_ref, "image_digest": deployment.image_digest,
                    "runtime_config": deployment.runtime_config_json, "preview_key": preview_job.preview_key,
                    "pull_request_number": preview_job.pull_request_number,
                }, "server_time": utc_iso(now)}

        # A possibly interrupted apply is never replayed. It is handed back to the
        # same customer-side agent for a read-only target inspection under a fresh lease.
        db.flush()
        prior_evidence_for_attempt = exists(select(DeploymentReconciliationEvidence.id).where(
            DeploymentReconciliationEvidence.deployment_id == Deployment.id,
            DeploymentReconciliationEvidence.attempt == Deployment.attempts,
        ))
        reconcile_stmt = select(Deployment).where(
            Deployment.target_id == target.id,
            Deployment.status == "needs_reconciliation",
            or_(Deployment.lease_expires_at.is_(None), Deployment.lease_expires_at < now),
            ~prior_evidence_for_attempt,
        ).order_by(Deployment.updated_at.asc()).limit(1)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            reconcile_stmt = reconcile_stmt.with_for_update(skip_locked=True)
        reconcile_job = db.scalar(reconcile_stmt)
        if reconcile_job is not None:
            lease_token = "byoc_lease_" + secrets.token_urlsafe(36)
            reconcile_job.status = "reconciling"
            reconcile_job.lease_phase = "reconcile"
            reconcile_job.lease_token_hash = hash_agent_token(lease_token, configured.agent_token_pepper)
            reconcile_job.lease_expires_at = now + timedelta(seconds=configured.agent_lease_seconds)
            reconcile_job.attempts += 1
            reconcile_job.updated_at = now
            _event(db, reconcile_job, "reconciliation_claimed", "agent", "Agent claimed read-only runtime reconciliation", details={
                "agent_id": target.agent_id, "attempt": reconcile_job.attempts,
                "desired_image_digest": reconcile_job.image_digest,
            })
            db.commit()
            return {"job": {
                "id": reconcile_job.id, "phase": "reconcile", "lease_token": lease_token,
                "lease_expires_at": utc_iso(reconcile_job.lease_expires_at),
                "runtime_type": reconcile_job.runtime_type, "application_name": reconcile_job.application_name,
                "image_ref": reconcile_job.immutable_image_ref, "image_digest": reconcile_job.image_digest,
                "runtime_config": reconcile_job.runtime_config_json,
            }, "server_time": utc_iso(now)}

        statement = select(Deployment).where(
            Deployment.target_id == target.id,
            or_(
                Deployment.status.in_(["planning_queued", "deployment_queued"]),
                (Deployment.status == "planning") & (Deployment.lease_expires_at < now),
            ),
        ).order_by(Deployment.created_at.asc()).limit(1)
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)
        job = db.scalar(statement)
        target.last_seen_at = now
        target.status = "connected"
        if job is None:
            db.commit()
            return {"job": None, "server_time": utc_iso(now)}
        phase = "plan" if job.status in {"planning_queued", "planning"} else "deploy"
        lease_token = "byoc_lease_" + secrets.token_urlsafe(36)
        job.status = "planning" if phase == "plan" else "deploying"
        job.lease_phase = phase
        job.lease_token_hash = hash_agent_token(lease_token, configured.agent_token_pepper)
        job.lease_expires_at = now + timedelta(seconds=configured.agent_lease_seconds)
        job.attempts += 1
        job.updated_at = now
        _event(db, job, "agent_job_claimed", "agent", f"Agent claimed {phase} job", details={"agent_id": target.agent_id, "attempt": job.attempts})
        db.commit()
        return {
            "job": {
                "id": job.id, "phase": phase, "lease_token": lease_token,
                "lease_expires_at": utc_iso(job.lease_expires_at),
                "runtime_type": job.runtime_type, "application_name": job.application_name,
                "image_ref": job.immutable_image_ref, "image_digest": job.image_digest,
                "runtime_config": job.runtime_config_json,
                "plan_hash": job.plan_hash if phase == "deploy" else None,
                "is_preview": bool(db.scalar(select(PreviewEnvironment.id).where(PreviewEnvironment.deployment_id == job.id).limit(1))),
            },
            "server_time": utc_iso(now),
        }

    @app.post("/v1/agent/jobs/{deployment_id}/lease")
    def agent_renew_lease(
        deployment_id: str,
        x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        row = db.get(Deployment, deployment_id)
        if row is None or row.target_id != target.id:
            raise HTTPException(status_code=404, detail="Deployment job not found")
        phase = row.lease_phase or ""
        if phase not in {"plan", "deploy", "reconcile"}:
            raise HTTPException(status_code=409, detail="Deployment job has no active lease")
        active_lease(db, target, deployment_id, x_deployment_lease, phase)
        row.lease_expires_at = utc_now() + timedelta(seconds=configured.agent_lease_seconds)
        row.updated_at = utc_now()
        target.last_seen_at = utc_now()
        db.commit()
        return {"lease_expires_at": utc_iso(row.lease_expires_at), "status": row.status}

    @app.post("/v1/agent/jobs/{deployment_id}/plan")
    def agent_submit_plan(
        deployment_id: str, payload: PlanResult,
        x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        job = active_lease(db, target, deployment_id, x_deployment_lease, "plan")
        job.lease_token_hash = None
        job.lease_expires_at = None
        job.lease_phase = None
        job.updated_at = utc_now()
        preview = db.scalar(select(PreviewEnvironment).where(PreviewEnvironment.deployment_id == job.id))
        if preview is not None and preview.status == "cleanup_queued":
            job.status = "cancelled"
            job.last_error = "Pull-request preview closed or expired while planning; apply was not started."
            preview.status = "cleaned"
            preview.cleaned_at = utc_now()
            preview.lease_token_hash = None
            preview.lease_expires_at = None
            preview.updated_at = utc_now()
            _event(db, job, "preview_plan_cancelled", "agent", "Preview plan completed after close/expiry; execution cancelled before apply", details={"preview_id": preview.id})
            db.commit()
            db.refresh(job)
            return deployment_payload(job)
        if not payload.succeeded:
            job.status = "failed"
            job.last_error = _safe_text(payload.failure_code or "plan_failed", 200)
            _event(db, job, "plan_failed", "agent", "Agent could not generate a deployment plan", details={"failure_code": job.last_error})
            db.commit()
            return deployment_payload(job)
        output = _safe_text(payload.output, configured.max_plan_output_chars)
        summary = payload.summary if isinstance(payload.summary, dict) else {}
        if len(json.dumps(summary, default=str)) > 10000:
            raise HTTPException(status_code=422, detail="Plan summary exceeds the allowed size")
        digest_input = {
            "deployment_id": job.id, "target_id": target.id,
            "image_ref": job.immutable_image_ref, "runtime_type": job.runtime_type,
            "runtime_config": job.runtime_config_json, "agent_plan_output": output,
        }
        job.plan_hash = _canonical_hash(digest_input)
        job.plan_summary_json = summary
        job.plan_output = output
        job.status = "awaiting_approval"
        _event(db, job, "plan_ready", "agent", "Deployment plan is ready for customer review", details={"plan_hash": job.plan_hash, "summary": summary})
        db.commit()
        db.refresh(job)
        return deployment_payload(job, include_output=True)

    @app.post("/v1/agent/jobs/{deployment_id}/deploy-result")
    def agent_deploy_result(
        deployment_id: str, payload: DeployResult,
        x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        job = active_lease(db, target, deployment_id, x_deployment_lease, "deploy")
        job.lease_token_hash = None
        job.lease_expires_at = None
        job.lease_phase = None
        job.updated_at = utc_now()
        output = _safe_text(payload.output, configured.max_plan_output_chars)
        if len(json.dumps(payload.summary, default=str)) > 10000:
            raise HTTPException(status_code=422, detail="Deployment summary exceeds the allowed size")
        preview = db.scalar(select(PreviewEnvironment).where(PreviewEnvironment.deployment_id == job.id))
        if payload.succeeded:
            job.status = "succeeded"
            job.completed_at = utc_now()
            job.last_error = None
            if preview is not None:
                # A close/TTL event may arrive while the deployment agent is applying.
                # Preserve the cleanup request rather than resurrecting the preview.
                if preview.status != "cleanup_queued":
                    preview.status = "active"
                preview.updated_at = utc_now()
                preview.last_error = None
            _event(db, job, "deployment_succeeded", "agent", "Deployment completed and runtime health checks passed", details=payload.summary)
        else:
            # A failed apply can still have partially changed customer resources.
            # It must be inspected before a new plan/apply can be queued.
            job.status = "needs_reconciliation"
            job.last_error = _safe_text(payload.failure_code or "deployment_failed", 200)
            job.completed_at = None
            if preview is not None:
                preview.status = "cleanup_queued"
                preview.cleanup_requested_at = utc_now()
                preview.updated_at = utc_now()
                preview.last_error = job.last_error
            _event(db, job, "deployment_apply_failed_reconciliation_required", "agent",
                   "Deployment apply failed; a read-only target reconciliation is required before retry",
                   details={"failure_code": job.last_error, "output": output[-4000:]})
        db.commit()
        db.refresh(job)
        return deployment_payload(job)

    @app.post("/v1/agent/jobs/{deployment_id}/reconcile")
    def agent_submit_reconciliation(
        deployment_id: str, payload: ReconciliationResult,
        x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        job = active_lease(db, target, deployment_id, x_deployment_lease, "reconcile")
        now = utc_now()
        summary = payload.summary if isinstance(payload.summary, dict) else {}
        if len(json.dumps(summary, default=str)) > 8000:
            raise HTTPException(status_code=422, detail="Reconciliation evidence exceeds the allowed size")
        observed_ref = payload.observed_image_ref.strip() if payload.observed_image_ref else None
        observed_digest = payload.observed_image_digest
        # Completion is accepted only when the agent observes the exact immutable
        # image requested by the approved deployment. An agent-supplied state label
        # alone can never turn an interrupted apply into a success.
        converged = (
            payload.runtime_state == "healthy"
            and observed_ref == job.immutable_image_ref
            and observed_digest == job.image_digest
        )
        effective_state = "healthy" if converged else payload.runtime_state
        report_body = {
            "deployment_id": job.id, "target_id": target.id,
            "agent_id": target.agent_id, "agent_version": target.agent_version,
            "attempt": job.attempts, "runtime_state": effective_state,
            "observed_image_ref": observed_ref, "observed_image_digest": observed_digest,
            "desired_image_digest": job.image_digest, "summary": summary,
        }
        report_hash = _canonical_hash(report_body)
        evidence = DeploymentReconciliationEvidence(
            id=f"drec_{uuid.uuid4().hex}", organization_id=job.organization_id,
            deployment_id=job.id, target_id=target.id,
            agent_id=target.agent_id or "unknown", agent_version=target.agent_version,
            attempt=job.attempts,
            runtime_state=(effective_state if converged else (
                "degraded" if payload.runtime_state == "healthy" else payload.runtime_state
            )),
            observed_image_ref=observed_ref, observed_image_digest=observed_digest,
            desired_image_digest=job.image_digest, summary_json=summary,
            report_hash=report_hash, created_at=now,
        )
        db.add(evidence)
        job.lease_token_hash = None
        job.lease_expires_at = None
        job.lease_phase = None
        job.updated_at = now
        if converged:
            job.status = "succeeded"
            job.completed_at = now
            job.last_error = None
            _event(db, job, "reconciliation_converged", "agent",
                   "Read-only reconciliation verified the exact desired image is healthy",
                   details={"evidence_id": evidence.id, "report_hash": report_hash,
                            "observed_image_digest": observed_digest})
        else:
            job.status = "needs_reconciliation"
            job.last_error = "Runtime state is not proven to match the approved immutable deployment. Automatic retry remains blocked."
            _event(db, job, "reconciliation_incomplete", "agent",
                   "Runtime reconciliation did not prove exact desired-state convergence; retry remains blocked",
                   details={"evidence_id": evidence.id, "report_hash": report_hash,
                            "runtime_state": evidence.runtime_state,
                            "observed_image_digest": observed_digest})
        target.last_seen_at = now
        target.status = "connected"
        target.updated_at = now
        db.commit()
        db.refresh(job)
        return {"deployment": deployment_payload(job), "reconciliation": reconciliation_payload(evidence)}

    @app.get("/v1/organizations/{org_id}/previews")
    def list_previews(
        org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(PreviewEnvironment).where(
            PreviewEnvironment.organization_id == org_id,
        ).order_by(PreviewEnvironment.created_at.desc()).limit(100)).all()
        return {"items": [preview_payload(item) for item in rows]}

    @app.post("/v1/organizations/{org_id}/previews/{preview_id}/cleanup", status_code=status.HTTP_202_ACCEPTED)
    def request_preview_cleanup(
        org_id: str, preview_id: str,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        row = db.get(PreviewEnvironment, preview_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Preview environment not found")
        if row.status == "cleaned":
            return preview_payload(row)
        request_preview_cleanup_state(
            db, row, now=utc_now(), actor_type="user", actor_sub=user["sub"],
            message="Preview cleanup requested by an authorized user",
        )
        db.commit()
        db.refresh(row)
        return preview_payload(row)

    @app.post("/v1/internal/previews/close", status_code=status.HTTP_202_ACCEPTED)
    def close_pr_previews(
        payload: PreviewCloseInput,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        from app.security import require_internal_key
        require_internal_key(x_internal_service_key, configured.internal_service_key)
        rows = db.scalars(select(PreviewEnvironment).where(
            PreviewEnvironment.organization_id == payload.organization_id,
            PreviewEnvironment.repository_id == payload.repository_id,
            PreviewEnvironment.pull_request_number == payload.pull_request_number,
            PreviewEnvironment.status.in_(["pending", "active", "failed", "cleanup_failed"]),
        )).all()
        now = utc_now()
        for row in rows:
            request_preview_cleanup_state(
                db, row, now=now, actor_type="system",
                message="Pull request closed; preview cleanup requested",
            )
        db.commit()
        return {"accepted": True, "queued": len(rows), "delivery_id": payload.delivery_id}

    def active_preview_lease(db: Session, target: DeploymentTarget, preview_id: str, lease_token: str) -> PreviewEnvironment:
        row = db.get(PreviewEnvironment, preview_id)
        if row is None or row.target_id != target.id or row.organization_id != target.organization_id:
            raise HTTPException(status_code=404, detail="Preview cleanup job not found")
        supplied = hash_agent_token(lease_token, configured.agent_token_pepper)
        if row.status != "cleaning" or row.lease_token_hash is None or not hmac.compare_digest(row.lease_token_hash, supplied):
            raise HTTPException(status_code=409, detail="Preview cleanup lease is invalid or superseded")
        if row.lease_expires_at is None or _as_utc(row.lease_expires_at) < utc_now():
            raise HTTPException(status_code=409, detail="Preview cleanup lease has expired")
        return row

    @app.post("/v1/agent/previews/{preview_id}/lease")
    def renew_preview_lease(
        preview_id: str, x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        row = active_preview_lease(db, target, preview_id, x_deployment_lease)
        row.lease_expires_at = utc_now() + timedelta(seconds=configured.agent_lease_seconds)
        row.updated_at = utc_now()
        db.commit()
        return {"status": row.status, "lease_expires_at": utc_iso(row.lease_expires_at)}

    @app.post("/v1/agent/previews/{preview_id}/cleanup-result")
    def submit_preview_cleanup(
        preview_id: str, payload: DeployResult,
        x_deployment_lease: str = Header(default=""),
        target: DeploymentTarget = Depends(agent_target), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not x_deployment_lease:
            raise HTTPException(status_code=401, detail="Deployment lease is required")
        row = active_preview_lease(db, target, preview_id, x_deployment_lease)
        row.lease_token_hash = None
        row.lease_expires_at = None
        row.updated_at = utc_now()
        if payload.succeeded:
            row.status = "cleaned"
            row.cleaned_at = utc_now()
            row.last_error = None
        else:
            row.status = "cleanup_failed"
            row.last_error = _safe_text(payload.failure_code or "preview_cleanup_failed", 200)
        job = db.get(Deployment, row.deployment_id)
        if job is not None:
            _event(db, job, "preview_cleanup_completed" if payload.succeeded else "preview_cleanup_failed", "agent",
                   "Preview resources removed" if payload.succeeded else "Preview cleanup failed; manual reconciliation may be required",
                   details={"preview_id": row.id, "output": _safe_text(payload.output, 2000)})
        db.commit()
        db.refresh(row)
        return preview_payload(row)

    @app.get("/internal/metrics")
    def operational_metrics(x_internal_service_key: str = Header(default=""), db: Session = Depends(get_session)):
        supplied = x_internal_service_key.encode("utf-8")
        expected = configured.internal_service_key.encode("utf-8")
        if not expected or not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="Internal service authentication is required")
        from sqlalchemy import func
        deployment_counts = dict(db.execute(
            select(Deployment.status, func.count()).group_by(Deployment.status)
        ).all())
        target_counts = dict(db.execute(
            select(DeploymentTarget.status, func.count()).group_by(DeploymentTarget.status)
        ).all())
        preview_counts = dict(db.execute(
            select(PreviewEnvironment.status, func.count()).group_by(PreviewEnvironment.status)
        ).all())
        now = utc_now()
        oldest_queued = db.scalar(select(func.min(Deployment.created_at)).where(
            Deployment.status.in_(["planning_queued", "deployment_queued", "needs_reconciliation"])
        ))
        connected_agents = db.scalar(select(func.count()).select_from(DeploymentTarget).where(
            DeploymentTarget.status == "connected",
            DeploymentTarget.last_seen_at >= now - timedelta(minutes=2),
        )) or 0
        lines = [
            "# HELP byoc_deployments Number of deployment records by current state.",
            "# TYPE byoc_deployments gauge",
        ]
        for state in sorted(set(deployment_counts) | {"planning_queued", "awaiting_approval", "deployment_queued", "planning", "deploying", "reconciling", "needs_reconciliation", "succeeded", "failed", "cancelled"}):
            lines.append(f'byoc_deployments{{state="{state}"}} {int(deployment_counts.get(state, 0))}')
        lines.extend(["# HELP byoc_targets Number of deployment targets by current state.", "# TYPE byoc_targets gauge"])
        for state in sorted(set(target_counts) | {"connected", "offline", "pending_enrollment", "revoked"}):
            lines.append(f'byoc_targets{{state="{state}"}} {int(target_counts.get(state, 0))}')
        lines.extend(["# HELP byoc_previews Number of preview environments by current state.", "# TYPE byoc_previews gauge"])
        for state in sorted(set(preview_counts) | {"pending", "active", "cleanup_queued", "cleaning", "cleaned", "cleanup_failed"}):
            lines.append(f'byoc_previews{{state="{state}"}} {int(preview_counts.get(state, 0))}')
        age = max(0, int((now - _as_utc(oldest_queued)).total_seconds())) if oldest_queued else 0
        lines.extend([
            "# HELP byoc_connected_agents Agents with a heartbeat in the last 2 minutes.",
            "# TYPE byoc_connected_agents gauge",
            f"byoc_connected_agents {int(connected_agents)}",
            "# HELP byoc_oldest_queued_operation_age_seconds Age of the oldest queued or reconciliation-required deployment.",
            "# TYPE byoc_oldest_queued_operation_age_seconds gauge",
            f"byoc_oldest_queued_operation_age_seconds {age}",
        ])
        return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(_request, exc: IntegrityError):
        return __import__("fastapi").responses.JSONResponse(status_code=409, content={"detail": "A conflicting deployment record already exists"})

    return app


def _event_for_target(db: Session, target: DeploymentTarget, event_type: str, actor_sub: str, message: str) -> None:
    db.add(DeploymentTargetEvent(
        id=f"dtge_{uuid.uuid4().hex}", organization_id=target.organization_id,
        target_id=target.id, event_type=event_type, actor_sub=actor_sub,
        message=message[:1000], details_json={}, created_at=utc_now(),
    ))


def target_payload(row: DeploymentTarget) -> dict[str, Any]:
    current_status = row.status
    if current_status == "connected" and row.last_seen_at is not None:
        last_seen = _as_utc(row.last_seen_at)
        if last_seen and (utc_now() - last_seen).total_seconds() > 150:
            current_status = "offline"
    return {
        "id": row.id, "organization_id": row.organization_id, "name": row.name,
        "runtime_type": row.runtime_type, "description": row.description,
        "status": current_status, "agent_id": row.agent_id, "agent_version": row.agent_version,
        "capabilities": row.capabilities_json or [], "last_seen_at": utc_iso(row.last_seen_at),
        "created_at": utc_iso(row.created_at), "updated_at": utc_iso(row.updated_at),
    }


def deployment_payload(row: Deployment, *, include_output: bool = False) -> dict[str, Any]:
    payload = {
        "id": row.id, "organization_id": row.organization_id, "target_id": row.target_id,
        "pipeline_run_id": row.pipeline_run_id, "application_name": row.application_name,
        "runtime_type": row.runtime_type, "image_ref": row.image_ref,
        "image_digest": row.image_digest, "immutable_image_ref": row.immutable_image_ref,
        "runtime_config": row.runtime_config_json, "status": row.status,
        "plan_hash": row.plan_hash, "plan_summary": row.plan_summary_json,
        "approved_by": row.approval_by_sub, "approved_at": utc_iso(row.approved_at),
        "attempts": row.attempts, "last_error": row.last_error,
        "created_by": row.created_by_sub, "created_at": utc_iso(row.created_at),
        "updated_at": utc_iso(row.updated_at), "completed_at": utc_iso(row.completed_at),
        "rollback_of_deployment_id": row.rollback_of_deployment_id,
        "rollback_to_deployment_id": row.rollback_to_deployment_id,
        "is_preview": bool(row.is_preview), "pull_request_number": row.pull_request_number,
    }
    if include_output:
        payload["plan_output"] = row.plan_output
    return payload


def reconciliation_payload(row: DeploymentReconciliationEvidence) -> dict[str, Any]:
    return {
        "id": row.id, "deployment_id": row.deployment_id, "target_id": row.target_id,
        "agent_id": row.agent_id, "agent_version": row.agent_version,
        "attempt": row.attempt, "runtime_state": row.runtime_state,
        "observed_image_ref": row.observed_image_ref,
        "observed_image_digest": row.observed_image_digest,
        "desired_image_digest": row.desired_image_digest,
        "summary": row.summary_json, "report_hash": row.report_hash,
        "created_at": utc_iso(row.created_at),
    }


def preview_payload(row: PreviewEnvironment) -> dict[str, Any]:
    return {
        "id": row.id, "organization_id": row.organization_id, "target_id": row.target_id,
        "deployment_id": row.deployment_id, "repository_id": row.repository_id,
        "pull_request_number": row.pull_request_number, "preview_key": row.preview_key,
        "status": row.status, "expires_at": utc_iso(row.expires_at),
        "preview_ttl_hours": row.preview_ttl_hours,
        "cleanup_requested_at": utc_iso(row.cleanup_requested_at),
        "attempts": row.attempts, "last_error": row.last_error,
        "created_at": utc_iso(row.created_at), "updated_at": utc_iso(row.updated_at),
        "cleaned_at": utc_iso(row.cleaned_at),
    }


def event_payload(row: DeploymentEvent) -> dict[str, Any]:
    return {
        "id": row.id, "event_type": row.event_type, "actor_type": row.actor_type,
        "actor_sub": row.actor_sub, "message": row.message,
        "details": row.details_json, "created_at": utc_iso(row.created_at),
    }


app = create_app()
