from __future__ import annotations

import hmac
import os
import re
import uuid
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from typing import Callable, Literal

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, Membership, Organization, Project, UserWorkspacePreference, build_engine, utc_iso
from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware

TrialCreator = Callable[[str, str], bool]


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return (slug or "workspace")[:80]


def _create_trial_remote(org_id: str, plan_name: str) -> bool:
    base = os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/")
    key = os.getenv("INTERNAL_SERVICE_KEY", "")
    if not key:
        return False
    try:
        response = httpx.post(
            f"{base}/v1/internal/trials",
            json={"org_id": org_id, "plan_name": plan_name},
            headers={"X-Internal-Service-Key": key},
            timeout=4.0,
        )
        return response.status_code in (200, 201)
    except httpx.RequestError:
        return False


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9-]*$")
    # New workspaces are always free. Paid tiers can only be activated by verified billing events.
    plan_name: Literal["Free"] = "Free"




class OrganizationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    slug: str | None = Field(default=None, min_length=2, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9-]*$")

class WorkspacePreferenceUpdate(BaseModel):
    organization_id: str = Field(min_length=3, max_length=128)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)


def create_app(database_url: str | None = None, *, trial_creator: TrialCreator = _create_trial_remote, internal_key: str | None = None) -> FastAPI:
    engine = build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    configured_internal_key = internal_key if internal_key is not None else os.getenv("INTERNAL_SERVICE_KEY", "")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(bind=engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Organization Service",
        version="0.22.0",
        description="Authenticated organization, membership and project management. Keycloak is the OIDC identity provider.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Internal-Service-Key"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="organization-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def membership_for(db: Session, org_id: str, subject: str) -> Membership:
        row = db.scalar(
            select(Membership).where(
                Membership.organization_id == org_id,
                Membership.user_sub == subject,
            )
        )
        if row is None:
            # 404 avoids exposing whether another tenant's organization exists.
            raise HTTPException(status_code=404, detail="Organization not found")
        return row

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "organization-service"}

    @app.get("/ready")
    def readiness(db: Session = Depends(get_session)) -> dict:
        try:
            db.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Organization database is not ready") from exc
        return {"status": "ready", "service": "organization-service", "database": "ready"}

    @app.get("/v1/me")
    def me(user: dict = Depends(get_current_user)) -> dict:
        return {
            "subject": user["sub"],
            "email": user.get("email"),
            "email_verified": user.get("email_verified", False),
            "username": user.get("preferred_username"),
            "name": user.get("name"),
        }

    @app.get("/v1/organizations")
    def list_organizations(user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        rows = db.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_sub == user["sub"])
            .order_by(Organization.created_at.asc())
        ).all()
        items = [
            {
                "id": org.id,
                "name": org.name,
                "slug": org.slug,
                "role": role,
                "plan_name": org.plan_name,
                "trial_status": org.trial_status,
                "created_at": utc_iso(org.created_at),
            }
            for org, role in rows
        ]
        preference = db.get(UserWorkspacePreference, user["sub"])
        valid_ids = {item["id"] for item in items}
        default_id = preference.organization_id if preference and preference.organization_id in valid_ids else None
        if default_id is None and items:
            # Repair a missing/stale preference from an already-authorized membership.
            # This is safe because membership is established by the immutable OIDC subject.
            default_id = items[0]["id"]
            if preference is None:
                db.add(UserWorkspacePreference(user_sub=user["sub"], organization_id=default_id))
            else:
                preference.organization_id = default_id
                preference.updated_at = datetime.now(timezone.utc)
            db.commit()
        return {"items": items, "default_organization_id": default_id}

    @app.post("/v1/organizations", status_code=status.HTTP_201_CREATED)
    def create_organization(payload: OrganizationCreate, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        org_id = f"org_{uuid.uuid4().hex}"
        slug = _slugify(payload.slug or payload.name)
        org = Organization(
            id=org_id,
            name=payload.name.strip(),
            slug=slug,
            created_by_sub=user["sub"],
            plan_name="Free",
            trial_status="free",
        )
        membership = Membership(id=f"mem_{uuid.uuid4().hex}", organization_id=org_id, user_sub=user["sub"], role="owner")
        db.add(org)
        db.add(membership)
        preference = db.get(UserWorkspacePreference, user["sub"])
        if preference is None:
            db.add(UserWorkspacePreference(user_sub=user["sub"], organization_id=org_id))
        else:
            preference.organization_id = org_id
            preference.updated_at = datetime.now(timezone.utc)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="The workspace name, URL, or membership already exists. Choose another name.") from exc

        # Create a Free entitlement; never grant a paid tier from an untrusted
        # workspace-creation request. Payment unlocks paid features through signed webhooks.
        entitlement_created = trial_creator(org_id, "Free")
        org.trial_status = "free" if entitlement_created else "pending"
        db.commit()
        db.refresh(org)
        return {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "role": "owner",
            "plan_name": "Free",
            "trial_status": org.trial_status,
            "trial_days": None,
            "created_at": utc_iso(org.created_at),
            "notice": None if entitlement_created else "Workspace created. Free entitlement setup is pending; retry after the entitlement service is healthy.",
        }

    @app.get("/v1/me/workspace")
    def get_workspace_preference(user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        preference = db.get(UserWorkspacePreference, user["sub"])
        if preference is None:
            return {"default_organization_id": None}
        # Do not return stale or inaccessible organization identifiers.
        membership = db.scalar(select(Membership).where(
            Membership.organization_id == preference.organization_id,
            Membership.user_sub == user["sub"],
        ))
        return {"default_organization_id": preference.organization_id if membership else None}

    @app.put("/v1/me/workspace")
    def set_workspace_preference(payload: WorkspacePreferenceUpdate, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        org_id = payload.organization_id
        membership_for(db, org_id, user["sub"])
        preference = db.get(UserWorkspacePreference, user["sub"])
        if preference is None:
            preference = UserWorkspacePreference(user_sub=user["sub"], organization_id=org_id)
            db.add(preference)
        else:
            preference.organization_id = org_id
            preference.updated_at = datetime.now(timezone.utc)
        db.commit()
        return {"default_organization_id": org_id, "saved": True}


    @app.patch("/v1/organizations/{org_id}")
    def update_organization(
        org_id: str,
        payload: OrganizationUpdate,
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        membership = membership_for(db, org_id, user["sub"])
        if membership.role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin can update workspace profile settings")
        changes = payload.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="Provide at least one workspace field to update")
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if "name" in changes:
            normalized_name = changes["name"].strip() if changes["name"] is not None else ""
            if len(normalized_name) < 2:
                raise HTTPException(status_code=422, detail="Workspace name must contain at least two non-space characters")
            org.name = normalized_name
        if "slug" in changes:
            normalized_slug = changes["slug"].strip().lower() if changes["slug"] is not None else ""
            if len(normalized_slug) < 2 or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", normalized_slug):
                raise HTTPException(status_code=422, detail="Workspace URL slug must contain letters, numbers and hyphens")
            org.slug = normalized_slug
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="That workspace URL slug is already in use") from exc
        db.refresh(org)
        return {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "role": membership.role,
            "plan_name": org.plan_name,
            "trial_status": org.trial_status,
            "created_at": utc_iso(org.created_at),
        }

    @app.get("/v1/organizations/{org_id}/membership")
    def get_membership(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        row = membership_for(db, org_id, user["sub"])
        return {"organization_id": org_id, "subject": user["sub"], "role": row.role}

    @app.post("/v1/organizations/{org_id}/trial/retry")
    def retry_trial(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        membership = membership_for(db, org_id, user["sub"])
        if membership.role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an organization owner or admin can retry trial activation")
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if org.plan_name == "Free":
            created = trial_creator(org_id, "Free")
            if created:
                org.trial_status = "free"
                db.commit()
            return {"organization_id": org_id, "trial_status": "free" if created else "pending"}
        if org.trial_status == "active":
            return {"organization_id": org_id, "trial_status": "active", "already_active": True}
        activated = trial_creator(org_id, org.plan_name)
        if activated:
            org.trial_status = "active"
            db.commit()
        return {"organization_id": org_id, "trial_status": "active" if activated else "pending"}

    @app.get("/v1/organizations/{org_id}/projects")
    def list_projects(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        membership_for(db, org_id, user["sub"])
        rows = db.scalars(select(Project).where(Project.organization_id == org_id).order_by(Project.created_at.asc())).all()
        return {"items": [{"id": p.id, "name": p.name, "slug": p.slug, "created_at": utc_iso(p.created_at)} for p in rows]}

    @app.post("/v1/organizations/{org_id}/projects", status_code=status.HTTP_201_CREATED)
    def create_project(org_id: str, payload: ProjectCreate, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict:
        membership = membership_for(db, org_id, user["sub"])
        if membership.role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="Your organization role cannot create projects")
        slug = _slugify(payload.name)
        project = Project(
            id=f"prj_{uuid.uuid4().hex}",
            organization_id=org_id,
            name=payload.name.strip(),
            slug=slug,
            created_by_sub=user["sub"],
        )
        db.add(project)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="A project with that name already exists in this organization") from exc
        db.refresh(project)
        return {"id": project.id, "name": project.name, "slug": project.slug, "created_at": utc_iso(project.created_at)}

    @app.get("/v1/internal/organizations/{org_id}/members/{subject}")
    def internal_membership_check(
        org_id: str,
        subject: str,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        if not configured_internal_key or not hmac.compare_digest(x_internal_service_key, configured_internal_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")
        row = db.scalar(select(Membership).where(Membership.organization_id == org_id, Membership.user_sub == subject))
        if row is None:
            raise HTTPException(status_code=404, detail="Membership not found")
        return {"organization_id": org_id, "subject": subject, "role": row.role}

    return app


app = create_app()
