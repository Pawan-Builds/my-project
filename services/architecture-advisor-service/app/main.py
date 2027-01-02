from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, select, text
from sqlalchemy.exc import IntegrityError

from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware
from app.db import (
    ArchitectureDesign,
    ArchitectureVersion,
    PricingRate,
    PricingSnapshot,
    build_engine,
    build_session_factory,
    initialize_schema,
    utcnow,
)
from app.recommender import customize, recommend
from app.schemas import (
    ArchitectureDraftRequest,
    ArchitectureVersionRequest,
    CostEstimateRequest,
    CustomizeRequest,
    PricingSnapshotRequest,
    RecommendationRequest,
)

EntitlementChecker = Callable[[str], dict]
MembershipChecker = Callable[[str, str], bool]
RoleChecker = Callable[[str, str], str | None]


def remote_membership_checker(org_id: str, subject: str) -> bool:
    base_url = os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/")
    internal_key = os.getenv("INTERNAL_SERVICE_KEY", "")
    try:
        response = httpx.get(
            f"{base_url}/v1/internal/organizations/{org_id}/members/{subject}",
            headers={"X-Internal-Service-Key": internal_key},
            timeout=3.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Organization service is temporarily unavailable") from exc
    if response.status_code == 404:
        return False
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify organization membership")
    return True


def remote_membership_role_checker(org_id: str, subject: str) -> str | None:
    base_url = os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/")
    internal_key = os.getenv("INTERNAL_SERVICE_KEY", "")
    try:
        response = httpx.get(
            f"{base_url}/v1/internal/organizations/{org_id}/members/{subject}",
            headers={"X-Internal-Service-Key": internal_key},
            timeout=3.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Organization service is temporarily unavailable") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify organization role")
    role = response.json().get("role")
    return role if role in {"owner", "admin", "developer", "viewer"} else None


def remote_entitlement_checker(org_id: str) -> dict:
    base_url = os.getenv("ENTITLEMENTS_URL", "http://localhost:8003").rstrip("/")
    internal_key = os.getenv("INTERNAL_SERVICE_KEY", "")
    try:
        response = httpx.get(
            f"{base_url}/v1/entitlements/{org_id}",
            headers={"X-Internal-Service-Key": internal_key},
            timeout=3.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Entitlement service is temporarily unavailable") from exc
    if response.status_code == 404:
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify product entitlement")
    data = response.json()
    if not data.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    return data


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _design_summary(design: ArchitectureDesign, latest: ArchitectureVersion | None = None) -> dict:
    return {
        "id": design.id,
        "org_id": design.org_id,
        "project_name": design.project_name,
        "status": design.status,
        "current_version": design.current_version,
        "created_at": _iso(design.created_at),
        "updated_at": _iso(design.updated_at),
        "latest_payload": latest.payload if latest else None,
    }


def _require_workspace(app: FastAPI, org_id: str, user: dict, feature: str = "architecture_advisor") -> dict:
    if not app.state.membership_checker(org_id, user["sub"]):
        raise HTTPException(status_code=404, detail="Organization not found")
    entitlement = app.state.entitlement_checker(org_id)
    if not entitlement.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if not entitlement.get("features", {}).get(feature, False):
        raise HTTPException(status_code=403, detail=f"The {feature.replace('_', ' ')} feature is not included in this entitlement")
    return entitlement


def _required_rate_codes(payload: CostEstimateRequest) -> list[tuple[str, str, Decimal]]:
    hours = Decimal(payload.monthly_hours)
    replicas = Decimal(payload.replicas)
    items: list[tuple[str, str, Decimal]] = [
        ("compute.vcpu_hour", "vCPU-hour", Decimal(str(payload.compute_vcpu)) * replicas * hours),
        ("compute.memory_gb_hour", "GB-hour", Decimal(str(payload.memory_gb)) * replicas * hours),
    ]
    if payload.storage_gb > 0:
        items.append(("storage.gb_month", "GB-month", Decimal(str(payload.storage_gb))))
    if payload.monthly_egress_gb > 0:
        items.append(("network.egress_gb", "GB", Decimal(str(payload.monthly_egress_gb))))
    if payload.database != "none":
        items.append(("database.instance_hour", "instance-hour", hours))
    if payload.backup_gb > 0:
        items.append(("backup.gb_month", "GB-month", Decimal(str(payload.backup_gb))))
    return items


def create_app(
    entitlement_checker: EntitlementChecker = remote_entitlement_checker,
    membership_checker: MembershipChecker = remote_membership_checker,
    database_url: str | None = None,
    *,
    role_checker: RoleChecker = remote_membership_role_checker,
) -> FastAPI:
    app = FastAPI(
        title="BYOC Architecture Studio and Cost Estimation",
        version="0.14.0",
        description=(
            "Tenant-scoped, versioned architecture drafts and transparent cost models. "
            "Design and estimate endpoints never provision or mutate cloud resources."
        ),
    )
    app.state.entitlement_checker = entitlement_checker
    app.state.membership_checker = membership_checker
    app.state.role_checker = role_checker
    app.state._finops_internal_service_key = os.getenv("INTERNAL_SERVICE_KEY", "")
    engine = build_engine(database_url)
    auto_create = os.getenv("ARCHITECTURE_AUTO_CREATE_SCHEMA", "true").strip().lower() in {"1", "true", "yes", "on"}
    # Unit tests use an isolated in-memory SQLite database. Development may opt in to
    # metadata creation; production must apply the versioned SQL migration out of band.
    if database_url and database_url.startswith("sqlite"):
        initialize_schema(engine, True)
    else:
        initialize_schema(engine, auto_create)
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Pricing-Import-Token"],
    )
    app.add_middleware(ObservabilityMiddleware, service_name="architecture-advisor-service", version="0.36.0")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "architecture-advisor-service", "version": "0.14.0"}

    @app.get("/ready")
    def ready() -> dict:
        try:
            with app.state.engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception as exc:  # readiness must fail closed for DB-dependent routes
            raise HTTPException(status_code=503, detail="Architecture database is unavailable") from exc
        return {"status": "ready", "service": "architecture-advisor-service", "version": "0.14.0"}

    @app.post("/v1/recommendations")
    def create_recommendations(payload: RecommendationRequest, user: dict = Depends(get_current_user)) -> dict:
        _require_workspace(app, payload.org_id, user, "architecture_advisor")
        return recommend(payload)

    @app.post("/v1/architectures/customize")
    def customize_architecture(payload: CustomizeRequest, user: dict = Depends(get_current_user)) -> dict:
        _require_workspace(app, payload.org_id, user, "architecture_advisor")
        return customize(payload.model_dump())

    @app.post("/v1/architectures", status_code=201)
    def create_architecture(payload: ArchitectureDraftRequest, user: dict = Depends(get_current_user)) -> dict:
        _require_workspace(app, payload.org_id, user, "architecture_builder")
        design_id = str(uuid.uuid4())
        payload_dict = payload.model_dump(mode="json")
        now = utcnow()
        with app.state.session_factory() as db:  # type: Session
            design = ArchitectureDesign(
                id=design_id,
                org_id=payload.org_id,
                project_name=payload.project_name,
                status="draft",
                current_version=1,
                created_by_sub=user["sub"],
                created_at=now,
                updated_at=now,
            )
            version = ArchitectureVersion(
                id=str(uuid.uuid4()), design_id=design_id, org_id=payload.org_id, version=1,
                payload=payload_dict, change_note="Initial architecture draft", created_by_sub=user["sub"], created_at=now,
            )
            db.add_all([design, version])
            db.commit()
            return {**_design_summary(design, version), "versions": [{"version": 1, "change_note": version.change_note, "created_at": _iso(now)}]}

    @app.get("/v1/architectures")
    def list_architectures(
        org_id: str = Query(min_length=3, max_length=128),
        user: dict = Depends(get_current_user),
    ) -> dict:
        _require_workspace(app, org_id, user, "architecture_builder")
        with app.state.session_factory() as db:
            designs = db.scalars(
                select(ArchitectureDesign).where(ArchitectureDesign.org_id == org_id)
                .order_by(desc(ArchitectureDesign.updated_at)).limit(100)
            ).all()
            items = []
            for design in designs:
                latest = db.scalar(
                    select(ArchitectureVersion).where(
                        ArchitectureVersion.design_id == design.id,
                        ArchitectureVersion.org_id == org_id,
                        ArchitectureVersion.version == design.current_version,
                    )
                )
                items.append(_design_summary(design, latest))
            return {"items": items, "count": len(items)}

    @app.get("/v1/architectures/{design_id}")
    def get_architecture(
        design_id: str,
        org_id: str = Query(min_length=3, max_length=128),
        user: dict = Depends(get_current_user),
    ) -> dict:
        _require_workspace(app, org_id, user, "architecture_builder")
        with app.state.session_factory() as db:
            design = db.scalar(select(ArchitectureDesign).where(
                ArchitectureDesign.id == design_id, ArchitectureDesign.org_id == org_id
            ))
            if design is None:
                raise HTTPException(status_code=404, detail="Architecture draft not found")
            versions = db.scalars(select(ArchitectureVersion).where(
                ArchitectureVersion.design_id == design_id, ArchitectureVersion.org_id == org_id
            ).order_by(ArchitectureVersion.version)).all()
            latest = next((item for item in versions if item.version == design.current_version), None)
            return {
                **_design_summary(design, latest),
                "versions": [
                    {"version": item.version, "change_note": item.change_note, "created_by_sub": item.created_by_sub, "created_at": _iso(item.created_at)}
                    for item in versions
                ],
            }

    @app.post("/v1/architectures/{design_id}/versions", status_code=201)
    def create_architecture_version(
        design_id: str,
        payload: ArchitectureVersionRequest,
        user: dict = Depends(get_current_user),
    ) -> dict:
        if payload.org_id != payload.payload.org_id:
            raise HTTPException(status_code=422, detail="URL organization and architecture payload organization must match")
        _require_workspace(app, payload.org_id, user, "architecture_builder")
        _require_workspace(app, payload.org_id, user, "architecture_versioning")
        payload_dict = payload.payload.model_dump(mode="json")
        now = utcnow()
        with app.state.session_factory() as db:
            design = db.scalar(select(ArchitectureDesign).where(
                ArchitectureDesign.id == design_id, ArchitectureDesign.org_id == payload.org_id
            ).with_for_update())
            if design is None:
                raise HTTPException(status_code=404, detail="Architecture draft not found")
            next_version = design.current_version + 1
            version = ArchitectureVersion(
                id=str(uuid.uuid4()), design_id=design_id, org_id=payload.org_id, version=next_version,
                payload=payload_dict, change_note=payload.change_note, created_by_sub=user["sub"], created_at=now,
            )
            design.project_name = payload.payload.project_name
            design.current_version = next_version
            design.updated_at = now
            db.add(version)
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="A concurrent architecture version was saved. Reload and retry.") from exc
            return {**_design_summary(design, version), "version_created": next_version}

    @app.post("/v1/cost-estimates")
    def create_cost_estimate(payload: CostEstimateRequest, user: dict = Depends(get_current_user)) -> dict:
        _require_workspace(app, payload.org_id, user, "cost_estimation")
        required = _required_rate_codes(payload)
        with app.state.session_factory() as db:
            snapshot = db.scalar(
                select(PricingSnapshot).where(
                    PricingSnapshot.provider == payload.cloud_provider,
                    PricingSnapshot.region == payload.region,
                    PricingSnapshot.active.is_(True),
                ).order_by(desc(PricingSnapshot.effective_at), desc(PricingSnapshot.imported_at)).limit(1)
            )
            missing = [code for code, _unit, _quantity in required]
            if snapshot is None:
                return {
                    "status": "pricing_snapshot_required", "provider": payload.cloud_provider, "region": payload.region,
                    "currency": None, "estimated_monthly_total": None, "partial_subtotal": None,
                    "missing_rate_codes": missing, "line_items": [],
                    "assumptions": {"hours_per_month": payload.monthly_hours, "replicas": payload.replicas},
                    "disclaimer": "No verified pricing snapshot is loaded for this provider and region. No monetary value has been invented.",
                }
            effective_at = snapshot.effective_at
            if effective_at.tzinfo is None:
                effective_at = effective_at.replace(tzinfo=timezone.utc)
            max_age_days = max(1, int(os.getenv("PRICING_SNAPSHOT_MAX_AGE_DAYS", "30")))
            if effective_at < utcnow() - timedelta(days=max_age_days):
                return {
                    "status": "pricing_snapshot_stale", "provider": snapshot.provider, "region": snapshot.region,
                    "currency": snapshot.currency, "estimated_monthly_total": None, "partial_subtotal": None,
                    "missing_rate_codes": [code for code, _unit, _quantity in required], "line_items": [],
                    "pricing_snapshot": {"id": snapshot.id, "source_name": snapshot.source_name, "source_url": snapshot.source_url,
                                          "checksum_sha256": snapshot.checksum_sha256, "effective_at": _iso(snapshot.effective_at),
                                          "imported_at": _iso(snapshot.imported_at)},
                    "disclaimer": f"The latest pricing snapshot is older than {max_age_days} days. Import a newer source snapshot before using cost estimates.",
                }
            rates = db.scalars(select(PricingRate).where(PricingRate.snapshot_id == snapshot.id)).all()
            rate_map = {(item.service_code, item.unit): item for item in rates}
            line_items = []
            missing = []
            partial_subtotal = Decimal("0")
            for service_code, unit, quantity in required:
                rate = rate_map.get((service_code, unit))
                if rate is None:
                    missing.append(service_code)
                    continue
                line_total = (Decimal(rate.amount) * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                partial_subtotal += line_total
                line_items.append({
                    "service_code": service_code, "unit": unit,
                    "quantity": float(quantity), "unit_rate": float(rate.amount),
                    "monthly_cost": float(line_total),
                })
            complete = not missing
            partial_value = partial_subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return {
                "status": "complete_estimate" if complete else "incomplete_estimate",
                "provider": snapshot.provider, "region": snapshot.region, "currency": snapshot.currency,
                "estimated_monthly_total": float(partial_value) if complete else None,
                "partial_subtotal": float(partial_value), "missing_rate_codes": missing,
                "line_items": line_items,
                "pricing_snapshot": {
                    "id": snapshot.id, "source_name": snapshot.source_name, "source_url": snapshot.source_url,
                    "checksum_sha256": snapshot.checksum_sha256, "effective_at": _iso(snapshot.effective_at), "imported_at": _iso(snapshot.imported_at),
                },
                "assumptions": {
                    "hours_per_month": payload.monthly_hours, "replicas": payload.replicas,
                    "compute_vcpu_per_replica": payload.compute_vcpu, "memory_gb_per_replica": payload.memory_gb,
                    "storage_gb": payload.storage_gb, "egress_gb": payload.monthly_egress_gb,
                    "database": payload.database, "backup_gb": payload.backup_gb,
                },
                "excluded_costs": ["taxes", "support plans", "NAT gateways", "load balancers", "logs/metrics", "free-tier credits", "committed-use discounts unless present in the imported rates"],
                "disclaimer": "Planning estimate from an imported price snapshot, not a provider quote or guaranteed bill. Confirm all service rates, taxes, discounts, network and operational charges before provisioning.",
            }

    @app.get("/v1/pricing/status")
    def pricing_status(provider: str = Query(pattern="^(aws|azure|gcp)$"), region: str = Query(min_length=2, max_length=64)) -> dict:
        with app.state.session_factory() as db:
            snapshot = db.scalar(select(PricingSnapshot).where(
                PricingSnapshot.provider == provider, PricingSnapshot.region == region, PricingSnapshot.active.is_(True)
            ).order_by(desc(PricingSnapshot.effective_at), desc(PricingSnapshot.imported_at)).limit(1))
            if snapshot is None:
                return {"available": False, "provider": provider, "region": region, "message": "No pricing snapshot has been imported."}
            effective_at = snapshot.effective_at
            if effective_at.tzinfo is None:
                effective_at = effective_at.replace(tzinfo=timezone.utc)
            max_age_days = max(1, int(os.getenv("PRICING_SNAPSHOT_MAX_AGE_DAYS", "30")))
            stale = effective_at < utcnow() - timedelta(days=max_age_days)
            rate_count = len(db.scalars(select(PricingRate).where(PricingRate.snapshot_id == snapshot.id)).all())
            return {
                "available": bool(rate_count) and not stale, "stale": stale, "provider": provider, "region": region, "currency": snapshot.currency,
                "source_name": snapshot.source_name, "source_url": snapshot.source_url,
                "effective_at": _iso(snapshot.effective_at), "imported_at": _iso(snapshot.imported_at),
                "rate_count": rate_count, "checksum_sha256": snapshot.checksum_sha256,
                "message": f"Latest pricing snapshot is stale (>{max_age_days} days)." if stale else None,
            }

    @app.post("/v1/internal/pricing/snapshots", status_code=201)
    def import_pricing_snapshot(
        payload: PricingSnapshotRequest,
        x_pricing_import_token: str | None = Header(default=None, alias="X-Pricing-Import-Token"),
    ) -> dict:
        production = os.getenv("APP_ENV", "development").strip().lower() == "production"
        enabled_default = "false" if production else "true"
        import_enabled = os.getenv("ARCHITECTURE_PRICING_IMPORT_ENABLED", enabled_default).strip().lower() in {"1", "true", "yes", "on"}
        expected = os.getenv("ARCHITECTURE_PRICING_IMPORT_TOKEN", "")
        if not import_enabled:
            raise HTTPException(status_code=404, detail="Pricing snapshot import is disabled on this service")
        if not expected or not x_pricing_import_token or not secrets.compare_digest(expected, x_pricing_import_token):
            raise HTTPException(status_code=401, detail="Pricing import authorization failed")
        snapshot_data = payload.model_dump(mode="json")
        canonical = json.dumps(snapshot_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        checksum = hashlib.sha256(canonical).hexdigest()
        snapshot_id = str(uuid.uuid4())
        with app.state.session_factory() as db:
            existing = db.scalar(select(PricingSnapshot).where(
                PricingSnapshot.provider == payload.provider,
                PricingSnapshot.region == payload.region,
                PricingSnapshot.checksum_sha256 == checksum,
            ))
            if existing is not None:
                return JSONResponse(status_code=200, content={"id": existing.id, "provider": existing.provider, "region": existing.region,
                        "currency": existing.currency, "rate_count": len(existing.rates),
                        "checksum_sha256": existing.checksum_sha256, "status": "already_imported",
                        "active": existing.active})
            db.query(PricingSnapshot).filter(
                PricingSnapshot.provider == payload.provider, PricingSnapshot.region == payload.region,
                PricingSnapshot.active.is_(True),
            ).update({PricingSnapshot.active: False}, synchronize_session=False)
            snapshot = PricingSnapshot(
                id=snapshot_id, provider=payload.provider, region=payload.region, currency=payload.currency,
                source_name=payload.source_name, source_url=str(payload.source_url), checksum_sha256=checksum,
                effective_at=payload.effective_at, imported_at=utcnow(), active=True,
            )
            snapshot.rates = [PricingRate(
                id=str(uuid.uuid4()), service_code=item.service_code, unit=item.unit, amount=Decimal(str(item.amount))
            ) for item in payload.rates]
            db.add(snapshot)
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                concurrent = db.scalar(select(PricingSnapshot).where(
                    PricingSnapshot.provider == payload.provider,
                    PricingSnapshot.region == payload.region,
                    PricingSnapshot.checksum_sha256 == checksum,
                ))
                if concurrent is not None:
                    return JSONResponse(status_code=200, content={
                        "id": concurrent.id, "provider": concurrent.provider, "region": concurrent.region,
                        "currency": concurrent.currency, "rate_count": len(concurrent.rates),
                        "checksum_sha256": concurrent.checksum_sha256, "status": "already_imported",
                        "active": concurrent.active,
                    })
                raise HTTPException(status_code=409, detail="A concurrent pricing snapshot import conflicted. Retry after checking snapshot status.") from exc
            return {"id": snapshot_id, "provider": snapshot.provider, "region": snapshot.region, "currency": snapshot.currency,
                    "rate_count": len(snapshot.rates), "checksum_sha256": checksum, "status": "active"}

    from app.finops import register_finops_routes
    register_finops_routes(app)
    return app


app = create_app()
