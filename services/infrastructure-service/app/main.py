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
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from app.config import Settings
from app.adoption import (
    AdoptionValidationError, build_adoption_files, deterministic_zip,
    map_aws_import, resource_fingerprint, sha256_hex,
)
from app.db import (
    DiscoveryAgent, DiscoveryRun, InfrastructureAuditEvent,
    InfrastructureAdoptionBundle, InfrastructureAdoptionResource,
    InfrastructureConnection, InventoryResource, apply_migrations,
    build_engine, utc_iso, utc_now,
)
from app.schemas import (
    AgentCreate, AgentDiscoveryResult, AgentEnroll, AgentHeartbeat,
    AdoptionAssessRequest, AdoptionBundleCreate, AdoptionImportReport,
    ConnectionCreate, DiscoveryRequest,
)
from app.security import hash_token, remote_entitlement_checker, remote_membership_checker

MembershipChecker = Callable[[str, str], dict[str, Any] | None]
EntitlementChecker = Callable[[str], dict[str, Any]]
_agent_bearer = HTTPBearer(auto_error=False)


def _safe_error(value: str | None, limit: int = 500) -> str | None:
    if not value:
        return None
    text = re.sub(r"(?i)(authorization|password|secret|token|private[_ -]?key)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", str(value))
    text = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", text)
    return text.replace("\x00", "")[:limit]


def _audit(db: Session, org_id: str, event_type: str, summary: str, *, actor_type: str = "user", actor_sub: str | None = None, resource_id: str | None = None, details: dict | None = None) -> None:
    db.add(InfrastructureAuditEvent(
        id=f"iaud_{uuid.uuid4().hex}", organization_id=org_id,
        actor_type=actor_type, actor_sub=actor_sub, event_type=event_type,
        resource_id=resource_id, summary=_safe_error(summary, 1000) or event_type,
        details_json=details or {}, created_at=utc_now(),
    ))


def _connection_payload(row: InfrastructureConnection) -> dict[str, Any]:
    return {
        "id": row.id, "provider": row.provider, "name": row.name,
        "scope_id": row.scope_id, "tenant_id": row.tenant_id,
        "role_arn": row.role_arn, "regions": row.config_json.get("regions", []),
        "status": row.status, "last_verified_at": utc_iso(row.last_verified_at),
        "last_error_code": row.last_error_code, "created_at": utc_iso(row.created_at),
        "updated_at": utc_iso(row.updated_at),
    }


def _agent_payload(row: DiscoveryAgent) -> dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "agent_type": row.agent_type,
        "status": row.status, "agent_version": row.agent_version,
        "capabilities": row.capabilities_json or [], "last_seen_at": utc_iso(row.last_seen_at),
        "created_at": utc_iso(row.created_at),
    }


def _run_payload(row: DiscoveryRun) -> dict[str, Any]:
    return {
        "id": row.id, "source_type": row.source_type, "connection_id": row.connection_id,
        "agent_id": row.agent_id, "status": row.status, "scope": row.scope_json,
        "attempts": row.attempts, "item_count": row.item_count,
        "error_code": row.error_code, "error_summary": row.error_summary,
        "created_at": utc_iso(row.created_at), "started_at": utc_iso(row.started_at),
        "completed_at": utc_iso(row.completed_at),
    }


def _inventory_payload(row: InventoryResource) -> dict[str, Any]:
    return {
        "id": row.id, "provider": row.provider, "source_type": row.source_type,
        "connection_id": row.connection_id, "agent_id": row.agent_id,
        "resource_type": row.resource_type, "resource_id": row.resource_id,
        "name": row.name, "region": row.region, "location": row.location,
        "lifecycle_state": row.lifecycle_state, "tags": row.tags_json or {},
        "metadata": row.metadata_json or {}, "inventory_status": row.inventory_status,
        "first_seen_at": utc_iso(row.first_seen_at), "last_seen_at": utc_iso(row.last_seen_at),
    }



def _adoption_bundle_payload(row: InfrastructureAdoptionBundle) -> dict[str, Any]:
    return {
        "id": row.id, "provider": row.provider, "account_id": row.account_id,
        "connection_id": row.connection_id, "status": row.status,
        "state_backend_mode": row.state_backend_mode,
        "resource_count": int((row.manifest_json or {}).get("resource_count", 0)),
        "bundle_sha256": row.bundle_sha256,
        "created_at": utc_iso(row.created_at), "updated_at": utc_iso(row.updated_at),
        "imported_reported_at": utc_iso(row.imported_reported_at),
        "verification": "customer_reported_not_independently_verified" if row.imported_reported_at else None,
    }


def _adoption_resource_payload(row: InfrastructureAdoptionResource) -> dict[str, Any]:
    return {
        "id": row.id, "bundle_id": row.bundle_id,
        "inventory_resource_id": row.inventory_resource_id,
        "provider": row.provider, "resource_type": row.resource_type,
        "resource_id": row.resource_id, "terraform_type": row.terraform_type,
        "terraform_address": row.terraform_address, "import_id": row.import_id,
        "region": row.region, "status": row.status,
        "change_status": row.change_status,
        "last_observed_at": utc_iso(row.last_observed_at),
        "created_at": utc_iso(row.created_at), "updated_at": utc_iso(row.updated_at),
    }

def _resource_key(org_id: str, provider: str, source_id: str, resource_type: str, resource_id: str) -> str:
    raw = "|".join((org_id, provider, source_id, resource_type, resource_id))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _safe_inventory_item(raw: dict[str, Any], provider: str) -> dict[str, Any]:
    allowed_types = re.compile(r"^[A-Za-z0-9_.:/-]{2,160}$")
    rtype = str(raw.get("resource_type") or "")[:160]
    rid = str(raw.get("resource_id") or "")[:1024]
    name = str(raw.get("name") or rid)[:255]
    if not allowed_types.fullmatch(rtype) or not rid or not name:
        raise ValueError("Inventory item has an invalid resource type, ID or name")
    tags: dict[str, str] = {}
    for key, value in list((raw.get("tags") or {}).items())[:40]:
        key = str(key)[:128]
        if re.search(r"secret|password|token|credential|private|key-material", key, re.I):
            continue
        if isinstance(value, (str, int, float, bool)):
            tags[key] = str(value)[:256]
    metadata: dict[str, Any] = {}
    for key, value in list((raw.get("metadata") or {}).items())[:24]:
        key = str(key)[:128]
        if re.search(r"secret|password|token|credential|private|user_data|environment|env_vars|access_key|connection_string", key, re.I):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            metadata[key] = str(value)[:512] if isinstance(value, str) else value
        elif isinstance(value, list):
            metadata[key] = [str(v)[:128] for v in value[:20] if isinstance(v, (str, int, float, bool))]
    reported_provider = raw.get("provider")
    if provider in {"aws", "azure", "gcp"}:
        normalized_provider = provider
    else:
        normalized_provider = reported_provider if reported_provider in {"docker", "kubernetes", "onprem"} else provider
    return {
        "provider": normalized_provider,
        "resource_type": rtype,
        "resource_id": rid,
        "name": name,
        "region": str(raw.get("region") or "")[:128] or None,
        "location": str(raw.get("location") or "")[:255] or None,
        "lifecycle_state": str(raw.get("lifecycle_state") or "")[:64] or None,
        "tags": tags,
        "metadata": metadata,
    }


def _record_inventory(db: Session, run: DiscoveryRun, items: list[dict[str, Any]], *, provider: str, max_resources: int) -> int:
    if len(items) > max_resources:
        raise ValueError("Discovery result exceeds the configured resource limit")
    now = utc_now()
    source_id = run.connection_id or run.agent_id or run.id
    seen_keys: set[str] = set()
    for raw in items:
        item = _safe_inventory_item(raw, provider)
        key = _resource_key(run.organization_id, item["provider"], source_id, item["resource_type"], item["resource_id"])
        seen_keys.add(key)
        row = db.scalar(select(InventoryResource).where(
            InventoryResource.organization_id == run.organization_id,
            InventoryResource.resource_key == key,
        ))
        if row is None:
            row = InventoryResource(
                id=f"ires_{uuid.uuid4().hex}", organization_id=run.organization_id,
                resource_key=key, provider=item["provider"], source_type=run.source_type,
                connection_id=run.connection_id, agent_id=run.agent_id,
                first_seen_at=now, last_seen_at=now,
                resource_type=item["resource_type"], resource_id=item["resource_id"],
                name=item["name"], region=item["region"], location=item["location"],
                lifecycle_state=item["lifecycle_state"], tags_json=item["tags"],
                metadata_json=item["metadata"], last_seen_run_id=run.id,
                inventory_status="present",
            )
            db.add(row)
        else:
            row.provider = item["provider"]
            row.source_type = run.source_type
            row.connection_id = run.connection_id
            row.agent_id = run.agent_id
            row.last_seen_run_id = run.id
            row.last_seen_at = now
            row.resource_type = item["resource_type"]
            row.resource_id = item["resource_id"]
            row.name = item["name"]
            row.region = item["region"]
            row.location = item["location"]
            row.lifecycle_state = item["lifecycle_state"]
            row.tags_json = item["tags"]
            row.metadata_json = item["metadata"]
            row.inventory_status = "present"
        # v0.8 records observed inventory changes after a customer-reported import.
        # This is an inventory fingerprint delta, not a Terraform plan or proof of drift.
        adopted_rows = db.scalars(select(InfrastructureAdoptionResource).where(
            InfrastructureAdoptionResource.organization_id == run.organization_id,
            InfrastructureAdoptionResource.inventory_resource_id == row.id,
            InfrastructureAdoptionResource.status == "customer_reported_imported",
        )).all()
        current_fingerprint = resource_fingerprint(_inventory_payload(row))
        for adopted in adopted_rows:
            adopted.observed_fingerprint = current_fingerprint
            adopted.change_status = (
                "inventory_change_detected"
                if adopted.baseline_fingerprint and adopted.baseline_fingerprint != current_fingerprint
                else "unchanged_since_customer_reported_import"
            )
            adopted.last_observed_at = now
            adopted.updated_at = now
    # Absence is not interpreted as deletion in v0.7/v0.8. Provider APIs can be
    # partially permissioned or paginated; marking an unseen resource absent
    # would create false drift. A later reconciliation workflow will require
    # an explicit complete-snapshot marker before changing lifecycle status.
    run.item_count = len(items)
    return len(items)


def create_app(
    database_url: str | None = None,
    *,
    settings: Settings | None = None,
    membership_checker: MembershipChecker | None = None,
    entitlement_checker: EntitlementChecker | None = None,
) -> FastAPI:
    configured = settings or Settings.from_env()
    engine = build_engine(database_url or configured.database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def member(org_id: str, subject: str) -> dict[str, Any] | None:
        if membership_checker:
            return membership_checker(org_id, subject)
        return remote_membership_checker(configured, org_id, subject)

    def entitlement(org_id: str) -> dict[str, Any]:
        value = entitlement_checker(org_id) if entitlement_checker else remote_entitlement_checker(configured, org_id)
        if not value.get("is_active"):
            raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
        if not value.get("features", {}).get("infrastructure_discovery", False):
            raise HTTPException(status_code=403, detail="Infrastructure discovery is not included in this entitlement")
        return value

    def require_feature(org_id: str, feature: str) -> dict[str, Any]:
        value = entitlement_checker(org_id) if entitlement_checker else remote_entitlement_checker(configured, org_id)
        if not value.get("is_active"):
            raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
        if not value.get("features", {}).get(feature, False):
            raise HTTPException(status_code=403, detail=f"The {feature.replace('_', ' ')} feature is not included in this entitlement")
        return value

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        configured.validate()
        apply_migrations(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Infrastructure Service", version="0.8.0",
        description="Read-only infrastructure discovery and customer-controlled Terraform adoption bundles. BYOC does not apply imports or store customer Terraform state.",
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
    app.add_middleware(ObservabilityMiddleware, service_name="infrastructure-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def require_access(org_id: str, user: dict, *, mutate: bool = False) -> str:
        membership = member(org_id, user["sub"])
        role = membership.get("role") if isinstance(membership, dict) else None
        if role is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        if role not in {"owner", "admin", "developer", "viewer"}:
            raise HTTPException(status_code=403, detail="Organization role is not recognized")
        if mutate and role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="A developer or organization administrator role is required")
        # Inventory, connection metadata and discovery-run details are premium
        # workspace data. Enforce the entitlement for reads and writes alike.
        entitlement(org_id)
        return role

    def agent_for_token(credentials: HTTPAuthorizationCredentials | None = Depends(_agent_bearer), db: Session = Depends(get_session)) -> DiscoveryAgent:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Discovery agent authentication is required", headers={"WWW-Authenticate": "Bearer"})
        digest = hash_token(credentials.credentials, configured.agent_token_pepper)
        agent = db.scalar(select(DiscoveryAgent).where(DiscoveryAgent.agent_token_hash == digest))
        if agent is None or agent.status != "connected" or not hmac.compare_digest(agent.agent_token_hash or "", digest):
            raise HTTPException(status_code=401, detail="Invalid or revoked discovery agent credential", headers={"WWW-Authenticate": "Bearer"})
        return agent

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "infrastructure-service", "version": "0.8.0", "mode": "identify_and_customer_controlled_adoption"}

    @app.get("/ready")
    def readiness() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="infrastructure-service database is not ready") from exc
        return {"status": "ready", "service": "infrastructure-service"}

    @app.get("/v1/organizations/{org_id}/infrastructure/connections")
    def list_connections(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(InfrastructureConnection).where(
            InfrastructureConnection.organization_id == org_id
        ).order_by(InfrastructureConnection.created_at.desc())).all()
        return {"items": [_connection_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/infrastructure/connections", status_code=status.HTTP_201_CREATED)
    def create_connection(org_id: str, payload: ConnectionCreate, response: Response, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        require_access(org_id, user, mutate=True)
        if payload.provider == "aws" and not configured.aws_platform_principal_arn:
            raise HTTPException(status_code=503, detail="AWS discovery is not configured on this BYOC installation")
        existing = db.scalar(select(InfrastructureConnection).where(
            InfrastructureConnection.organization_id == org_id,
            InfrastructureConnection.provider == payload.provider,
            InfrastructureConnection.name == payload.name,
        ))
        if existing:
            raise HTTPException(status_code=409, detail="A connection with this name already exists for the provider")
        regions = payload.regions or (["ap-south-1"] if payload.provider == "aws" else [])
        if len(regions) > configured.max_regions_per_connection:
            raise HTTPException(status_code=422, detail=f"Select no more than {configured.max_regions_per_connection} regions")
        connection_id = f"icn_{uuid.uuid4().hex}"
        external_id = secrets.token_urlsafe(36) if payload.provider == "aws" else None
        now = utc_now()
        row = InfrastructureConnection(
            id=connection_id, organization_id=org_id, provider=payload.provider,
            name=payload.name, scope_id=payload.scope_id, tenant_id=payload.tenant_id,
            role_arn=payload.role_arn, external_id=external_id,
            config_json={"regions": regions, "auth_mode": {"aws": "sts_assume_role_external_id", "azure": "azure_lighthouse_platform_identity", "gcp": "cloud_asset_workload_identity"}[payload.provider]},
            status="pending_authorization", created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        db.add(row)
        _audit(db, org_id, "cloud_connection.created", f"Created {payload.provider.upper()} read-only discovery connection", actor_sub=user["sub"], resource_id=connection_id, details={"provider": payload.provider, "scope_id": payload.scope_id})
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Connection name is already in use") from exc
        result = _connection_payload(row)
        if payload.provider == "aws":
            result["external_id"] = external_id  # Shown once; it is non-secret but should be copied into the customer role trust policy.
            result["platform_principal_arn"] = configured.aws_platform_principal_arn or None
            result["authorization_note"] = "Create a read-only IAM role in this account trusting the configured BYOC platform principal and requiring this ExternalId. The platform principal must be configured before a real scan can run."
        elif payload.provider == "azure":
            result["authorization_note"] = "Delegate this subscription to the BYOC platform service principal using Azure Lighthouse. The worker uses its managed/workload identity; do not provide a customer client secret."
        else:
            result["authorization_note"] = "Grant the BYOC platform Workload Identity Federation principal read-only Cloud Asset Inventory searchAllResources permission on this project. Do not upload service-account keys."
        return result

    @app.delete("/v1/organizations/{org_id}/infrastructure/connections/{connection_id}")
    def revoke_connection(org_id: str, connection_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, str]:
        require_access(org_id, user, mutate=True)
        row = db.get(InfrastructureConnection, connection_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Infrastructure connection not found")
        row.status = "revoked"
        row.updated_at = utc_now()
        _audit(db, org_id, "cloud_connection.revoked", f"Revoked {row.provider.upper()} discovery connection", actor_sub=user["sub"], resource_id=row.id)
        db.commit()
        return {"status": "revoked"}

    @app.post("/v1/organizations/{org_id}/infrastructure/connections/{connection_id}/discover", status_code=status.HTTP_202_ACCEPTED)
    def queue_cloud_discovery(org_id: str, connection_id: str, payload: DiscoveryRequest, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        row = db.get(InfrastructureConnection, connection_id)
        if row is None or row.organization_id != org_id or row.status == "revoked":
            raise HTTPException(status_code=404, detail="Active infrastructure connection not found")
        active = db.scalar(select(DiscoveryRun).where(
            DiscoveryRun.organization_id == org_id,
            DiscoveryRun.connection_id == connection_id,
            DiscoveryRun.status.in_(["queued", "running"]),
        ))
        if active:
            return {"run": _run_payload(active), "reused": True}
        run = DiscoveryRun(
            id=f"idsc_{uuid.uuid4().hex}", organization_id=org_id, source_type="cloud",
            connection_id=connection_id, agent_id=None,
            scope_json={"provider": row.provider, "scope_id": row.scope_id, "regions": row.config_json.get("regions", []), "refresh": payload.refresh},
            status="queued", requested_by_sub=user["sub"], created_at=utc_now(),
        )
        db.add(run)
        _audit(db, org_id, "discovery.queued", f"Queued read-only {row.provider.upper()} discovery", actor_sub=user["sub"], resource_id=run.id, details={"connection_id": connection_id})
        db.commit()
        db.refresh(run)
        return {"run": _run_payload(run), "reused": False}

    @app.get("/v1/organizations/{org_id}/infrastructure/agents")
    def list_agents(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(DiscoveryAgent).where(
            DiscoveryAgent.organization_id == org_id
        ).order_by(DiscoveryAgent.created_at.desc())).all()
        return {"items": [_agent_payload(row) for row in rows]}

    @app.post("/v1/organizations/{org_id}/infrastructure/agents", status_code=status.HTTP_201_CREATED)
    def create_agent(org_id: str, payload: AgentCreate, response: Response, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        require_access(org_id, user, mutate=True)
        # Count is bounded by a small per-organization quota below.
        existing_count = len(db.scalars(select(DiscoveryAgent.id).where(
            DiscoveryAgent.organization_id == org_id,
            DiscoveryAgent.status != "revoked",
        ).limit(51)).all())
        if existing_count >= 50:
            raise HTTPException(status_code=429, detail="This organization has reached the 50 discovery-agent limit")
        agent_id = f"iagt_{uuid.uuid4().hex}"
        token = "byoc_infra_enroll_" + secrets.token_urlsafe(36)
        now = utc_now()
        row = DiscoveryAgent(
            id=agent_id, organization_id=org_id, name=payload.name,
            agent_type=payload.agent_type, status="pending_enrollment",
            enrollment_token_hash=hash_token(token, configured.agent_token_pepper),
            enrollment_expires_at=now + timedelta(seconds=configured.agent_enrollment_ttl_seconds),
            agent_token_hash=None, created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        db.add(row)
        _audit(db, org_id, "discovery_agent.created", f"Created {payload.agent_type} discovery agent enrollment", actor_sub=user["sub"], resource_id=agent_id)
        db.commit()
        result = _agent_payload(row)
        result["enrollment_token"] = token
        result["enrollment_expires_at"] = utc_iso(row.enrollment_expires_at)
        result["install_hint"] = "Install the signed BYOC discovery-agent release, then enroll using an environment variable. Never pass the token as a command-line argument."
        return result

    @app.delete("/v1/organizations/{org_id}/infrastructure/agents/{agent_id}")
    def revoke_agent(org_id: str, agent_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, str]:
        require_access(org_id, user, mutate=True)
        row = db.get(DiscoveryAgent, agent_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Discovery agent not found")
        row.status = "revoked"
        row.agent_token_hash = None
        row.enrollment_token_hash = None
        row.enrollment_expires_at = None
        row.updated_at = utc_now()
        _audit(db, org_id, "discovery_agent.revoked", "Discovery agent credential revoked", actor_sub=user["sub"], resource_id=agent_id)
        db.commit()
        return {"status": "revoked"}

    @app.post("/v1/agents/enroll")
    def enroll_agent(payload: AgentEnroll, response: Response, db: Session = Depends(get_session)) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        row = db.get(DiscoveryAgent, payload.agent_id)
        if row is None or row.status != "pending_enrollment" or not row.enrollment_token_hash:
            raise HTTPException(status_code=404, detail="Discovery agent enrollment not found")
        supplied = hash_token(payload.enrollment_token, configured.agent_token_pepper)
        if not hmac.compare_digest(row.enrollment_token_hash, supplied):
            raise HTTPException(status_code=401, detail="Invalid enrollment token")
        if row.enrollment_expires_at is None or row.enrollment_expires_at.replace(tzinfo=row.enrollment_expires_at.tzinfo or timezone.utc) < utc_now():
            row.status = "expired"
            db.commit()
            raise HTTPException(status_code=410, detail="Discovery agent enrollment token expired")
        agent_token = "byoc_infra_agent_" + secrets.token_urlsafe(48)
        row.enrollment_token_hash = None
        row.enrollment_expires_at = None
        row.agent_token_hash = hash_token(agent_token, configured.agent_token_pepper)
        row.agent_version = payload.agent_version
        row.capabilities_json = payload.capabilities
        row.status = "connected"
        row.last_seen_at = utc_now()
        row.updated_at = utc_now()
        _audit(db, row.organization_id, "discovery_agent.enrolled", "Discovery agent enrolled", actor_type="agent", resource_id=row.id)
        db.commit()
        return {"agent_id": row.id, "agent_token": agent_token, "status": "connected"}

    @app.post("/v1/agents/heartbeat")
    def agent_heartbeat(payload: AgentHeartbeat, agent: DiscoveryAgent = Depends(agent_for_token), db: Session = Depends(get_session)) -> dict[str, str]:
        row = db.get(DiscoveryAgent, agent.id)
        row.agent_version = payload.agent_version
        row.capabilities_json = payload.capabilities
        row.last_seen_at = utc_now()
        row.status = "connected"
        row.updated_at = utc_now()
        db.commit()
        return {"status": "ok"}

    @app.post("/v1/organizations/{org_id}/infrastructure/agents/{agent_id}/discover", status_code=status.HTTP_202_ACCEPTED)
    def queue_agent_discovery(org_id: str, agent_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        row = db.get(DiscoveryAgent, agent_id)
        if row is None or row.organization_id != org_id or row.status != "connected":
            raise HTTPException(status_code=404, detail="Connected discovery agent not found")
        active = db.scalar(select(DiscoveryRun).where(
            DiscoveryRun.organization_id == org_id,
            DiscoveryRun.agent_id == agent_id,
            DiscoveryRun.status.in_(["queued", "running"]),
        ))
        if active:
            return {"run": _run_payload(active), "reused": True}
        run = DiscoveryRun(
            id=f"idsc_{uuid.uuid4().hex}", organization_id=org_id,
            source_type="agent", connection_id=None, agent_id=agent_id,
            scope_json={"agent_type": row.agent_type, "capabilities": row.capabilities_json or []},
            status="queued", requested_by_sub=user["sub"], created_at=utc_now(),
        )
        db.add(run)
        _audit(db, org_id, "discovery.queued", "Queued read-only local infrastructure discovery", actor_sub=user["sub"], resource_id=run.id, details={"agent_id": agent_id})
        db.commit()
        db.refresh(run)
        return {"run": _run_payload(run), "reused": False}

    @app.post("/v1/agents/jobs/claim")
    def claim_agent_job(agent: DiscoveryAgent = Depends(agent_for_token), db: Session = Depends(get_session)) -> dict[str, Any]:
        now = utc_now()
        expired = db.scalars(select(DiscoveryRun).where(
            DiscoveryRun.agent_id == agent.id,
            DiscoveryRun.status == "running",
            DiscoveryRun.lease_expires_at < now,
        ).with_for_update(skip_locked=True).limit(10)).all()
        for stale in expired:
            if stale.attempts < 3:
                stale.status = "queued"
                stale.lease_token_hash = None
                stale.lease_expires_at = None
            else:
                stale.status = "failed"
                stale.error_code = "agent_lease_expired"
                stale.error_summary = "Agent lease expired too many times; queue a new discovery snapshot"
                stale.completed_at = now
        run = db.scalar(select(DiscoveryRun).where(
            DiscoveryRun.agent_id == agent.id,
            DiscoveryRun.status == "queued",
        ).order_by(DiscoveryRun.created_at).with_for_update(skip_locked=True).limit(1))
        if run is None:
            db.commit()
            return {"job": None}
        lease = "byoc_infra_lease_" + secrets.token_urlsafe(32)
        run.status = "running"
        run.lease_token_hash = hash_token(lease, configured.agent_token_pepper)
        run.lease_expires_at = now + timedelta(seconds=configured.worker_lease_seconds)
        run.attempts += 1
        run.started_at = now
        agent.last_seen_at = now
        db.commit()
        return {"job": {"id": run.id, "phase": "discover", "lease_token": lease, "agent_type": agent.agent_type, "scope": run.scope_json}}

    @app.post("/v1/agents/jobs/{run_id}/lease")
    def renew_agent_lease(
        run_id: str, x_discovery_lease: str = Header(default=""),
        agent: DiscoveryAgent = Depends(agent_for_token), db: Session = Depends(get_session),
    ) -> dict[str, str]:
        run = db.get(DiscoveryRun, run_id)
        supplied = hash_token(x_discovery_lease, configured.agent_token_pepper)
        if run is None or run.agent_id != agent.id or run.status != "running" or not run.lease_token_hash or not hmac.compare_digest(run.lease_token_hash, supplied):
            raise HTTPException(status_code=409, detail="Discovery job lease is invalid or has been superseded")
        run.lease_expires_at = utc_now() + timedelta(seconds=configured.worker_lease_seconds)
        db.commit()
        return {"status": "renewed"}

    @app.post("/v1/agents/jobs/{run_id}/complete")
    def complete_agent_job(
        run_id: str, payload: AgentDiscoveryResult,
        x_discovery_lease: str = Header(default=""),
        agent: DiscoveryAgent = Depends(agent_for_token), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        run = db.get(DiscoveryRun, run_id)
        if run is None or run.agent_id != agent.id or run.organization_id != agent.organization_id:
            raise HTTPException(status_code=404, detail="Discovery job not found")
        expected = hash_token(x_discovery_lease, configured.agent_token_pepper)
        if run.status != "running" or not run.lease_token_hash or not hmac.compare_digest(run.lease_token_hash, expected):
            raise HTTPException(status_code=409, detail="Discovery job lease is invalid or has been superseded")
        if run.lease_expires_at is None or run.lease_expires_at.replace(tzinfo=run.lease_expires_at.tzinfo or timezone.utc) < utc_now():
            raise HTTPException(status_code=409, detail="Discovery job lease expired; a new snapshot is required")
        if payload.succeeded:
            provider = {"docker_host": "docker", "kubernetes": "kubernetes", "on_prem": "onprem", "vm": "onprem"}[agent.agent_type]
            try:
                _record_inventory(db, run, [item.model_dump() for item in payload.items], provider=provider, max_resources=configured.max_resources_per_run)
            except ValueError as exc:
                db.rollback()
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            run.status = "completed"
            run.error_code = None
            run.error_summary = None
            run.completed_at = utc_now()
            agent.capabilities_json = payload.capabilities
            agent.agent_version = payload.agent_version
            agent.last_seen_at = utc_now()
            agent.status = "connected"
            _audit(db, run.organization_id, "discovery.completed", f"Agent discovery completed ({run.item_count} resources)", actor_type="agent", resource_id=run.id, details={"item_count": run.item_count})
        else:
            run.status = "failed"
            run.error_code = payload.error_code or "agent_discovery_failed"
            run.error_summary = _safe_error(payload.error_summary) or "Agent discovery failed"
            run.completed_at = utc_now()
            _audit(db, run.organization_id, "discovery.failed", "Agent discovery failed", actor_type="agent", resource_id=run.id, details={"error_code": run.error_code})
        run.lease_token_hash = None
        run.lease_expires_at = None
        db.commit()
        return _run_payload(run)

    @app.get("/v1/organizations/{org_id}/infrastructure/runs")
    def list_runs(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(DiscoveryRun).where(
            DiscoveryRun.organization_id == org_id
        ).order_by(DiscoveryRun.created_at.desc()).limit(limit)).all()
        return {"items": [_run_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/infrastructure/runs/{run_id}")
    def get_run(org_id: str, run_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.get(DiscoveryRun, run_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Discovery run not found")
        return _run_payload(row)

    @app.get("/v1/organizations/{org_id}/infrastructure/inventory")
    def list_inventory(
        org_id: str, provider: str | None = None, resource_type: str | None = None,
        inventory_status: str | None = None, limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        query = select(InventoryResource).where(InventoryResource.organization_id == org_id)
        if provider:
            query = query.where(InventoryResource.provider == provider)
        if resource_type:
            query = query.where(InventoryResource.resource_type == resource_type)
        if inventory_status:
            query = query.where(InventoryResource.inventory_status == inventory_status)
        rows = db.scalars(query.order_by(InventoryResource.last_seen_at.desc()).offset(offset).limit(limit)).all()
        return {"items": [_inventory_payload(row) for row in rows], "limit": limit, "offset": offset}

    @app.get("/v1/organizations/{org_id}/infrastructure/inventory/{resource_id}")
    def get_inventory_item(org_id: str, resource_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.get(InventoryResource, resource_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Inventory resource not found")
        return _inventory_payload(row)

    @app.get("/v1/organizations/{org_id}/infrastructure/adoption/capabilities")
    def adoption_capabilities(org_id: str, user: dict = Depends(get_current_user)) -> dict[str, Any]:
        require_access(org_id, user)
        return {
            "version": "0.8.0",
            "execution_model": "customer_controlled_terraform_import",
            "supported_providers": ["aws"],
            "supported_resource_types": {
                "aws": {
                    "ec2.instance": "aws_instance",
                    "ec2.vpc": "aws_vpc",
                    "ec2.subnet": "aws_subnet",
                    "ec2.security_group": "aws_security_group",
                    "s3.bucket": "aws_s3_bucket",
                    "rds.db_instance": "aws_db_instance",
                    "eks.cluster": "aws_eks_cluster",
                    "ecs.cluster": "aws_ecs_cluster",
                }
            },
            "state_management": "customer_owned_backend",
            "platform_state_storage": False,
            "platform_apply": False,
            "notes": [
                "Only recently discovered, present AWS cloud resources are eligible in v0.8.",
                "Azure, GCP, Docker, Compose, Kubernetes-agent and VM-agent imports are not enabled yet.",
                "The customer reviews and applies the Terraform import plan in their own environment.",
                "BYOC records customer-reported completion, not independent proof of Terraform state contents.",
            ],
        }

    def _adoption_inventory_rows(
        org_id: str, resource_ids: list[str], db: Session, *, for_update: bool = False,
    ) -> list[InventoryResource]:
        statement = select(InventoryResource).where(
            InventoryResource.organization_id == org_id,
            InventoryResource.id.in_(resource_ids),
        ).order_by(InventoryResource.id)
        if for_update:
            statement = statement.with_for_update()
        rows = db.scalars(statement).all()
        if len(rows) != len(resource_ids):
            raise HTTPException(status_code=404, detail="One or more inventory resources were not found in this organization")
        return rows

    def _assess_adoption_rows(org_id: str, rows: list[InventoryResource], db: Session) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        now = utc_now()
        for row in rows:
            result: dict[str, Any] = {
                "inventory_resource_id": row.id, "name": row.name,
                "provider": row.provider, "resource_type": row.resource_type,
                "resource_id": row.resource_id, "region": row.region,
                "eligible": False, "reason": None, "terraform_type": None,
                "terraform_address_preview": None, "import_id": None,
            }
            if row.inventory_status != "present":
                result["reason"] = "resource_not_present_in_latest_inventory"
                results.append(result)
                continue
            if row.source_type != "cloud" or not row.connection_id:
                result["reason"] = "v0_8_adoption_requires_a_cloud_account_inventory_resource"
                results.append(result)
                continue
            if row.last_seen_at is None or (now - row.last_seen_at.replace(tzinfo=row.last_seen_at.tzinfo or timezone.utc)).total_seconds() > 86400:
                result["reason"] = "inventory_is_older_than_24_hours_refresh_discovery"
                results.append(result)
                continue
            connection = db.get(InfrastructureConnection, row.connection_id)
            if connection is None or connection.organization_id != org_id or connection.status != "connected":
                result["reason"] = "source_cloud_connection_is_not_active"
                results.append(result)
                continue
            existing = db.scalar(select(InfrastructureAdoptionResource).where(
                InfrastructureAdoptionResource.organization_id == org_id,
                InfrastructureAdoptionResource.inventory_resource_id == row.id,
            ))
            if existing is not None:
                result["reason"] = "resource_already_has_an_adoption_record"
                result["adoption_status"] = existing.status
                results.append(result)
                continue
            item = _inventory_payload(row)
            try:
                mapping = map_aws_import(item, connection.scope_id)
            except AdoptionValidationError as exc:
                result["reason"] = str(exc)
                results.append(result)
                continue
            result.update({
                "eligible": True, "reason": None,
                "terraform_type": mapping.terraform_type,
                "terraform_address_preview": f"{mapping.terraform_type}.{mapping.label}",
                "import_id": mapping.import_id,
                "account_id": mapping.account_id,
            })
            results.append(result)
        return results

    @app.post("/v1/organizations/{org_id}/infrastructure/adoption/assess")
    def assess_adoption(
        org_id: str, payload: AdoptionAssessRequest,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user)
        require_feature(org_id, "infrastructure_adoption")
        rows = _adoption_inventory_rows(org_id, payload.inventory_resource_ids, db)
        return {"items": _assess_adoption_rows(org_id, rows, db), "supported_provider_scope": "aws_only_in_v0_8"}

    @app.post("/v1/organizations/{org_id}/infrastructure/adoption/bundles", status_code=status.HTTP_201_CREATED)
    def create_adoption_bundle(
        org_id: str, payload: AdoptionBundleCreate, response: Response,
        idempotency_key: str = Header(default="", alias="Idempotency-Key"),
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        require_feature(org_id, "infrastructure_adoption")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", idempotency_key or ""):
            raise HTTPException(status_code=400, detail="A valid Idempotency-Key header (8-128 safe characters) is required")
        request_body = payload.model_dump(mode="json")
        # Resource selection is a set; request ordering must not change idempotency.
        request_body["inventory_resource_ids"] = sorted(request_body["inventory_resource_ids"])
        request_fingerprint = hashlib.sha256(json.dumps(request_body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        idempotency_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
        existing_bundle = db.scalar(select(InfrastructureAdoptionBundle).where(
            InfrastructureAdoptionBundle.organization_id == org_id,
            InfrastructureAdoptionBundle.idempotency_key_hash == idempotency_hash,
        ))
        if existing_bundle is not None:
            if existing_bundle.request_fingerprint != request_fingerprint:
                raise HTTPException(status_code=409, detail="Idempotency key was already used with a different adoption request")
            response.status_code = status.HTTP_200_OK
            response.headers["Cache-Control"] = "no-store"
            return {"bundle": _adoption_bundle_payload(existing_bundle), "reused": True}

        # Lock inventory and the owning connection for the whole bundle transaction.
        # This prevents two concurrent requests from adopting the same inventory rows
        # while another request or disconnect operation changes their ownership.
        rows = _adoption_inventory_rows(org_id, payload.inventory_resource_ids, db, for_update=True)
        # A concurrent request with the same key may have committed while this
        # request waited for the inventory row locks. Re-check before eligibility.
        existing_bundle = db.scalar(select(InfrastructureAdoptionBundle).where(
            InfrastructureAdoptionBundle.organization_id == org_id,
            InfrastructureAdoptionBundle.idempotency_key_hash == idempotency_hash,
        ))
        if existing_bundle is not None:
            if existing_bundle.request_fingerprint != request_fingerprint:
                raise HTTPException(status_code=409, detail="Idempotency key was already used with a different adoption request")
            response.status_code = status.HTTP_200_OK
            response.headers["Cache-Control"] = "no-store"
            return {"bundle": _adoption_bundle_payload(existing_bundle), "reused": True}

        assessments = _assess_adoption_rows(org_id, rows, db)
        ineligible = [item for item in assessments if not item["eligible"]]
        if ineligible:
            if any(item.get("reason") == "resource_already_has_an_adoption_record" for item in ineligible):
                raise HTTPException(status_code=409, detail={"message": "One or more selected resources are already included in an adoption bundle", "items": ineligible})
            raise HTTPException(status_code=422, detail={"message": "Some resources are not eligible for adoption", "items": ineligible})
        connection_ids = {row.connection_id for row in rows}
        providers = {row.provider for row in rows}
        if len(connection_ids) != 1 or len(providers) != 1 or providers != {"aws"}:
            raise HTTPException(status_code=422, detail="A bundle must contain AWS resources from one active cloud connection")
        connection = db.scalar(select(InfrastructureConnection).where(
            InfrastructureConnection.id == next(iter(connection_ids)),
            InfrastructureConnection.organization_id == org_id,
        ).with_for_update())
        if connection is None or connection.status != "connected":
            raise HTTPException(status_code=409, detail="The source cloud connection is not active")

        item_payloads = []
        mappings = []
        for row in rows:
            item = _inventory_payload(row)
            item["inventory_resource_id"] = row.id
            item["tags"] = row.tags_json or {}
            item["metadata"] = row.metadata_json or {}
            item_payloads.append(item)
            try:
                mappings.append(map_aws_import(item, connection.scope_id))
            except AdoptionValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        bundle_id = f"iab_{uuid.uuid4().hex}"
        backend = {"mode": payload.state_backend_mode}
        if payload.state_backend_mode == "s3":
            backend.update({
                "bucket": payload.backend_bucket, "key": payload.backend_key,
                "region": payload.backend_region, "kms_key_id": payload.backend_kms_key_id,
            })
        try:
            files = build_adoption_files(
                item_payloads, mappings, bundle_id=bundle_id,
                account_id=connection.scope_id, state_backend=backend,
            )
        except AdoptionValidationError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        zip_bytes = deterministic_zip(files)
        now = utc_now()
        manifest = json.loads(files["adoption-manifest.json"])
        bundle = InfrastructureAdoptionBundle(
            id=bundle_id, organization_id=org_id, connection_id=connection.id,
            provider="aws", account_id=connection.scope_id, status="bundle_ready",
            state_backend_mode=payload.state_backend_mode, state_backend_json=backend,
            files_json=files, manifest_json=manifest, bundle_sha256=sha256_hex(zip_bytes),
            request_fingerprint=request_fingerprint, idempotency_key_hash=idempotency_hash,
            created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        db.add(bundle)
        for item, mapping in zip(item_payloads, mappings, strict=True):
            db.add(InfrastructureAdoptionResource(
                id=f"iadres_{uuid.uuid4().hex}", organization_id=org_id,
                bundle_id=bundle_id, inventory_resource_id=item["inventory_resource_id"],
                provider="aws", resource_type=item["resource_type"], resource_id=item["resource_id"],
                terraform_type=mapping.terraform_type,
                terraform_address=f"{mapping.terraform_type}.{mapping.label}",
                import_id=mapping.import_id, region=mapping.region,
                status="bundle_ready", baseline_fingerprint=None,
                observed_fingerprint=None, change_status="not_reported",
                last_observed_at=None, created_at=now, updated_at=now,
            ))
        _audit(db, org_id, "infrastructure.adoption_bundle.created", f"Generated customer-controlled Terraform import bundle for {len(rows)} AWS resources", actor_sub=user["sub"], resource_id=bundle_id, details={"resource_count": len(rows), "provider": "aws", "bundle_sha256": bundle.bundle_sha256, "state_backend_mode": payload.state_backend_mode})
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            # Resolve a concurrent retry deterministically. A key may be replayed
            # only for the exact same canonical request body.
            concurrent_bundle = db.scalar(select(InfrastructureAdoptionBundle).where(
                InfrastructureAdoptionBundle.organization_id == org_id,
                InfrastructureAdoptionBundle.idempotency_key_hash == idempotency_hash,
            ))
            if concurrent_bundle is not None:
                if concurrent_bundle.request_fingerprint != request_fingerprint:
                    raise HTTPException(status_code=409, detail="Idempotency key was already used with a different adoption request") from exc
                response.status_code = status.HTTP_200_OK
                response.headers["Cache-Control"] = "no-store"
                return {"bundle": _adoption_bundle_payload(concurrent_bundle), "reused": True}
            raise HTTPException(status_code=409, detail="One or more resources were adopted concurrently; refresh the inventory and reassess") from exc
        db.refresh(bundle)
        response.headers["Cache-Control"] = "no-store"
        return {"bundle": _adoption_bundle_payload(bundle), "reused": False}

    @app.get("/v1/organizations/{org_id}/infrastructure/adoption/bundles")
    def list_adoption_bundles(org_id: str, limit: int = Query(default=50, ge=1, le=200), user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(InfrastructureAdoptionBundle).where(
            InfrastructureAdoptionBundle.organization_id == org_id,
        ).order_by(InfrastructureAdoptionBundle.created_at.desc()).limit(limit)).all()
        return {"items": [_adoption_bundle_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/infrastructure/adoption/bundles/{bundle_id}")
    def get_adoption_bundle(org_id: str, bundle_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        row = db.get(InfrastructureAdoptionBundle, bundle_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Adoption bundle not found")
        resources = db.scalars(select(InfrastructureAdoptionResource).where(
            InfrastructureAdoptionResource.organization_id == org_id,
            InfrastructureAdoptionResource.bundle_id == bundle_id,
        ).order_by(InfrastructureAdoptionResource.created_at)).all()
        return {"bundle": _adoption_bundle_payload(row), "resources": [_adoption_resource_payload(item) for item in resources], "manifest": row.manifest_json}

    @app.delete("/v1/organizations/{org_id}/infrastructure/adoption/bundles/{bundle_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_adoption_bundle(
        org_id: str, bundle_id: str,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> Response:
        require_access(org_id, user, mutate=True)
        require_feature(org_id, "infrastructure_adoption")
        bundle = db.scalar(select(InfrastructureAdoptionBundle).where(
            InfrastructureAdoptionBundle.id == bundle_id,
            InfrastructureAdoptionBundle.organization_id == org_id,
        ).with_for_update())
        if bundle is None:
            raise HTTPException(status_code=404, detail="Adoption bundle not found")
        _audit(
            db, org_id, "infrastructure.adoption_bundle.deleted",
            "Deleted BYOC's adoption bundle metadata; customer Terraform state and cloud resources were not changed",
            actor_sub=user["sub"], resource_id=bundle_id,
            details={"bundle_sha256": bundle.bundle_sha256, "customer_reported_imported": bundle.imported_report_json is not None},
        )
        db.delete(bundle)
        db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/v1/organizations/{org_id}/infrastructure/adoption/bundles/{bundle_id}/download")
    def download_adoption_bundle(org_id: str, bundle_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> Response:
        require_access(org_id, user)
        row = db.get(InfrastructureAdoptionBundle, bundle_id)
        if row is None or row.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Adoption bundle not found")
        content = deterministic_zip(row.files_json or {})
        if not hmac.compare_digest(sha256_hex(content), row.bundle_sha256):
            raise HTTPException(status_code=500, detail="Stored adoption artifact integrity check failed")
        return Response(
            content=content, media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="byoc-adoption-{bundle_id}.zip"', "Cache-Control": "no-store", "X-Content-SHA256": row.bundle_sha256},
        )

    @app.post("/v1/organizations/{org_id}/infrastructure/adoption/bundles/{bundle_id}/report")
    def report_adoption_import(
        org_id: str, bundle_id: str, payload: AdoptionImportReport,
        user: dict = Depends(get_current_user), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        require_access(org_id, user, mutate=True)
        require_feature(org_id, "infrastructure_adoption")
        bundle = db.get(InfrastructureAdoptionBundle, bundle_id)
        if bundle is None or bundle.organization_id != org_id:
            raise HTTPException(status_code=404, detail="Adoption bundle not found")
        if payload.backend_mode != bundle.state_backend_mode:
            raise HTTPException(status_code=422, detail="Reported state backend mode does not match the generated bundle")
        cases = db.scalars(select(InfrastructureAdoptionResource).where(
            InfrastructureAdoptionResource.organization_id == org_id,
            InfrastructureAdoptionResource.bundle_id == bundle_id,
        )).all()
        expected = {(row.terraform_address, row.terraform_type, row.import_id) for row in cases}
        reported = {(row.address, row.terraform_type, row.remote_id) for row in payload.resources}
        if reported != expected:
            raise HTTPException(status_code=422, detail="Import report does not exactly match the resources in this bundle")
        report_data = {
            "state_serial": payload.state_serial, "backend_mode": payload.backend_mode,
            "source_commit": payload.source_commit,
            "resources": [item.model_dump(mode="json") for item in payload.resources],
            "verification": "customer_reported_not_independently_verified",
        }
        now = utc_now()
        if bundle.imported_report_json is not None:
            if bundle.imported_report_json == report_data:
                return {"bundle": _adoption_bundle_payload(bundle), "reused": True}
            raise HTTPException(status_code=409, detail="A different import report has already been recorded for this bundle")
        bundle.status = "customer_reported_imported"
        bundle.imported_report_json = report_data
        bundle.imported_reported_at = now
        bundle.updated_at = now
        for adopted in cases:
            inventory_row = db.get(InventoryResource, adopted.inventory_resource_id)
            if inventory_row is None or inventory_row.organization_id != org_id:
                raise HTTPException(status_code=409, detail="An inventory resource disappeared before the import report was recorded")
            adopted.status = "customer_reported_imported"
            adopted.baseline_fingerprint = resource_fingerprint(_inventory_payload(inventory_row))
            adopted.observed_fingerprint = adopted.baseline_fingerprint
            adopted.change_status = "unchanged_since_customer_reported_import"
            adopted.last_observed_at = now
            adopted.updated_at = now
        _audit(db, org_id, "infrastructure.adoption_bundle.customer_reported", f"Customer reported importing {len(cases)} resources into its Terraform state", actor_sub=user["sub"], resource_id=bundle_id, details={"resource_count": len(cases), "state_serial": payload.state_serial, "verification": "customer_reported_not_independently_verified"})
        db.commit()
        db.refresh(bundle)
        return {"bundle": _adoption_bundle_payload(bundle), "reused": False, "verification": "customer_reported_not_independently_verified"}

    @app.get("/v1/organizations/{org_id}/infrastructure/adoption/resources")
    def list_adoption_resources(org_id: str, user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(InfrastructureAdoptionResource).where(
            InfrastructureAdoptionResource.organization_id == org_id,
        ).order_by(InfrastructureAdoptionResource.updated_at.desc())).all()
        return {"items": [_adoption_resource_payload(row) for row in rows]}

    @app.get("/v1/organizations/{org_id}/infrastructure/audit")
    def list_audit(org_id: str, limit: int = Query(default=100, ge=1, le=500), user: dict = Depends(get_current_user), db: Session = Depends(get_session)) -> dict[str, Any]:
        require_access(org_id, user)
        rows = db.scalars(select(InfrastructureAuditEvent).where(
            InfrastructureAuditEvent.organization_id == org_id
        ).order_by(InfrastructureAuditEvent.created_at.desc()).limit(limit)).all()
        return {"items": [{"id": x.id, "actor_type": x.actor_type, "actor_sub": x.actor_sub, "event_type": x.event_type, "resource_id": x.resource_id, "summary": x.summary, "details": x.details_json, "created_at": utc_iso(x.created_at)} for x in rows]}

    # Internal worker endpoints use a separate shared service key. They never accept customer JWTs.
    @app.get("/v1/internal/discovery-runs/claim")
    def claim_cloud_run(x_internal_service_key: str = Header(default=""), db: Session = Depends(get_session)) -> dict[str, Any]:
        if not configured.worker_service_key or not hmac.compare_digest(x_internal_service_key, configured.worker_service_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")
        now = utc_now()
        expired = db.scalars(select(DiscoveryRun).where(
            DiscoveryRun.source_type == "cloud", DiscoveryRun.status == "running",
            DiscoveryRun.lease_expires_at < now,
        ).with_for_update(skip_locked=True).limit(20)).all()
        for stale in expired:
            if stale.attempts < 3:
                stale.status = "queued"
                stale.lease_token_hash = None
                stale.lease_expires_at = None
            else:
                stale.status = "failed"
                stale.error_code = "worker_lease_expired"
                stale.error_summary = "Discovery worker lease expired too many times; retry after checking provider activity"
                stale.completed_at = now
        run = db.scalar(select(DiscoveryRun).where(
            DiscoveryRun.source_type == "cloud", DiscoveryRun.status == "queued",
        ).order_by(DiscoveryRun.created_at).with_for_update(skip_locked=True).limit(1))
        if run is None:
            db.commit()
            return {"job": None}
        lease = "byoc_cloud_lease_" + secrets.token_urlsafe(32)
        run.status = "running"
        run.lease_token_hash = hash_token(lease, configured.agent_token_pepper)
        run.attempts += 1
        run.started_at = now
        run.lease_expires_at = now + timedelta(seconds=configured.worker_lease_seconds)
        db.commit()
        connection = db.get(InfrastructureConnection, run.connection_id)
        if connection is None or connection.status == "revoked":
            run.status = "failed"
            run.error_code = "connection_revoked"
            run.error_summary = "Connection was revoked before discovery started"
            run.completed_at = utc_now()
            db.commit()
            return {"job": None}
        return {"job": {"id": run.id, "lease_token": lease, "organization_id": run.organization_id, "connection_id": connection.id, "provider": connection.provider, "scope_id": connection.scope_id, "tenant_id": connection.tenant_id, "role_arn": connection.role_arn, "external_id": connection.external_id, "regions": connection.config_json.get("regions", [])}}

    @app.post("/v1/internal/discovery-runs/{run_id}/lease")
    def renew_cloud_lease(
        run_id: str, x_discovery_lease: str = Header(default=""),
        x_internal_service_key: str = Header(default=""), db: Session = Depends(get_session),
    ) -> dict[str, str]:
        if not configured.worker_service_key or not hmac.compare_digest(x_internal_service_key, configured.worker_service_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")
        run = db.get(DiscoveryRun, run_id)
        supplied = hash_token(x_discovery_lease, configured.agent_token_pepper)
        if run is None or run.source_type != "cloud" or run.status != "running" or not run.lease_token_hash or not hmac.compare_digest(run.lease_token_hash, supplied):
            raise HTTPException(status_code=409, detail="Cloud discovery worker lease is invalid or has been superseded")
        run.lease_expires_at = utc_now() + timedelta(seconds=configured.worker_lease_seconds)
        db.commit()
        return {"status": "renewed"}

    @app.post("/v1/internal/discovery-runs/{run_id}/complete")
    def complete_cloud_run(
        run_id: str, payload: dict[str, Any],
        x_discovery_lease: str = Header(default=""),
        x_internal_service_key: str = Header(default=""), db: Session = Depends(get_session),
    ) -> dict[str, Any]:
        if not configured.worker_service_key or not hmac.compare_digest(x_internal_service_key, configured.worker_service_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")
        run = db.get(DiscoveryRun, run_id)
        if run is None or run.source_type != "cloud" or run.status != "running":
            raise HTTPException(status_code=404, detail="Active cloud discovery run not found")
        supplied_lease = hash_token(x_discovery_lease, configured.agent_token_pepper)
        if not run.lease_token_hash or not hmac.compare_digest(run.lease_token_hash, supplied_lease):
            raise HTTPException(status_code=409, detail="Cloud discovery worker lease is invalid or has been superseded")
        if run.lease_expires_at is None or run.lease_expires_at.replace(tzinfo=run.lease_expires_at.tzinfo or timezone.utc) < utc_now():
            raise HTTPException(status_code=409, detail="Cloud discovery worker lease expired; result rejected")
        succeeded = bool(payload.get("succeeded"))
        if succeeded:
            items = payload.get("items")
            if not isinstance(items, list):
                raise HTTPException(status_code=422, detail="Discovery worker returned invalid inventory")
            connection = db.get(InfrastructureConnection, run.connection_id)
            if connection is None or connection.status == "revoked":
                run.status = "failed"
                run.error_code = "connection_revoked"
                run.error_summary = "Connection was revoked during discovery"
                run.completed_at = utc_now()
            else:
                try:
                    _record_inventory(db, run, items, provider=connection.provider, max_resources=configured.max_resources_per_run)
                except ValueError as exc:
                    db.rollback()
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                run.status = "completed"
                run.completed_at = utc_now()
                connection.status = "connected"
                connection.last_verified_at = utc_now()
                connection.last_error_code = None
                connection.updated_at = utc_now()
                _audit(db, run.organization_id, "discovery.completed", f"{connection.provider.upper()} discovery completed ({run.item_count} resources)", actor_type="worker", resource_id=run.id, details={"item_count": run.item_count})
        else:
            run.status = "failed"
            run.error_code = str(payload.get("error_code") or "provider_discovery_failed")[:64]
            run.error_summary = _safe_error(str(payload.get("error_summary") or "Provider discovery failed"))
            run.completed_at = utc_now()
            connection = db.get(InfrastructureConnection, run.connection_id)
            if connection:
                connection.status = "error"
                connection.last_error_code = run.error_code
                connection.updated_at = utc_now()
            _audit(db, run.organization_id, "discovery.failed", "Cloud discovery failed", actor_type="worker", resource_id=run.id, details={"error_code": run.error_code})
        run.lease_token_hash = None
        run.lease_expires_at = None
        db.commit()
        db.refresh(run)
        return _run_payload(run)

    return app


app = create_app()
