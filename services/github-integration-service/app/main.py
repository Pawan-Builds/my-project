from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from app.config import GitHubSettings
from app.db import (
    Base,
    GitHubBuildEventOutbox,
    GitHubInstallState,
    GitHubInstallation,
    GitHubRepository,
    GitHubRepositoryEvent,
    GitHubWebhookDelivery,
    build_engine,
    utc_iso,
    utc_now,
)
from app.github_api import GitHubApiError, GitHubAppClient

MembershipChecker = Callable[[str, str], dict[str, Any] | None]
EntitlementChecker = Callable[[str], dict[str, Any]]


class RepositorySelection(BaseModel):
    selected: bool


class ProvisioningPullRequestFile(BaseModel):
    path: str = Field(min_length=1, max_length=300)
    content: str = Field(max_length=150_000)


class ProvisioningPullRequest(BaseModel):
    repository_id: str = Field(min_length=1, max_length=32, pattern=r"^\d+$")
    base_branch: str = Field(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._/-]+$")
    branch_name: str = Field(min_length=1, max_length=255, pattern=r"^byoc/provisioning/pstk_[0-9a-f]{32}/pdlv_[0-9a-f]{32}$")
    title: str = Field(min_length=5, max_length=120)
    body: str = Field(min_length=10, max_length=5000)
    files: list[ProvisioningPullRequestFile] = Field(min_length=1, max_length=20)


def remote_membership_checker(org_id: str, subject: str) -> dict[str, Any] | None:
    base = os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/")
    key = os.getenv("INTERNAL_SERVICE_KEY", "")
    if not key:
        raise HTTPException(status_code=503, detail="Internal service authentication is not configured")
    try:
        response = httpx.get(
            f"{base}/v1/internal/organizations/{org_id}/members/{subject}",
            headers={"X-Internal-Service-Key": key},
            timeout=3.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Organization service is temporarily unavailable") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify organization membership")
    data = response.json()
    return data if isinstance(data, dict) else None


def remote_entitlement_checker(org_id: str) -> dict[str, Any]:
    base = os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/")
    key = os.getenv("INTERNAL_SERVICE_KEY", "")
    if not key:
        raise HTTPException(status_code=503, detail="Internal service authentication is not configured")
    try:
        response = httpx.get(
            f"{base}/v1/entitlements/{org_id}",
            headers={"X-Internal-Service-Key": key},
            timeout=3.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Entitlements service is temporarily unavailable") from exc
    if response.status_code == 404:
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify product entitlement")
    data = response.json()
    if not data.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if not data.get("features", {}).get("github_integration"):
        raise HTTPException(status_code=403, detail="GitHub integration is not included in this entitlement")
    return data


def _normalize_role(membership: dict[str, Any] | None) -> str | None:
    if not membership:
        return None
    role = membership.get("role")
    return role if isinstance(role, str) else None


def _require_membership(
    checker: MembershipChecker, org_id: str, user_sub: str, *, admin_only: bool = False
) -> str:
    membership = checker(org_id, user_sub)
    role = _normalize_role(membership)
    if role is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if admin_only and role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only organization owners or admins can manage GitHub installations")
    if role not in {"owner", "admin", "developer", "viewer"}:
        raise HTTPException(status_code=403, detail="Organization role is not recognized")
    return role


def _state_hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def verify_webhook_signature(body: bytes, signature: str, secret: str) -> bool:
    if not signature.startswith("sha256=") or not secret:
        return False
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(f"sha256={digest}", signature)


def _repo_payload(repo: GitHubRepository) -> dict[str, Any]:
    return {
        "repository_id": repo.repository_id,
        "installation_id": repo.installation_id,
        "owner": repo.owner_login,
        "name": repo.name,
        "full_name": repo.full_name,
        "html_url": repo.html_url,
        "private": repo.private,
        "archived": repo.archived,
        "default_branch": repo.default_branch,
        "language": repo.language,
        "description": repo.description,
        "selected": repo.selected,
        "available": repo.available,
        "scan_status": repo.scan_status,
        "detected_files": repo.detected_files_json,
        "detected_technologies": repo.detected_technologies_json,
        "last_scanned_at": utc_iso(repo.last_scanned_at),
    }


def _installation_payload(installation: GitHubInstallation, repo_count: int) -> dict[str, Any]:
    return {
        "installation_id": installation.installation_id,
        "organization_id": installation.organization_id,
        "account_login": installation.account_login,
        "account_type": installation.account_type,
        "repository_selection": installation.repository_selection,
        "status": installation.status,
        "permissions": installation.permissions_json,
        "repository_count": repo_count,
        "created_at": utc_iso(installation.created_at),
        "updated_at": utc_iso(installation.updated_at),
    }


def _upsert_repositories(
    db: Session,
    installation: GitHubInstallation,
    repos: list[dict[str, Any]],
) -> None:
    now = utc_now()
    for item in repos:
        repo_id_raw = item.get("id")
        owner = item.get("owner") or {}
        if repo_id_raw is None or not isinstance(owner, dict):
            continue
        repository_id = str(repo_id_raw)
        owner_login = str(owner.get("login") or "unknown")
        name = str(item.get("name") or "unknown")
        row = db.scalar(
            select(GitHubRepository).where(
                GitHubRepository.organization_id == installation.organization_id,
                GitHubRepository.repository_id == repository_id,
            )
        )
        if row is None:
            row = GitHubRepository(
                id=f"ghrepo_{repository_id}_{hashlib.sha1(installation.organization_id.encode()).hexdigest()[:8]}",
                repository_id=repository_id,
                organization_id=installation.organization_id,
                installation_id=installation.installation_id,
                owner_login=owner_login,
                name=name,
                full_name=str(item.get("full_name") or f"{owner_login}/{name}"),
                html_url=str(item.get("html_url") or ""),
                private=bool(item.get("private", True)),
                archived=bool(item.get("archived", False)),
                default_branch=str(item.get("default_branch") or "main"),
                language=item.get("language") if isinstance(item.get("language"), str) else None,
                description=item.get("description") if isinstance(item.get("description"), str) else None,
                selected=False,
                available=True,
                created_at=now,
                updated_at=now,
            )
            db.add(row)
        else:
            row.installation_id = installation.installation_id
            row.owner_login = owner_login
            row.name = name
            row.full_name = str(item.get("full_name") or f"{owner_login}/{name}")
            row.html_url = str(item.get("html_url") or row.html_url)
            row.private = bool(item.get("private", row.private))
            row.archived = bool(item.get("archived", row.archived))
            row.default_branch = str(item.get("default_branch") or row.default_branch)
            row.language = item.get("language") if isinstance(item.get("language"), str) else row.language
            row.description = item.get("description") if isinstance(item.get("description"), str) else row.description
            row.available = True
            row.updated_at = now


def _detect_repository_technologies(paths: list[str]) -> tuple[list[str], list[str]]:
    recognized_names = {
        "dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml",
        "package.json", "pyproject.toml", "requirements.txt", "go.mod", "pom.xml", "build.gradle",
        "chart.yaml", "kustomization.yaml", "terraform.tf", "main.tf", "pulumi.yaml",
    }
    detected_files = sorted({path for path in paths if path.rsplit("/", 1)[-1].lower() in recognized_names})[:200]
    technologies: set[str] = set()
    lower_paths = [path.lower() for path in paths]
    if any(path.rsplit("/", 1)[-1] == "dockerfile" for path in lower_paths):
        technologies.add("docker")
    if any(path.rsplit("/", 1)[-1] in {"compose.yml", "compose.yaml", "docker-compose.yml", "docker-compose.yaml"} for path in lower_paths):
        technologies.add("docker-compose")
    if any(path.endswith(("chart.yaml", "kustomization.yaml")) or "/k8s/" in f"/{path}/" or "/kubernetes/" in f"/{path}/" for path in lower_paths):
        technologies.add("kubernetes")
    if any(path.endswith("chart.yaml") for path in lower_paths):
        technologies.add("helm")
    if any(path.endswith("package.json") for path in lower_paths):
        technologies.add("nodejs")
    if any(path.endswith(("pyproject.toml", "requirements.txt")) for path in lower_paths):
        technologies.add("python")
    if any(path.endswith("go.mod") for path in lower_paths):
        technologies.add("go")
    if any(path.endswith(("main.tf", "terraform.tf")) or path.endswith(".tf") for path in lower_paths):
        technologies.add("terraform")
    if any(path.startswith(".github/workflows/") for path in lower_paths):
        technologies.add("github-actions")
    return detected_files, sorted(technologies)


async def _build_event_outbox_dispatcher(SessionLocal, configured: GitHubSettings) -> None:
    """Retryable outbox publisher; GitHub webhook acknowledgement is independent of build-service uptime."""
    if not configured.pipeline_service_url or not configured.internal_service_key:
        return
    target = configured.pipeline_service_url + "/v1/internal/github-events"
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
        while True:
            claimed_id = None
            payload = None
            now = utc_now()
            with SessionLocal() as db:
                row = db.scalar(select(GitHubBuildEventOutbox).where(
                    ((GitHubBuildEventOutbox.status == "pending") & (GitHubBuildEventOutbox.available_at <= now))
                    | ((GitHubBuildEventOutbox.status == "claimed") & (GitHubBuildEventOutbox.claimed_until < now))
                ).order_by(GitHubBuildEventOutbox.created_at.asc()).with_for_update(skip_locked=True).limit(1))
                if row is not None:
                    row.status = "claimed"
                    row.attempts += 1
                    row.claimed_until = now + timedelta(seconds=60)
                    claimed_id = row.delivery_id
                    payload = dict(row.payload_json)
                    db.commit()
            if claimed_id is None:
                await asyncio.sleep(2.0)
                continue
            try:
                response = await client.post(
                    target,
                    json=payload,
                    headers={"X-Internal-Service-Key": configured.internal_service_key},
                )
                if response.status_code not in {200, 202}:
                    raise RuntimeError(f"pipeline service returned HTTP {response.status_code}")
                with SessionLocal() as db:
                    row = db.get(GitHubBuildEventOutbox, claimed_id)
                    if row is not None:
                        row.status = "delivered"
                        row.delivered_at = utc_now()
                        row.claimed_until = None
                        row.last_error = None
                        db.commit()
            except Exception as exc:
                with SessionLocal() as db:
                    row = db.get(GitHubBuildEventOutbox, claimed_id)
                    if row is not None:
                        delay = min(3600, 2 ** min(row.attempts, 10))
                        row.status = "pending"
                        row.available_at = utc_now() + timedelta(seconds=delay)
                        row.claimed_until = None
                        row.last_error = type(exc).__name__[:500]
                        db.commit()
                await asyncio.sleep(0.2)


def create_app(
    database_url: str | None = None,
    *,
    settings: GitHubSettings | None = None,
    membership_checker: MembershipChecker = remote_membership_checker,
    entitlement_checker: EntitlementChecker = remote_entitlement_checker,
    github_client: Any | None = None,
) -> FastAPI:
    configured = settings or GitHubSettings.from_env()
    engine = build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(bind=engine)
        dispatcher_task = None
        if configured.pipeline_service_url and configured.internal_service_key:
            dispatcher_task = asyncio.create_task(_build_event_outbox_dispatcher(SessionLocal, configured))
        try:
            yield
        finally:
            if dispatcher_task is not None:
                dispatcher_task.cancel()
                try:
                    await dispatcher_task
                except asyncio.CancelledError:
                    pass
            engine.dispose()

    app = FastAPI(
        title="BYOC GitHub Integration Service",
        version="0.1.0",
        description="Organization-scoped GitHub App installation, repository discovery and signed webhook intake.",
        lifespan=lifespan,
    )
    app.state.membership_checker = membership_checker
    app.state.entitlement_checker = entitlement_checker
    app.state.github_client = github_client or GitHubAppClient(configured)
    app.state.settings = configured
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin.strip() for origin in configured.cors_origins.split(",") if origin.strip()],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-GitHub-Event", "X-GitHub-Delivery", "X-Hub-Signature-256"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="github-integration-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def require_access(org_id: str, user: dict, *, admin_only: bool = False, require_paid: bool = True) -> str:
        role = _require_membership(app.state.membership_checker, org_id, user["sub"], admin_only=admin_only)
        # Repository names, branch metadata and installation state are private
        # customer data; protect reads as well as writes with the same entitlement.
        if require_paid:
            entitlement = app.state.entitlement_checker(org_id)
            if not entitlement.get("is_active"):
                raise HTTPException(status_code=402, detail="An active paid subscription is required for GitHub integration")
            if not entitlement.get("features", {}).get("github_integration", False):
                raise HTTPException(status_code=403, detail="GitHub integration is not included in this plan")
        return role

    def callback_redirect(result: str, *, org_id: str | None = None) -> RedirectResponse:
        params = {"github": result}
        if org_id:
            params["org_id"] = org_id
        return RedirectResponse(
            f"{configured.dashboard_callback_url}?{urlencode(params)}",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "github-integration-service",
            "github_app_configured": bool(configured.app_id and configured.app_slug),
            "webhooks_configured": bool(configured.webhook_secret),
        }

    @app.get("/ready")
    def readiness() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="github-integration-service database is not ready") from exc
        return {"status": "ready", "service": "github-integration-service"}

    @app.post("/v1/organizations/{org_id}/github/install-url")
    def create_install_url(
        org_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, str]:
        require_access(org_id, user, admin_only=True, require_paid=True)
        try:
            configured.require_app_configuration()
        except (RuntimeError, OSError, ValueError) as exc:
            raise HTTPException(status_code=503, detail="GitHub App integration is not configured by the platform") from exc

        raw_state = secrets.token_urlsafe(32)
        now = utc_now()
        state = GitHubInstallState(
            state_hash=_state_hash(raw_state),
            organization_id=org_id,
            initiated_by_sub=user["sub"],
            created_at=now,
            expires_at=now + timedelta(seconds=max(60, min(configured.state_ttl_seconds, 1800))),
        )
        db.add(state)
        db.commit()
        return {"install_url": f"{configured.install_page_url}?{urlencode({'state': raw_state})}", "expires_in_seconds": str(configured.state_ttl_seconds)}

    @app.get("/v1/github/setup-callback")
    def github_install_setup_callback(
        state: str = "",
        installation_id: str = "",
        setup_action: str = "install",
        db: Session = Depends(get_session),
    ) -> RedirectResponse:
        """Handle the GitHub App Setup URL, then start a separate OAuth+PKCE flow.

        GitHub's Setup URL and OAuth callback are distinct. The installation ID
        is verified with the App JWT here, but is not linked to a BYOC org until
        the installing GitHub user completes OAuth and proves access to it.
        """
        if not state or not installation_id.isdigit() or setup_action not in {"install", "update"}:
            return callback_redirect("invalid_callback")
        try:
            configured.require_app_configuration()
        except (RuntimeError, OSError, ValueError):
            return callback_redirect("not_configured")

        state_hash = _state_hash(state)
        state_row = db.scalar(
            select(GitHubInstallState).where(GitHubInstallState.state_hash == state_hash)
        )
        now = utc_now()
        if state_row is None or state_row.used_at is not None:
            return callback_redirect("invalid_state")
        expires = state_row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires <= now:
            state_row.used_at = now
            db.commit()
            return callback_redirect("expired_state")
        if state_row.installation_id is not None:
            return callback_redirect("installation_setup_replayed", org_id=state_row.organization_id)

        org_id = state_row.organization_id
        user_sub = state_row.initiated_by_sub
        # Do not hold a database transaction open while calling GitHub or other services.
        db.rollback()
        try:
            require_access(org_id, {"sub": user_sub}, admin_only=True, require_paid=True)
            app_installation = app.state.github_client.get_app_installation(installation_id)
            if str(app_installation.get("app_id")) != configured.app_id:
                return callback_redirect("wrong_github_app", org_id=org_id)
            account = app_installation.get("account") or {}
            if not isinstance(account, dict) or account.get("id") is None or not account.get("login"):
                return callback_redirect("invalid_installation", org_id=org_id)
            if app_installation.get("suspended_at"):
                return callback_redirect("installation_suspended", org_id=org_id)

            # PKCE verifier is encrypted at rest for the short OAuth round trip.
            verifier = secrets.token_urlsafe(64)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            challenge = challenge.rstrip(b"=").decode("ascii")
            cipher = Fernet(configured.state_encryption_key.encode("ascii"))

            # Re-lock and re-check to make setup one-use under concurrent callbacks.
            state_row = db.scalar(
                select(GitHubInstallState).where(GitHubInstallState.state_hash == state_hash).with_for_update()
            )
            now = utc_now()
            if state_row is None or state_row.used_at is not None or state_row.installation_id is not None:
                db.rollback()
                return callback_redirect("installation_setup_replayed", org_id=org_id)
            expires = state_row.expires_at
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if expires <= now:
                state_row.used_at = now
                db.commit()
                return callback_redirect("expired_state", org_id=org_id)

            state_row.installation_id = installation_id
            state_row.code_verifier_ciphertext = cipher.encrypt(verifier.encode("ascii")).decode("ascii")
            db.commit()

            authorize_params = {
                "client_id": configured.client_id,
                "redirect_uri": configured.callback_url,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "allow_signup": "false",
            }
            return RedirectResponse(
                f"{configured.oauth_authorize_url}?{urlencode(authorize_params)}",
                status_code=status.HTTP_303_SEE_OTHER,
            )
        except HTTPException:
            db.rollback()
            return callback_redirect("authorization_expired", org_id=org_id)
        except GitHubApiError as exc:
            db.rollback()
            if exc.status_code == 404:
                return callback_redirect("invalid_installation", org_id=org_id)
            return callback_redirect("github_api_unavailable", org_id=org_id)
        except (httpx.RequestError, IntegrityError, ValueError, RuntimeError):
            db.rollback()
            return callback_redirect("connection_failed", org_id=org_id)

    @app.get("/v1/github/callback")
    def github_install_callback(
        state: str = "",
        code: str = "",
        error: str | None = None,
        db: Session = Depends(get_session),
    ) -> RedirectResponse:
        """OAuth callback. Link only after the GitHub user proves installation access."""
        if not state:
            return callback_redirect("cancelled" if error else "invalid_callback")

        state_row = db.scalar(
            select(GitHubInstallState).where(GitHubInstallState.state_hash == _state_hash(state)).with_for_update()
        )
        now = utc_now()
        if state_row is None or state_row.used_at is not None:
            return callback_redirect("invalid_state")
        expires = state_row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires <= now:
            state_row.used_at = now
            db.commit()
            return callback_redirect("expired_state")

        org_id = state_row.organization_id
        user_sub = state_row.initiated_by_sub
        installation_id = state_row.installation_id
        verifier_ciphertext = state_row.code_verifier_ciphertext
        # Burn the state before external calls so concurrent callback replays cannot race.
        state_row.used_at = now
        db.commit()

        if error:
            return callback_redirect("cancelled", org_id=org_id)
        if not code or not installation_id or not verifier_ciphertext:
            return callback_redirect("invalid_callback", org_id=org_id)

        try:
            configured.require_app_configuration()
            require_access(org_id, {"sub": user_sub}, admin_only=True, require_paid=True)
            cipher = Fernet(configured.state_encryption_key.encode("ascii"))
            verifier = cipher.decrypt(verifier_ciphertext.encode("ascii")).decode("ascii")
            client = app.state.github_client
            user_token = client.exchange_user_code(code, verifier)
            user_installations = client.list_user_installations(user_token)
            if not any(str(item.get("id")) == installation_id for item in user_installations):
                return callback_redirect("installation_not_accessible", org_id=org_id)

            app_installation = client.get_app_installation(installation_id)
            if str(app_installation.get("app_id")) != configured.app_id:
                return callback_redirect("wrong_github_app", org_id=org_id)
            installation_token = client.create_installation_token(installation_id)
            repositories = client.list_installation_repositories(installation_token)

            existing = db.get(GitHubInstallation, installation_id)
            if existing is not None and existing.organization_id != org_id:
                return callback_redirect("installation_already_linked", org_id=org_id)
            account = app_installation.get("account") or {}
            if not isinstance(account, dict) or not account.get("login") or account.get("id") is None:
                return callback_redirect("invalid_installation", org_id=org_id)
            now = utc_now()
            if existing is None:
                existing = GitHubInstallation(
                    installation_id=installation_id,
                    organization_id=org_id,
                    account_id=str(account["id"]),
                    account_login=str(account["login"]),
                    account_type=str(account.get("type") or "Unknown"),
                    repository_selection=str(app_installation.get("repository_selection") or "selected"),
                    status="suspended" if app_installation.get("suspended_at") else "connected",
                    connected_by_sub=user_sub,
                    permissions_json=app_installation.get("permissions") if isinstance(app_installation.get("permissions"), dict) else {},
                    events_json=app_installation.get("events") if isinstance(app_installation.get("events"), list) else [],
                    created_at=now,
                    updated_at=now,
                )
                db.add(existing)
            else:
                existing.account_id = str(account["id"])
                existing.account_login = str(account["login"])
                existing.account_type = str(account.get("type") or "Unknown")
                existing.repository_selection = str(app_installation.get("repository_selection") or "selected")
                existing.status = "suspended" if app_installation.get("suspended_at") else "connected"
                existing.connected_by_sub = user_sub
                existing.permissions_json = app_installation.get("permissions") if isinstance(app_installation.get("permissions"), dict) else {}
                existing.events_json = app_installation.get("events") if isinstance(app_installation.get("events"), list) else []
                existing.updated_at = now
            _upsert_repositories(db, existing, repositories)
            db.commit()
            return callback_redirect("connected", org_id=org_id)
        except HTTPException:
            db.rollback()
            return callback_redirect("authorization_expired", org_id=org_id)
        except GitHubApiError as exc:
            db.rollback()
            if exc.status_code == 401:
                return callback_redirect("github_authorization_failed", org_id=org_id)
            if exc.status_code == 403:
                return callback_redirect("github_permission_missing", org_id=org_id)
            return callback_redirect("github_api_unavailable", org_id=org_id)
        except (httpx.RequestError, IntegrityError, ValueError, RuntimeError, InvalidToken):
            db.rollback()
            return callback_redirect("connection_failed", org_id=org_id)

    @app.get("/v1/organizations/{org_id}/github/installations")
    def list_installations(
        org_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, list[dict[str, Any]]]:
        require_access(org_id, user)
        rows = db.scalars(
            select(GitHubInstallation).where(GitHubInstallation.organization_id == org_id).order_by(GitHubInstallation.created_at.desc())
        ).all()
        result = []
        for row in rows:
            repo_count = db.query(GitHubRepository).filter_by(
                organization_id=org_id, installation_id=row.installation_id, available=True
            ).count()
            result.append(_installation_payload(row, repo_count))
        return {"items": result}

    @app.get("/v1/organizations/{org_id}/github/repositories")
    def list_repositories(
        org_id: str,
        installation_id: str | None = None,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, list[dict[str, Any]]]:
        require_access(org_id, user)
        query = select(GitHubRepository).where(GitHubRepository.organization_id == org_id)
        if installation_id:
            query = query.where(GitHubRepository.installation_id == installation_id)
        rows = db.scalars(query.order_by(GitHubRepository.full_name.asc())).all()
        return {"items": [_repo_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/github/repositories/{repository_id}/selection")
    def set_repository_selection(
        org_id: str,
        repository_id: str,
        payload: RepositorySelection,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user, require_paid=True)
        if role == "viewer":
            raise HTTPException(status_code=403, detail="Viewer role cannot change repository selection")
        row = db.scalar(
            select(GitHubRepository).where(
                GitHubRepository.organization_id == org_id,
                GitHubRepository.repository_id == repository_id,
            )
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Repository not found")
        installation = db.get(GitHubInstallation, row.installation_id)
        if not row.available or installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="Repository installation is not currently available")
        row.selected = payload.selected
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        return _repo_payload(row)

    @app.get("/v1/organizations/{org_id}/github/repositories/{repository_id}/branches")
    def list_repository_branches(
        org_id: str,
        repository_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
        ))
        if row is None or not row.available:
            raise HTTPException(status_code=404, detail="Repository not found")
        installation = db.get(GitHubInstallation, row.installation_id)
        if installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="GitHub installation is not connected")
        try:
            token = app.state.github_client.create_installation_token(installation.installation_id)
            branches = app.state.github_client.list_branches(token, row.owner_login, row.name)
        except GitHubApiError as exc:
            raise HTTPException(status_code=502, detail="Could not load repository branches from GitHub") from exc
        return {"items": branches[:100]}

    @app.post("/v1/organizations/{org_id}/github/repositories/{repository_id}/scan")
    def scan_repository(
        org_id: str,
        repository_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        role = require_access(org_id, user, require_paid=True)
        if role == "viewer":
            raise HTTPException(status_code=403, detail="Viewer role cannot scan repositories")
        row = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
        ))
        if row is None or not row.available:
            raise HTTPException(status_code=404, detail="Repository not found")
        if not row.selected:
            raise HTTPException(status_code=409, detail="Select this repository before scanning it")
        installation = db.get(GitHubInstallation, row.installation_id)
        if installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="GitHub installation is not connected")
        try:
            token = app.state.github_client.create_installation_token(installation.installation_id)
            tree = app.state.github_client.get_repository_tree(token, row.owner_login, row.name, row.default_branch)
        except GitHubApiError as exc:
            row.scan_status = "failed"
            row.scan_error = "GitHub repository scan failed. Check app permissions and branch access."
            row.updated_at = utc_now()
            db.commit()
            raise HTTPException(status_code=502, detail=row.scan_error) from exc
        tree_items = tree.get("tree", []) if isinstance(tree, dict) else []
        paths = [item.get("path") for item in tree_items if isinstance(item, dict) and isinstance(item.get("path"), str)]
        detected_files, technologies = _detect_repository_technologies(paths)
        row.detected_files_json = detected_files
        row.detected_technologies_json = technologies
        row.scan_status = "truncated" if tree.get("truncated") else "completed"
        row.scan_error = None
        row.last_scanned_at = utc_now()
        row.updated_at = utc_now()
        db.commit()
        db.refresh(row)
        return _repo_payload(row)

    @app.post("/v1/organizations/{org_id}/github/installations/{installation_id}/disconnect")
    def disconnect_installation(
        org_id: str,
        installation_id: str,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict[str, str]:
        require_access(org_id, user, admin_only=True)
        row = db.scalar(select(GitHubInstallation).where(
            GitHubInstallation.organization_id == org_id,
            GitHubInstallation.installation_id == installation_id,
        ))
        if row is None:
            raise HTTPException(status_code=404, detail="GitHub installation not found")
        row.status = "disconnected"
        row.updated_at = utc_now()
        for repo in db.scalars(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.installation_id == installation_id,
        )).all():
            repo.selected = False
            repo.updated_at = utc_now()
        db.commit()
        return {"status": "disconnected", "note": "The platform connection is removed. The GitHub App itself remains installed until removed in GitHub settings."}

    @app.post("/v1/github/webhooks", status_code=status.HTTP_202_ACCEPTED)
    async def github_webhook(
        request: Request,
        x_hub_signature_256: str = Header(default=""),
        x_github_event: str = Header(default=""),
        x_github_delivery: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        try:
            configured.require_webhook_configuration()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="GitHub webhook endpoint is not configured") from exc
        body = await request.body()
        if not verify_webhook_signature(body, x_hub_signature_256, configured.webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")
        if not x_github_delivery or not x_github_event:
            raise HTTPException(status_code=400, detail="GitHub delivery and event headers are required")
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Webhook body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Webhook body must be a JSON object")
        installation_obj = payload.get("installation") or {}
        repository_obj = payload.get("repository") or {}
        installation_id = str(installation_obj.get("id")) if isinstance(installation_obj, dict) and installation_obj.get("id") is not None else None
        repository_id = str(repository_obj.get("id")) if isinstance(repository_obj, dict) and repository_obj.get("id") is not None else None
        action = payload.get("action") if isinstance(payload.get("action"), str) else None
        if db.get(GitHubWebhookDelivery, x_github_delivery) is not None:
            return {"accepted": True, "duplicate": True, "processing": "already_recorded"}

        delivery = GitHubWebhookDelivery(
            delivery_id=x_github_delivery,
            event_name=x_github_event,
            action=action,
            installation_id=installation_id,
            repository_id=repository_id,
            processing_status="received",
            received_at=utc_now(),
            metadata_json={},
        )
        db.add(delivery)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return {"accepted": True, "duplicate": True, "processing": "already_recorded"}

        if installation_id:
            install = db.get(GitHubInstallation, installation_id)
            if install is not None:
                if x_github_event == "installation":
                    if action == "deleted":
                        install.status = "revoked"
                    elif action == "suspend":
                        install.status = "suspended"
                    elif action == "unsuspend":
                        install.status = "connected"
                    install.updated_at = utc_now()
                    delivery.processing_status = "installation_state_updated"
                elif x_github_event == "installation_repositories":
                    added = payload.get("repositories_added", [])
                    removed = payload.get("repositories_removed", [])
                    if isinstance(added, list):
                        _upsert_repositories(db, install, [item for item in added if isinstance(item, dict)])
                    if isinstance(removed, list):
                        removed_ids = [str(item.get("id")) for item in removed if isinstance(item, dict) and item.get("id") is not None]
                        for repo in db.scalars(select(GitHubRepository).where(
                            GitHubRepository.organization_id == install.organization_id,
                            GitHubRepository.installation_id == installation_id,
                            GitHubRepository.repository_id.in_(removed_ids) if removed_ids else GitHubRepository.repository_id == "__none__",
                        )).all():
                            repo.available = False
                            repo.selected = False
                            repo.updated_at = utc_now()
                    delivery.processing_status = "repository_access_updated"
                elif x_github_event in {"push", "pull_request"} and repository_id:
                    repo = db.scalar(select(GitHubRepository).where(
                        GitHubRepository.organization_id == install.organization_id,
                        GitHubRepository.repository_id == repository_id,
                    ))
                    if install.status != "connected":
                        delivery.processing_status = "ignored_installation_not_connected"
                    elif x_github_event == "push" and payload.get("deleted") is True:
                        delivery.processing_status = "ignored_branch_deleted"
                    elif repo is not None and repo.selected and repo.available:
                        pr = payload.get("pull_request") or {}
                        head = pr.get("head") or {} if isinstance(pr, dict) else {}
                        base = pr.get("base") or {} if isinstance(pr, dict) else {}
                        event = GitHubRepositoryEvent(
                            id=f"ghevt_{uuid.uuid4().hex}",
                            delivery_id=x_github_delivery,
                            organization_id=install.organization_id,
                            repository_id=repository_id,
                            event_type=x_github_event,
                            action=action,
                            ref_name=(payload.get("ref", "").replace("refs/heads/", "", 1) if x_github_event == "push" and isinstance(payload.get("ref"), str) else None),
                            commit_sha=(payload.get("after") if isinstance(payload.get("after"), str) else (head.get("sha") if isinstance(head, dict) else None)),
                            pull_request_number=payload.get("number") if isinstance(payload.get("number"), int) else None,
                            head_ref=head.get("ref") if isinstance(head, dict) else None,
                            base_ref=base.get("ref") if isinstance(base, dict) else None,
                            status="received",
                            received_at=utc_now(),
                        )
                        db.add(event)
                        outbox_payload = {
                            "delivery_id": x_github_delivery,
                            "organization_id": install.organization_id,
                            "repository_id": repository_id,
                            "repository_full_name": repo.full_name,
                            "event_type": x_github_event,
                            "action": action,
                            "branch_name": (payload.get("ref", "").replace("refs/heads/", "", 1) if x_github_event == "push" and isinstance(payload.get("ref"), str) else (head.get("ref") if isinstance(head, dict) else "")),
                            "base_branch": (base.get("ref") if isinstance(base, dict) else None),
                            "commit_sha": (payload.get("after") if x_github_event == "push" and isinstance(payload.get("after"), str) else (head.get("sha") if isinstance(head, dict) else "")),
                            "pull_request_number": payload.get("number") if isinstance(payload.get("number"), int) else None,
                            "head_repository_id": (str((head.get("repo") or {}).get("id")) if isinstance(head, dict) and isinstance(head.get("repo"), dict) and head.get("repo", {}).get("id") is not None else None),
                        }
                        db.add(GitHubBuildEventOutbox(
                            delivery_id=x_github_delivery,
                            payload_json=outbox_payload,
                            status="pending",
                            attempts=0,
                            available_at=utc_now(),
                            claimed_until=None,
                            delivered_at=None,
                            last_error=None,
                            created_at=utc_now(),
                        ))
                        delivery.processing_status = "repository_event_recorded"
                    else:
                        delivery.processing_status = "ignored_repository_not_selected"
            else:
                delivery.processing_status = "installation_not_linked"
        else:
            delivery.processing_status = "event_without_installation"

        db.commit()
        return {"accepted": True, "duplicate": False, "processing": delivery.processing_status}

    def verify_internal_key(value: str) -> None:
        if not configured.internal_service_key or not hmac.compare_digest(value, configured.internal_service_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")

    @app.get("/v1/internal/organizations/{org_id}/repositories/{repository_id}")
    def internal_repository_metadata(
        org_id: str,
        repository_id: str,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        verify_internal_key(x_internal_service_key)
        repo = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
        ))
        if repo is None:
            raise HTTPException(status_code=404, detail="Repository not found")
        installation = db.get(GitHubInstallation, repo.installation_id)
        return {
            **_repo_payload(repo),
            "installation_status": installation.status if installation else "missing",
        }

    @app.get("/v1/internal/organizations/{org_id}/repositories/{repository_id}/resolve-ref")
    def internal_resolve_ref(
        org_id: str,
        repository_id: str,
        ref: str = Query(min_length=1, max_length=255),
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, str]:
        verify_internal_key(x_internal_service_key)
        repo = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
            GitHubRepository.selected.is_(True),
            GitHubRepository.available.is_(True),
        ))
        if repo is None:
            raise HTTPException(status_code=404, detail="Selected repository not found")
        installation = db.get(GitHubInstallation, repo.installation_id)
        if installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="GitHub installation is not connected")
        try:
            sha = app.state.github_client.resolve_commit_sha(
                repo.installation_id, repo.repository_id, repo.owner_login, repo.name, ref
            )
        except GitHubApiError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"commit_sha": sha, "branch": ref}

    @app.get("/v1/internal/organizations/{org_id}/repositories/{repository_id}/archive")
    def internal_repository_archive(
        org_id: str,
        repository_id: str,
        ref: str = Query(min_length=40, max_length=64, pattern="^[0-9a-fA-F]+$"),
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> StreamingResponse:
        verify_internal_key(x_internal_service_key)
        repo = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
            GitHubRepository.selected.is_(True),
            GitHubRepository.available.is_(True),
        ))
        if repo is None:
            raise HTTPException(status_code=404, detail="Selected repository not found")
        installation = db.get(GitHubInstallation, repo.installation_id)
        if installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="GitHub installation is not connected")
        try:
            content = app.state.github_client.download_repository_archive(
                repo.installation_id, repo.repository_id, repo.owner_login, repo.name, ref,
                max_bytes=int(os.getenv("GITHUB_ARCHIVE_MAX_BYTES", str(100 * 1024 * 1024))),
            )
        except GitHubApiError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return StreamingResponse(
            iter([content]), media_type="application/gzip",
            headers={"Content-Disposition": f'attachment; filename="repository-{repository_id}-{ref[:12]}.tar.gz"'},
        )

    @app.post("/v1/internal/organizations/{org_id}/repositories/{repository_id}/provisioning-pr")
    def internal_create_provisioning_pr(
        org_id: str,
        repository_id: str,
        payload: ProvisioningPullRequest,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        verify_internal_key(x_internal_service_key)
        if payload.repository_id != repository_id:
            raise HTTPException(status_code=422, detail="Repository identifier does not match the request path")
        repo = db.scalar(select(GitHubRepository).where(
            GitHubRepository.organization_id == org_id,
            GitHubRepository.repository_id == repository_id,
            GitHubRepository.selected.is_(True),
            GitHubRepository.available.is_(True),
            GitHubRepository.archived.is_(False),
        ))
        if repo is None:
            raise HTTPException(status_code=404, detail="A selected, available GitHub repository is required")
        installation = db.get(GitHubInstallation, repo.installation_id)
        if installation is None or installation.status != "connected":
            raise HTTPException(status_code=409, detail="GitHub installation is not connected")
        if payload.base_branch != repo.default_branch:
            raise HTTPException(status_code=409, detail="Provisioning pull requests must target the repository default branch")
        total_bytes = 0
        seen_paths: set[str] = set()
        files = []
        for item in payload.files:
            path_value = item.path
            path_parts = path_value.split("/")
            if (
                path_value.startswith("/") or "\\" in path_value or
                any(part in {"", ".", ".."} for part in path_parts) or
                not (path_value.startswith("infra/byoc/") or path_value.startswith(".github/workflows/"))
            ):
                raise HTTPException(status_code=422, detail="Provisioning PR file path is outside the permitted package directories")
            if path_value in seen_paths:
                raise HTTPException(status_code=422, detail="Provisioning PR contains duplicate file paths")
            seen_paths.add(path_value)
            total_bytes += len(item.content.encode("utf-8"))
            files.append({"path": path_value, "content": item.content})
        if total_bytes > 512_000:
            raise HTTPException(status_code=413, detail="Provisioning source package exceeds the GitHub PR size limit")
        try:
            result = app.state.github_client.create_provisioning_pull_request(
                installation.installation_id, repo.owner_login, repo.name,
                payload.base_branch, payload.branch_name, payload.title, payload.body, files,
            )
        except GitHubApiError as exc:
            if exc.status_code in {403, 404, 422}:
                raise HTTPException(
                    status_code=409,
                    detail="GitHub could not create the provisioning PR. Grant the GitHub App Contents: write and Pull requests: write permissions, reinstall it on this repository, and retry.",
                ) from exc
            raise HTTPException(status_code=exc.status_code, detail="GitHub provisioning PR creation failed") from exc
        return {"repository_full_name": repo.full_name, **result}

    return app


app = create_app()
