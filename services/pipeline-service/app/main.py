from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from contextlib import asynccontextmanager
from typing import Any, Callable

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import (
    GitHubEventInbox, PipelineConfig, PipelineLog, PipelineRun, PipelinePreviewEventOutbox,
    RegistryConnection, apply_migrations, build_engine, utc_iso, utc_now,
)
from app.schemas import GitHubBuildEvent, ManualRunInput, PipelineConfigInput, RegistryCreate
from app.security import (
    SecretCipher, remote_entitlement_checker, remote_membership_checker,
    require_internal_key, validate_registry_host, validate_repository_prefix,
)

MembershipChecker = Callable[[str, str], dict[str, Any] | None]
EntitlementChecker = Callable[[str], dict[str, Any]]



def create_app(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
    membership_checker: MembershipChecker | None = None,
    entitlement_checker: EntitlementChecker | None = None,
    github_requester: Callable[..., dict] | None = None,
) -> FastAPI:
    configured = settings or Settings.from_env()
    engine = build_engine(database_url or configured.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    cipher = SecretCipher(configured)

    def member(org_id: str, sub: str) -> dict[str, Any] | None:
        if membership_checker:
            return membership_checker(org_id, sub)
        return remote_membership_checker(configured.organization_service_url, configured.internal_service_key, org_id, sub)

    def entitlement(org_id: str) -> dict[str, Any]:
        if entitlement_checker:
            result = entitlement_checker(org_id)
            if not result.get("is_active"):
                raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
            if not result.get("features", {}).get("build_pipelines", False):
                raise HTTPException(status_code=403, detail="Build pipelines are not included in this entitlement")
            return result
        return remote_entitlement_checker(configured.entitlements_url, configured.internal_service_key, org_id)

    def github_request(method: str, path: str, *, params: dict | None = None) -> dict:
        if github_requester:
            return github_requester(method, path, params=params)
        try:
            response = httpx.request(
                method,
                f"{configured.github_integration_url}{path}",
                params=params,
                headers={"X-Internal-Service-Key": configured.internal_service_key},
                timeout=15.0,
            )
        except httpx.RequestError as exc:
            raise HTTPException(status_code=503, detail="GitHub integration is temporarily unavailable") from exc
        if response.status_code == 404:
            raise HTTPException(status_code=404, detail="Selected GitHub repository was not found")
        if response.status_code != 200:
            raise HTTPException(status_code=503, detail="GitHub integration rejected the repository operation")
        payload = response.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=502, detail="GitHub integration returned an invalid response")
        return payload

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        apply_migrations(engine)
        configured.validate()
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Build Pipeline Service",
        version="0.12.0",
        description="Organization-scoped build pipelines, run history, registry connections and worker coordination.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_local = SessionLocal
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in __import__("os").getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if item.strip()],
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Internal-Service-Key"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="pipeline-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def require_access(org_id: str, user: dict, *, admin_only: bool = False, paid: bool = True) -> str:
        record = member(org_id, user["sub"])
        role = record.get("role") if isinstance(record, dict) else None
        if role is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if role not in {"owner", "admin", "developer", "viewer"}:
            raise HTTPException(status_code=403, detail="Organization role is not recognized")
        if admin_only and role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only organization owners or admins can manage this resource")
        # Pipeline configurations, run details, logs and SBOMs may expose private
        # repository/build data. Require the paid feature for reads and writes alike.
        if paid:
            entitlement(org_id)
        if role == "viewer" and not admin_only:
            return role
        return role

    def require_mutation_role(role: str) -> None:
        if role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="A developer or organization administrator role is required")

    def verify_selected_repository(org_id: str, repo_id: str) -> dict:
        repository = github_request(
            "GET", f"/v1/internal/organizations/{org_id}/repositories/{repo_id}"
        )
        if repository.get("installation_status") != "connected":
            raise HTTPException(
                status_code=409,
                detail="The GitHub App installation is not connected. Reconnect it before configuring or running pipelines.",
            )
        return repository

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "build-pipeline-service", "version": "0.12.0", "executor": configured.executor}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        from sqlalchemy import text as sql_text
        try:
            with engine.connect() as connection:
                connection.execute(sql_text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Pipeline database is not ready") from exc
        return {"status": "ready", "service": "build-pipeline-service", "version": "0.12.0"}

    @app.get("/v1/organizations/{org_id}/pipelines/configs")
    def list_configs(
        org_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(PipelineConfig).where(
            PipelineConfig.organization_id == org_id
        ).order_by(PipelineConfig.updated_at.desc())).all()
        return {"items": [config_payload(row) for row in rows]}

    @app.put("/v1/organizations/{org_id}/repositories/{repository_id}/pipeline-config")
    def upsert_config(
        org_id: str,
        repository_id: str,
        payload: PipelineConfigInput,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user)
        require_mutation_role(role)
        repository = verify_selected_repository(org_id, repository_id)
        if repository.get("selected") is not True or repository.get("available") is not True:
            raise HTTPException(status_code=409, detail="Select this available repository in GitHub integrations before enabling pipelines")
        registry = None
        if payload.registry_id:
            registry = db.get(RegistryConnection, payload.registry_id)
            if registry is None or registry.organization_id != org_id:
                raise HTTPException(status_code=404, detail="Registry connection not found")
        if payload.enabled and configured.executor == "buildkit" and registry is None:
            raise HTTPException(status_code=422, detail="A registry connection is required for real image builds")

        row = db.scalar(select(PipelineConfig).where(
            PipelineConfig.organization_id == org_id,
            PipelineConfig.repository_id == repository_id,
        ))
        now = utc_now()
        if row is None:
            row = PipelineConfig(
                id=f"pcfg_{uuid.uuid4().hex}", organization_id=org_id,
                repository_id=repository_id,
                installation_id=str(repository["installation_id"]),
                repository_full_name=str(repository["full_name"]),
                created_by_sub=user["sub"], created_at=now, updated_at=now,
            )
            db.add(row)
        row.installation_id = str(repository["installation_id"])
        row.repository_full_name = str(repository["full_name"])
        row.enabled = payload.enabled
        row.dockerfile_path = payload.dockerfile_path
        row.context_path = payload.context_path
        row.test_target = payload.test_target
        row.default_branch = str(repository.get("default_branch") or "main")
        row.branch_allowlist_json = payload.branches or [row.default_branch]
        row.trigger_push = payload.trigger_push
        row.trigger_pull_request = payload.trigger_pull_request
        row.registry_id = payload.registry_id
        row.updated_at = now
        db.commit()
        db.refresh(row)
        return config_payload(row)

    @app.post("/v1/organizations/{org_id}/registries", status_code=status.HTTP_201_CREATED)
    def create_registry(
        org_id: str,
        payload: RegistryCreate,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user)
        require_mutation_role(role)
        try:
            host = validate_registry_host(payload.registry_host)
            prefix = validate_repository_prefix(payload.repository_prefix)
            connection_id = f"reg_{uuid.uuid4().hex}"
            encrypted = cipher.encrypt(payload.password, organization_id=org_id, secret_id=connection_id)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        now = utc_now()
        row = RegistryConnection(
            id=connection_id, organization_id=org_id, name=payload.name.strip(),
            registry_host=host, repository_prefix=prefix, username=payload.username,
            password_ciphertext=encrypted, created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="A registry connection with this name already exists") from exc
        return registry_payload(row)

    @app.get("/v1/organizations/{org_id}/registries")
    def list_registries(
        org_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(RegistryConnection).where(
            RegistryConnection.organization_id == org_id
        ).order_by(RegistryConnection.created_at.desc())).all()
        return {"items": [registry_payload(row) for row in rows]}

    @app.delete("/v1/organizations/{org_id}/registries/{registry_id}")
    def delete_registry(
        org_id: str,
        registry_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, str]:
        role = require_access(org_id, user)
        require_mutation_role(role)
        row = db.get(RegistryConnection, registry_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Registry connection not found")
        used = db.scalar(select(PipelineConfig.id).where(PipelineConfig.registry_id == registry_id).limit(1))
        if used:
            raise HTTPException(status_code=409, detail="This registry is used by a pipeline configuration. Change that configuration first.")
        db.delete(row)
        db.commit()
        return {"status": "deleted"}

    @app.post("/v1/organizations/{org_id}/repositories/{repository_id}/pipeline-runs", status_code=status.HTTP_202_ACCEPTED)
    def trigger_run(
        org_id: str,
        repository_id: str,
        payload: ManualRunInput,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user)
        require_mutation_role(role)
        config = db.scalar(select(PipelineConfig).where(
            PipelineConfig.organization_id == org_id,
            PipelineConfig.repository_id == repository_id,
        ))
        if config is None or not config.enabled:
            raise HTTPException(status_code=409, detail="Configure and enable this repository's pipeline first")
        verify_selected_repository(org_id, repository_id)
        branch = payload.branch or config.default_branch
        if branch not in (config.branch_allowlist_json or [config.default_branch]):
            raise HTTPException(status_code=422, detail="The requested branch is not included in this pipeline's allowlist")
        resolved = github_request(
            "GET", f"/v1/internal/organizations/{org_id}/repositories/{repository_id}/resolve-ref",
            params={"ref": branch},
        )
        sha = resolved.get("commit_sha", "")
        if not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha):
            raise HTTPException(status_code=502, detail="GitHub returned an invalid commit identifier")
        now = utc_now()
        row = PipelineRun(
            id=f"prun_{uuid.uuid4().hex}", config_id=config.id,
            organization_id=org_id, repository_id=repository_id,
            repository_full_name=config.repository_full_name, delivery_id=None,
            event_type="manual", event_action="manual", branch_name=branch,
            commit_sha=sha.lower(), pull_request_number=None,
            status="queued", stage="queued", triggered_by_sub=user["sub"],
            created_at=now, started_at=None, finished_at=None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return run_payload(row)

    @app.get("/v1/organizations/{org_id}/pipeline-runs")
    def list_runs(
        org_id: str,
        repository_id: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=100),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        query = select(PipelineRun).where(PipelineRun.organization_id == org_id)
        if repository_id:
            query = query.where(PipelineRun.repository_id == repository_id)
        rows = db.scalars(query.order_by(PipelineRun.created_at.desc()).limit(limit)).all()
        return {"items": [run_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/pipeline-runs/{run_id}")
    def get_run(
        org_id: str,
        run_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.get(PipelineRun, run_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Pipeline run not found")
        return run_payload(row)

    @app.post("/v1/organizations/{org_id}/pipeline-runs/{run_id}/retry", status_code=status.HTTP_202_ACCEPTED)
    def retry_run(
        org_id: str,
        run_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user)
        require_mutation_role(role)
        original = db.get(PipelineRun, run_id)
        if original is None or original.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Pipeline run not found")
        if original.status not in {"failed", "simulated"}:
            raise HTTPException(status_code=409, detail="Only failed or simulated runs can be retried")
        config = db.get(PipelineConfig, original.config_id)
        if config is None or not config.enabled:
            raise HTTPException(status_code=409, detail="The pipeline configuration is no longer enabled")
        now = utc_now()
        retry = PipelineRun(
            id=f"prun_{uuid.uuid4().hex}", config_id=original.config_id,
            organization_id=original.organization_id, repository_id=original.repository_id,
            repository_full_name=original.repository_full_name, delivery_id=None,
            event_type="manual_retry", event_action="retry", branch_name=original.branch_name,
            commit_sha=original.commit_sha, pull_request_number=original.pull_request_number,
            status="queued", stage="queued", triggered_by_sub=user["sub"],
            created_at=now, started_at=None, finished_at=None,
        )
        db.add(retry)
        db.commit()
        db.refresh(retry)
        return run_payload(retry)

    @app.get("/v1/organizations/{org_id}/pipeline-runs/{run_id}/logs")
    def get_logs(
        org_id: str,
        run_id: str,
        after: int = Query(default=0, ge=0),
        limit: int = Query(default=500, ge=1, le=1000),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        run = db.get(PipelineRun, run_id)
        if run is None or run.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Pipeline run not found")
        rows = db.scalars(select(PipelineLog).where(
            PipelineLog.run_id == run_id, PipelineLog.sequence > after
        ).order_by(PipelineLog.sequence.asc()).limit(limit)).all()
        return {"items": [{
            "sequence": row.sequence, "level": row.level, "stage": row.stage,
            "message": row.message, "created_at": utc_iso(row.created_at),
        } for row in rows]}

    @app.get("/v1/internal/organizations/{org_id}/pipeline-runs/{run_id}/artifact")
    def get_internal_artifact(
        org_id: str, run_id: str,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_internal_key(x_internal_service_key, configured.internal_service_key)
        row = db.get(PipelineRun, run_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Pipeline artifact not found")
        if row.status != "succeeded" or not row.image_ref or not row.image_digest:
            raise HTTPException(status_code=409, detail="Pipeline run has no deployable image")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", row.image_digest):
            raise HTTPException(status_code=409, detail="Pipeline artifact digest is invalid")
        if configured.app_env == "production":
            if not row.sbom_cyclonedx_json or not re.fullmatch(r"[0-9a-f]{64}", str(row.sbom_sha256 or "")):
                raise HTTPException(status_code=409, detail="Pipeline artifact is missing its required CycloneDX SBOM")
            try:
                sbom_value = json.loads(row.sbom_cyclonedx_json)
                canonical_sbom = json.dumps(sbom_value, sort_keys=True, separators=(",", ":"))
                actual_sbom_hash = hashlib.sha256(canonical_sbom.encode("utf-8")).hexdigest()
            except (TypeError, ValueError):
                raise HTTPException(status_code=409, detail="Pipeline artifact SBOM is invalid")
            if not isinstance(sbom_value, dict):
                raise HTTPException(status_code=409, detail="Pipeline artifact SBOM is invalid")
            if sbom_value.get("bomFormat") != "CycloneDX" or not hmac.compare_digest(actual_sbom_hash, row.sbom_sha256):
                raise HTTPException(status_code=409, detail="Pipeline artifact SBOM integrity validation failed")
            provenance = row.build_provenance_json or {}
            if not isinstance(provenance, dict) or provenance.get("schema_version") != "byoc.build-provenance.v1":
                raise HTTPException(status_code=409, detail="Pipeline artifact build provenance is missing or invalid")
            provenance_artifact = provenance.get("artifact") if isinstance(provenance.get("artifact"), dict) else {}
            provenance_source = provenance.get("source") if isinstance(provenance.get("source"), dict) else {}
            provenance_sbom = provenance.get("sbom") if isinstance(provenance.get("sbom"), dict) else {}
            if provenance_artifact.get("digest") != row.image_digest or provenance_source.get("commit_sha") != row.commit_sha or provenance_source.get("repository") != row.repository_full_name or provenance_sbom.get("sha256") != row.sbom_sha256:
                raise HTTPException(status_code=409, detail="Pipeline artifact provenance does not match the image, source commit, repository or SBOM")
        return {
            "id": row.id, "organization_id": row.organization_id,
            "repository_id": row.repository_id, "repository_full_name": row.repository_full_name,
            "event_type": row.event_type, "event_action": row.event_action,
            "pull_request_number": row.pull_request_number,
            "commit_sha": row.commit_sha, "status": row.status,
            "image_ref": row.image_ref, "image_digest": row.image_digest,
            "sbom_sha256": row.sbom_sha256,
            "provenance": row.build_provenance_json or {},
        }

    @app.get("/v1/organizations/{org_id}/pipeline-runs/{run_id}/sbom")
    def get_sbom(
        org_id: str, run_id: str,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> Any:
        require_access(org_id, user)
        row = db.get(PipelineRun, run_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Pipeline run not found")
        if row.status != "succeeded" or not row.sbom_cyclonedx_json:
            raise HTTPException(status_code=404, detail="SBOM is not available for this run")
        return __import__("fastapi").responses.Response(
            content=row.sbom_cyclonedx_json, media_type="application/vnd.cyclonedx+json",
            headers={"Content-Disposition": f'attachment; filename="{run_id}.cdx.json"', "Cache-Control": "no-store"},
        )

    @app.post("/v1/internal/github-events", status_code=status.HTTP_202_ACCEPTED)
    def accept_github_event(
        payload: GitHubBuildEvent,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_internal_key(x_internal_service_key, configured.internal_service_key)
        existing = db.get(GitHubEventInbox, payload.delivery_id)
        if existing is not None:
            return {"accepted": True, "duplicate": True, "result": existing.result}
        config = db.scalar(select(PipelineConfig).where(
            PipelineConfig.organization_id == payload.organization_id,
            PipelineConfig.repository_id == payload.repository_id,
        ))
        result = "ignored_pipeline_not_enabled"
        now = utc_now()
        if config is not None:
            if payload.repository_full_name.casefold() != config.repository_full_name.casefold():
                raise HTTPException(status_code=409, detail="Webhook repository identity does not match the configured repository")
            if payload.event_type == "pull_request" and payload.action == "closed" and payload.pull_request_number:
                # PR close is a cleanup signal, not a build. Persist it to an outbox
                # so deployment cleanup retries independently of webhook delivery.
                close_payload = {
                    "delivery_id": payload.delivery_id,
                    "organization_id": payload.organization_id,
                    "repository_id": payload.repository_id,
                    "pull_request_number": payload.pull_request_number,
                }
                db.add(PipelinePreviewEventOutbox(
                    delivery_id=payload.delivery_id,
                    organization_id=payload.organization_id,
                    payload_json=close_payload,
                    status="pending", attempts=0, available_at=now,
                    claimed_until=None, delivered_at=None, last_error=None, created_at=now,
                ))
                result = "preview_cleanup_queued"
            elif config.enabled:
                # GitHub webhooks arrive with an internal service credential, so
                # they must independently re-check the paid entitlement before
                # queueing billable work. Preview-close cleanup above remains allowed
                # so existing resources can still be removed after cancellation.
                try:
                    entitlement(payload.organization_id)
                except HTTPException as exc:
                    if exc.status_code in {402, 403}:
                        result = "ignored_inactive_subscription"
                    else:
                        raise
                else:
                    is_push = payload.event_type == "push" and config.trigger_push
                    is_pr = payload.event_type == "pull_request" and config.trigger_pull_request and payload.action in {"opened", "synchronize", "reopened"}
                    # Fork PRs are intentionally blocked in this milestone. Their source
                    # belongs to a different GitHub repository/installation and requires a
                    # separate explicit authorization and threat-modelled checkout flow.
                    same_repository_pr = not is_pr or str(payload.head_repository_id or "") == payload.repository_id
                    target_branch = payload.base_branch if is_pr else payload.branch_name
                    allowed_branches = config.branch_allowlist_json or [config.default_branch]
                    branch_allowed = target_branch in allowed_branches
                    if (is_push or is_pr) and same_repository_pr and branch_allowed:
                        run = PipelineRun(
                            id=f"prun_{uuid.uuid4().hex}", config_id=config.id,
                            organization_id=payload.organization_id, repository_id=payload.repository_id,
                            repository_full_name=payload.repository_full_name, delivery_id=payload.delivery_id,
                            event_type=payload.event_type, event_action=payload.action,
                            branch_name=payload.branch_name, commit_sha=payload.commit_sha.lower(),
                            pull_request_number=payload.pull_request_number,
                            status="queued", stage="queued", triggered_by_sub="github-webhook",
                            created_at=now, started_at=None, finished_at=None,
                        )
                        db.add(run)
                        result = "pipeline_run_queued"
                    else:
                        result = "ignored_fork_pr" if is_pr and not same_repository_pr else "ignored_trigger_or_branch_filter"
        db.add(GitHubEventInbox(
            delivery_id=payload.delivery_id, organization_id=payload.organization_id,
            repository_id=payload.repository_id, received_at=now, result=result,
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"accepted": True, "duplicate": True, "result": "already_recorded"}
        return {"accepted": True, "duplicate": False, "result": result}

    return app


def config_payload(row: PipelineConfig) -> dict[str, Any]:
    return {
        "id": row.id, "organization_id": row.organization_id,
        "repository_id": row.repository_id, "repository_full_name": row.repository_full_name,
        "enabled": row.enabled, "dockerfile_path": row.dockerfile_path,
        "context_path": row.context_path, "test_target": row.test_target, "default_branch": row.default_branch,
        "branches": row.branch_allowlist_json or [], "trigger_push": row.trigger_push,
        "trigger_pull_request": row.trigger_pull_request, "registry_id": row.registry_id,
        "updated_at": utc_iso(row.updated_at),
    }


def registry_payload(row: RegistryConnection) -> dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "registry_host": row.registry_host,
        "repository_prefix": row.repository_prefix, "username": row.username,
        "secret_configured": True, "created_at": utc_iso(row.created_at),
    }


def run_payload(row: PipelineRun) -> dict[str, Any]:
    return {
        "id": row.id, "organization_id": row.organization_id,
        "repository_id": row.repository_id, "repository_full_name": row.repository_full_name,
        "event_type": row.event_type, "event_action": row.event_action,
        "branch_name": row.branch_name, "commit_sha": row.commit_sha,
        "pull_request_number": row.pull_request_number, "status": row.status,
        "stage": row.stage, "image_ref": row.image_ref, "image_digest": row.image_digest,
        "failure_code": row.failure_code, "failure_message": row.failure_message,
        "attempts": row.attempts, "created_at": utc_iso(row.created_at),
        "started_at": utc_iso(row.started_at), "finished_at": utc_iso(row.finished_at),
        "sbom_sha256": row.sbom_sha256,
        "has_sbom": bool(row.sbom_cyclonedx_json),
        "has_build_provenance": bool(row.build_provenance_json),
    }


app = create_app()
