from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from html import escape as html_escape
from typing import Callable, Literal
from urllib.parse import quote

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db import (
    Base,
    BillingSubscription,
    BillingWebhookEvent,
    BillingOrder,
    BillingInvoice,
    BillingInvoiceSequence,
    BillingPaymentAudit,
    OrganizationEntitlement,
    UsageEvent,
    build_engine,
    entitlement_payload,
    seed_demo_org,
)
from app.billing import (
    PLAN_CATALOG, LEGACY_PLAN_MAP, STATE_CODE_RE,
    add_months, build_invoice_snapshot, canonical_plan, financial_year,
    plans_payload, pricing_summary, tax_breakdown, valid_gstin,
)
from app.metering import (
    METER_UNITS,
    build_usage_summary,
    check_quota,
    parse_plan_quotas,
    sanitize_metadata,
)
from platform_common.auth import get_current_user
from platform_common.observability import ObservabilityMiddleware


class TrialCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    plan_name: str = Field(default="Free", pattern="^(Free|Base|Professional|Enterprise|Launch|Growth|Business)$")
    trial_days: int | None = Field(default=None, ge=1, le=90)


class BillingAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_name: str = Field(min_length=2, max_length=160)
    address_line1: str = Field(min_length=3, max_length=180)
    address_line2: str | None = Field(default=None, max_length=180)
    city: str = Field(min_length=2, max_length=80)
    state: str = Field(min_length=2, max_length=80)
    state_code: str = Field(pattern=r"^\d{2}$")
    postal_code: str = Field(min_length=5, max_length=12, pattern=r"^[A-Za-z0-9 -]+$")
    country: Literal["India"] = "India"
    gstin: str | None = Field(default=None, max_length=15)


class BillingCheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_name: Literal["Base", "Professional", "Enterprise"]
    billing_period: Literal["yearly", "monthly"]
    payment_method: Literal["razorpay", "bank_transfer"]
    billing_address: BillingAddress


class RazorpayVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    razorpay_order_id: str = Field(min_length=8, max_length=128)
    razorpay_payment_id: str = Field(min_length=8, max_length=128)
    razorpay_signature: str = Field(min_length=32, max_length=128)


class BankTransferSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    utr: str = Field(min_length=8, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    transfer_date: datetime


class BankTransferApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    utr: str = Field(min_length=8, max_length=32, pattern=r"^[A-Za-z0-9-]+$")
    amount_received_paise: int = Field(gt=0)
    notes: str | None = Field(default=None, max_length=500)


class UsageEventCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    meter_name: Literal["api_requests", "deployments", "resource_scans", "compute_minutes", "storage_gb_hours"]
    quantity: Decimal = Field(gt=Decimal("0"), max_digits=20, decimal_places=6)
    source: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]{1,63}$")
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]{8,128}$")
    occurred_at: datetime | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class UsageCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    meter_name: Literal["api_requests", "deployments", "resource_scans", "compute_minutes", "storage_gb_hours"]
    quantity: Decimal = Field(gt=Decimal("0"), max_digits=20, decimal_places=6)
    period: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


MembershipChecker = Callable[[str, str], dict | None]


def _remote_membership_checker(org_id: str, bearer_token: str) -> dict | None:
    base = os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/")
    try:
        with httpx.Client(timeout=httpx.Timeout(4.0, connect=2.0)) as client:
            response = client.get(
                f"{base}/v1/organizations/{quote(org_id, safe='')}/membership",
                headers={"Authorization": f"Bearer {bearer_token}"},
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503,
            detail="Organization membership verification is temporarily unavailable",
            headers={"Retry-After": "5"},
        ) from exc
    if response.status_code in (401, 403, 404):
        return None
    if response.status_code != 200:
        raise HTTPException(
            status_code=503,
            detail="Organization membership verification failed",
            headers={"Retry-After": "5"},
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="Organization membership response was invalid") from exc
    return payload if isinstance(payload, dict) else None


def _canonical_event_hash(payload: UsageEventCreate, metadata: dict[str, str]) -> str:
    canonical = {
        "org_id": payload.org_id,
        "meter_name": payload.meter_name,
        "quantity": format(payload.quantity.normalize(), "f"),
        "source": payload.source,
        "occurred_at": payload.occurred_at.isoformat() if payload.occurred_at else None,
        "metadata": metadata,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_app(
    database_url: str | None = None,
    *,
    trial_days: int | None = None,
    demo_org_id: str | None = None,
    internal_key: str | None = None,
    membership_checker: MembershipChecker | None = None,
    plan_quotas: dict | None = None,
    allowed_sources: set[str] | None = None,
) -> FastAPI:
    configured_trial_days = trial_days or int(os.getenv("TRIAL_DAYS", "30"))
    configured_demo_org = demo_org_id if demo_org_id is not None else os.getenv("DEMO_ORG_ID", "")
    configured_key = internal_key if internal_key is not None else os.getenv("INTERNAL_SERVICE_KEY", "local-internal-key-change-me")
    configured_membership_checker = membership_checker or _remote_membership_checker
    raw_quotas = plan_quotas if plan_quotas is not None else parse_plan_quotas()
    configured_quotas = {name: dict(values) for name, values in parse_plan_quotas().items()}
    for configured_name, values in raw_quotas.items():
        canonical_name = LEGACY_PLAN_MAP.get(configured_name, configured_name)
        if canonical_name in PLAN_CATALOG and isinstance(values, dict):
            configured_quotas[canonical_name] = dict(values)
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    configured_database_url = database_url or os.getenv("DATABASE_URL", "sqlite:///./entitlements-local.db")
    if app_env == "production":
        if len(configured_key) < 32 or "change-me" in configured_key.lower() or "local-only" in configured_key.lower():
            raise RuntimeError("Production INTERNAL_SERVICE_KEY must be a unique random value of at least 32 characters")
        if configured_database_url.startswith("sqlite"):
            raise RuntimeError("Production entitlements service requires PostgreSQL")
        issuer = os.getenv("OIDC_ISSUER", "").strip()
        jwks_url = os.getenv("OIDC_JWKS_URL", "").strip()
        if not issuer.startswith("https://") or not jwks_url.startswith("https://"):
            raise RuntimeError("Production requires HTTPS OIDC_ISSUER and OIDC_JWKS_URL values")
        if not os.getenv("ENTITLEMENTS_PLAN_QUOTAS_JSON", "").strip() and plan_quotas is None:
            raise RuntimeError("Production requires an explicit ENTITLEMENTS_PLAN_QUOTAS_JSON policy")
        configured_origins = [item.strip() for item in os.getenv("CORS_ORIGINS", "").split(",") if item.strip()]
        if not configured_origins or "*" in configured_origins:
            raise RuntimeError("Production CORS_ORIGINS must contain exact trusted origins and cannot use '*'")
    source_env = os.getenv(
        "ENTITLEMENTS_METERING_ALLOWED_SOURCES",
        "provisioning-service,infrastructure-service,deployment-service,architecture-advisor-service,pipeline-service",
    )
    configured_sources = allowed_sources if allowed_sources is not None else {
        item.strip() for item in source_env.split(",") if item.strip()
    }
    max_backfill_days = int(os.getenv("USAGE_MAX_BACKFILL_DAYS", "31"))
    if not 0 <= max_backfill_days <= 365:
        raise ValueError("USAGE_MAX_BACKFILL_DAYS must be between 0 and 365")

    razorpay_key_id = os.getenv("RAZORPAY_KEY_ID", "").strip()
    razorpay_key_secret = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
    razorpay_webhook_secret = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
    razorpay_api_base = os.getenv("RAZORPAY_API_BASE", "https://api.razorpay.com/v1").rstrip("/")
    billing_admin_key = os.getenv("BILLING_ADMIN_KEY", "").strip()
    billing_site_url = os.getenv("BILLING_SITE_URL", "http://localhost:3000").strip().rstrip("/")

    bank_details = {
        "account_name": os.getenv("BILLING_BANK_ACCOUNT_NAME", "").strip(),
        "account_number": os.getenv("BILLING_BANK_ACCOUNT_NUMBER", "").strip(),
        "ifsc": os.getenv("BILLING_BANK_IFSC", "").strip().upper(),
        "bank_name": os.getenv("BILLING_BANK_NAME", "").strip(),
        "branch": os.getenv("BILLING_BANK_BRANCH", "").strip(),
    }
    seller_details = {
        "legal_name": os.getenv("BILLING_SELLER_LEGAL_NAME", "").strip(),
        "address": os.getenv("BILLING_SELLER_ADDRESS", "").strip(),
        "state_code": os.getenv("BILLING_SELLER_STATE_CODE", "").strip(),
        "gstin": os.getenv("BILLING_SELLER_GSTIN", "").strip().upper(),
        "service_accounting_code": os.getenv("BILLING_SERVICE_ACCOUNTING_CODE", "").strip(),
        "authorized_signatory": os.getenv("BILLING_SELLER_SIGNATORY", "").strip(),
    }
    razorpay_configured = bool(razorpay_key_id and razorpay_key_secret and razorpay_webhook_secret)
    bank_transfer_configured = bool(
        bank_details["account_name"] and bank_details["account_number"]
        and bank_details["ifsc"] and bank_details["bank_name"]
    )
    # A bank-transfer option is not offered unless an authenticated reconciliation
    # operator is configured. UTR submission alone must never activate entitlements.
    billing_admin_ready = len(billing_admin_key) >= 32 and "change-me" not in billing_admin_key.lower()
    bank_transfer_ready = bank_transfer_configured and billing_admin_ready
    tax_configured = bool(
        seller_details["legal_name"] and seller_details["address"]
        and seller_details["state_code"] and seller_details["gstin"]
        and seller_details["service_accounting_code"] and seller_details["authorized_signatory"]
        and STATE_CODE_RE.fullmatch(seller_details["state_code"])
        and valid_gstin(seller_details["gstin"])
        and seller_details["gstin"][:2] == seller_details["state_code"]
    )
    if any((razorpay_key_id, razorpay_key_secret, razorpay_webhook_secret)) and not razorpay_configured:
        raise RuntimeError("Configure RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET and RAZORPAY_WEBHOOK_SECRET together")
    if razorpay_configured:
        if not (razorpay_key_id.startswith("rzp_test_") or razorpay_key_id.startswith("rzp_live_")):
            raise RuntimeError("RAZORPAY_KEY_ID must be a Razorpay rzp_test_ or rzp_live_ key")
        if len(razorpay_key_secret) < 16 or len(razorpay_webhook_secret) < 16:
            raise RuntimeError("Razorpay API and webhook secrets must each contain at least 16 characters")
        if not razorpay_api_base.startswith("https://"):
            raise RuntimeError("RAZORPAY_API_BASE must use HTTPS")
    if bank_transfer_configured:
        if not re.fullmatch(r"[0-9]{8,20}", bank_details["account_number"]):
            raise RuntimeError("BILLING_BANK_ACCOUNT_NUMBER must contain 8-20 digits")
        if not re.fullmatch(r"^[A-Z]{4}0[A-Z0-9]{6}$", bank_details["ifsc"]):
            raise RuntimeError("BILLING_BANK_IFSC must be a valid IFSC format")
    if app_env == "production":
        if not razorpay_configured:
            raise RuntimeError("Production requires Razorpay API keys and a webhook secret")
        if not bank_transfer_configured:
            raise RuntimeError("Production requires verified NEFT/RTGS beneficiary bank details")
        if not billing_admin_ready:
            raise RuntimeError("Production requires BILLING_ADMIN_KEY for bank-credit reconciliation")
        if not tax_configured:
            raise RuntimeError("Production requires legal supplier details, GSTIN, state code, service accounting code and authorized signatory")
        if not billing_site_url.startswith("https://"):
            raise RuntimeError("Production BILLING_SITE_URL must use HTTPS")
        if len(billing_admin_key) < 32 or "change-me" in billing_admin_key.lower():
            raise RuntimeError("Production BILLING_ADMIN_KEY must be a unique random value of at least 32 characters")
        if razorpay_key_id.startswith("rzp_test_"):
            raise RuntimeError("Production must use a live Razorpay key, not a test key")

    def verify_razorpay_webhook(raw_body: bytes, signature_header: str) -> bool:
        if not razorpay_webhook_secret or not signature_header:
            return False
        expected = hmac.new(razorpay_webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature_header.strip())

    def verify_razorpay_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
        if not razorpay_key_secret or not signature:
            return False
        message = f"{order_id}|{payment_id}".encode("utf-8")
        expected = hmac.new(razorpay_key_secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    def public_bank_details() -> dict:
        return {key: value for key, value in bank_details.items() if value}

    def _aware(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    # Validate production configuration before constructing the DB engine. This keeps
    # startup failures deterministic even when optional DB drivers are unavailable.
    engine = build_engine(database_url)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        Base.metadata.create_all(bind=engine)
        if configured_demo_org:
            with SessionLocal() as db:
                seed_demo_org(db, configured_demo_org, configured_trial_days, "Professional")
        yield
        engine.dispose()

    app = FastAPI(
        title="BYOC Entitlements and Usage Service",
        version="0.23.0",
        description=(
            "Four-plan INR billing with Razorpay checkout, manual NEFT/RTGS reconciliation, "
            "GST calculations, payment receipts, idempotent usage metering and verified payment activation."
        ),
        lifespan=lifespan,
    )
    app.state.plan_quotas = configured_quotas
    app.state.engine = engine

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[item.strip() for item in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if item.strip()],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Internal-Service-Key", "X-Billing-Admin-Key", "Idempotency-Key"],
        allow_credentials=False,
    )
    app.add_middleware(ObservabilityMiddleware, service_name="entitlements-service", version="0.36.0")

    def get_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def require_internal_key(x_internal_service_key: str) -> None:
        if not configured_key or not hmac.compare_digest(x_internal_service_key, configured_key):
            raise HTTPException(status_code=403, detail="Internal service authentication failed")

    def require_billing_admin(x_billing_admin_key: str) -> None:
        if not billing_admin_key or not hmac.compare_digest(x_billing_admin_key, billing_admin_key):
            raise HTTPException(status_code=403, detail="Billing reconciliation authentication failed")

    def require_membership(org_id: str, user: dict, authorization: str) -> dict:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(status_code=401, detail="Sign in is required")
        membership = configured_membership_checker(org_id, token)
        if not membership or membership.get("organization_id") != org_id or membership.get("subject") != user.get("sub"):
            # Hide whether an inaccessible organization exists.
            raise HTTPException(status_code=404, detail="Organization not found")
        return membership

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "entitlements-service", "version": "0.23.0"}

    @app.get("/ready")
    def readiness() -> dict[str, str]:
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
        except Exception as exc:
            raise HTTPException(status_code=503, detail="entitlements-service database is not ready") from exc
        return {"status": "ready", "service": "entitlements-service"}

    @app.get("/v1/plans")
    def list_plans() -> dict:
        return plans_payload(
            configured_quotas,
            razorpay_ready=razorpay_configured and tax_configured,
            bank_transfer_ready=bank_transfer_ready and tax_configured,
        )

    @app.get("/v1/entitlements/{org_id}")
    def get_entitlement(
        org_id: str,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        require_internal_key(x_internal_service_key)
        row = db.get(OrganizationEntitlement, org_id)
        if row is None:
            raise HTTPException(status_code=404, detail="No entitlement found for organization")
        return entitlement_payload(row)

    @app.post("/v1/internal/trials", status_code=201)
    def create_trial(
        payload: TrialCreate,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        require_internal_key(x_internal_service_key)
        days = payload.trial_days or configured_trial_days
        requested_plan = LEGACY_PLAN_MAP.get(payload.plan_name, payload.plan_name)
        existing = db.get(OrganizationEntitlement, payload.org_id)
        if existing is not None:
            return entitlement_payload(existing)
        now = datetime.now(timezone.utc)
        is_free = requested_plan == "Free"
        row = OrganizationEntitlement(
            org_id=payload.org_id,
            plan_name=requested_plan,
            status="free" if is_free else "trial",
            trial_started_at=None if is_free else now,
            trial_ends_at=None if is_free else now + timedelta(days=days),
            paid_until=None,
            trial_days_at_signup=0 if is_free else days,
            created_at=now,
            updated_at=now,
            metadata_json={"created_by": "internal_free_workspace" if is_free else "internal_trial_endpoint"},
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.get(OrganizationEntitlement, payload.org_id)
            if existing is None:
                raise HTTPException(status_code=409, detail="Trial could not be created; retry safely")
            return entitlement_payload(existing)
        db.refresh(row)
        return entitlement_payload(row)

    @app.post("/v1/internal/usage", status_code=201)
    def record_usage(
        payload: UsageEventCreate,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        require_internal_key(x_internal_service_key)
        if payload.source not in configured_sources:
            raise HTTPException(status_code=403, detail="Usage source is not enabled")
        entitlement = db.get(OrganizationEntitlement, payload.org_id)
        if entitlement is None:
            raise HTTPException(status_code=404, detail="Organization entitlement not found")
        expected_unit = METER_UNITS[payload.meter_name]
        try:
            metadata = sanitize_metadata(payload.metadata)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        now = datetime.now(timezone.utc)
        occurred_at = payload.occurred_at or now
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            raise HTTPException(status_code=422, detail="occurred_at must include a timezone")
        occurred_at = occurred_at.astimezone(timezone.utc)
        if occurred_at > now + timedelta(minutes=5):
            raise HTTPException(status_code=422, detail="occurred_at cannot be more than five minutes in the future")
        if occurred_at < now - timedelta(days=max_backfill_days):
            raise HTTPException(status_code=422, detail="occurred_at is outside the allowed backfill window")
        digest = _canonical_event_hash(payload, metadata)
        row = UsageEvent(
            id=str(uuid.uuid4()),
            org_id=payload.org_id,
            meter_name=payload.meter_name,
            quantity=payload.quantity,
            unit=expected_unit,
            source=payload.source,
            idempotency_key=payload.idempotency_key,
            payload_sha256=digest,
            occurred_at=occurred_at,
            recorded_at=now,
            metadata_json=metadata,
        )
        db.add(row)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(UsageEvent).where(
                    UsageEvent.org_id == payload.org_id,
                    UsageEvent.source == payload.source,
                    UsageEvent.idempotency_key == payload.idempotency_key,
                )
            )
            if existing is None:
                raise HTTPException(status_code=409, detail="Usage event conflicted; retry with the same idempotency key")
            if not hmac.compare_digest(existing.payload_sha256, digest):
                raise HTTPException(status_code=409, detail="Idempotency key was already used for a different usage event")
            return {
                "id": existing.id,
                "status": "already_recorded",
                "org_id": existing.org_id,
                "meter_name": existing.meter_name,
                "quantity": str(existing.quantity),
                "unit": existing.unit,
            }
        db.refresh(row)
        return {
            "id": row.id,
            "status": "recorded",
            "org_id": row.org_id,
            "meter_name": row.meter_name,
            "quantity": str(row.quantity),
            "unit": row.unit,
            "occurred_at": row.occurred_at.isoformat(),
        }

    def usage_summary_for_org(db: Session, org_id: str, period: str | None) -> dict:
        entitlement = db.get(OrganizationEntitlement, org_id)
        if entitlement is None:
            raise HTTPException(status_code=404, detail="Organization entitlement not found")
        try:
            return build_usage_summary(
                db,
                org_id=org_id,
                plan_name=entitlement.plan_name,
                period=period,
                plan_quotas=configured_quotas,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/v1/internal/usage/{org_id}")
    def internal_usage_summary(
        org_id: str,
        period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        require_internal_key(x_internal_service_key)
        return usage_summary_for_org(db, org_id, period)

    @app.post("/v1/internal/usage/check")
    def internal_usage_check(
        payload: UsageCheck,
        x_internal_service_key: str = Header(default=""),
        db: Session = Depends(get_session),
    ) -> dict:
        require_internal_key(x_internal_service_key)
        summary = usage_summary_for_org(db, payload.org_id, payload.period)
        return check_quota(summary, payload.meter_name, payload.quantity)

    @app.get("/v1/organizations/{org_id}/usage")
    def organization_usage(
        org_id: str,
        period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        require_membership(org_id, user, authorization)
        summary = usage_summary_for_org(db, org_id, period)
        entitlement = db.get(OrganizationEntitlement, org_id)
        subscription = db.get(BillingSubscription, org_id)
        return {
            **summary,
            "entitlement": entitlement_payload(entitlement),
            "billing_status": subscription.status if subscription else "free",
            "billing": {
                "plan_name": canonical_plan(subscription.plan_name if subscription else entitlement.plan_name),
                "subscription_status": subscription.status if subscription else "free",
                "current_period_end": subscription.current_period_end.isoformat() if subscription and subscription.current_period_end else None,
                "billing_period": subscription.billing_period if subscription else None,
                "payment_provider": subscription.payment_provider if subscription else None,
                "payment_method": subscription.payment_method if subscription else None,
                "auto_renew": False,
                "checkout_available": bool((razorpay_configured or bank_transfer_ready) and tax_configured),
            },
            "quota_enforcement": "advisory_until_each_product_service_integrates_preflight",
        }

    def _billing_owner(org_id: str, user: dict, authorization: str) -> dict:
        membership = require_membership(org_id, user, authorization)
        if membership.get("role") not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only organization owners or admins can manage billing")
        return membership

    def _order_summary(order: BillingOrder) -> dict:
        return {
            "id": order.id,
            "plan_name": order.plan_name,
            "billing_period": order.billing_period,
            "period_months": order.period_months,
            "payment_method": order.payment_method,
            "provider": order.provider,
            "currency": order.currency,
            "taxable_amount_paise": order.taxable_amount_paise,
            "gst_rate_percent": order.gst_rate_percent,
            "cgst_paise": order.cgst_paise,
            "sgst_paise": order.sgst_paise,
            "igst_paise": order.igst_paise,
            "gst_amount_paise": order.gst_amount_paise,
            "total_amount_paise": order.total_amount_paise,
            "status": order.status,
            "bank_transfer_reference": order.bank_transfer_reference,
            "invoice_number": order.invoice_number,
            "period_start": order.period_start.isoformat() if order.period_start else None,
            "period_end": order.period_end.isoformat() if order.period_end else None,
            "created_at": order.created_at.isoformat(),
            "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        }

    def _issue_invoice(db: Session, order: BillingOrder, now: datetime) -> BillingInvoice:
        existing = db.scalar(select(BillingInvoice).where(BillingInvoice.billing_order_id == order.id))
        if existing is not None:
            order.invoice_number = existing.invoice_number
            return existing
        fy = financial_year(now)
        db.execute(text(
            "INSERT INTO billing_invoice_sequences (financial_year, next_number) "
            "VALUES (:fy, 1) ON CONFLICT (financial_year) DO NOTHING"
        ), {"fy": fy})
        sequence = db.scalar(
            select(BillingInvoiceSequence).where(BillingInvoiceSequence.financial_year == fy).with_for_update()
        )
        if sequence is None:
            raise RuntimeError("Could not allocate a billing invoice sequence")
        next_number = sequence.next_number
        sequence.next_number = next_number + 1
        invoice_number = f"BYOC/{fy}/{next_number:06d}"
        tax = {
            "cgst_paise": order.cgst_paise,
            "sgst_paise": order.sgst_paise,
            "igst_paise": order.igst_paise,
            "gst_amount_paise": order.gst_amount_paise,
        }
        invoice_data = build_invoice_snapshot(
            invoice_number=invoice_number,
            order=order,
            seller=order.seller_snapshot,
            buyer=order.billing_address,
            tax=tax,
            issued_at=now,
        )
        invoice = BillingInvoice(
            id=str(uuid.uuid4()), invoice_number=invoice_number, org_id=order.org_id,
            billing_order_id=order.id, issued_at=now, invoice_data=invoice_data,
        )
        db.add(invoice)
        order.invoice_number = invoice_number
        db.flush()
        return invoice

    def _apply_paid_order(db: Session, order: BillingOrder, *, actor: str, payment_reference: str) -> BillingInvoice:
        now = datetime.now(timezone.utc)
        if order.status == "paid":
            invoice = db.scalar(select(BillingInvoice).where(BillingInvoice.billing_order_id == order.id))
            if invoice is None:
                invoice = _issue_invoice(db, order, now)
            return invoice
        subscription = db.get(BillingSubscription, order.org_id)
        previous_end = _aware(subscription.current_period_end) if subscription else None
        start_at = previous_end if subscription and subscription.status == "active" and previous_end and previous_end > now else now
        end_at = add_months(start_at, order.period_months)
        order.status = "paid"
        order.paid_at = now
        order.period_start = start_at
        order.period_end = end_at
        order.updated_at = now
        if subscription is None:
            subscription = BillingSubscription(org_id=order.org_id, plan_name=order.plan_name, status="active", updated_at=now)
        subscription.plan_name = order.plan_name
        subscription.status = "active"
        subscription.current_period_start = start_at
        subscription.current_period_end = end_at
        subscription.billing_period = order.billing_period
        subscription.payment_provider = order.provider
        subscription.payment_method = order.payment_method
        subscription.last_order_id = order.id
        subscription.cancel_at_period_end = False
        subscription.updated_at = now
        db.add(subscription)
        entitlement = db.get(OrganizationEntitlement, order.org_id)
        if entitlement is None:
            entitlement = OrganizationEntitlement(
                org_id=order.org_id, plan_name=order.plan_name, status="paid", trial_days_at_signup=0,
                created_at=now, updated_at=now, metadata_json={"created_by": "verified_billing_payment"},
            )
        entitlement.plan_name = order.plan_name
        entitlement.status = "paid"
        entitlement.trial_started_at = None
        entitlement.trial_ends_at = None
        entitlement.paid_until = end_at
        entitlement.updated_at = now
        db.add(entitlement)
        invoice = _issue_invoice(db, order, now)
        db.add(BillingPaymentAudit(
            id=str(uuid.uuid4()), billing_order_id=order.id, actor=actor, action="payment_confirmed",
            details={"payment_reference": payment_reference, "provider": order.provider, "amount_paise": order.total_amount_paise},
            created_at=now,
        ))
        db.flush()
        return invoice

    def _razorpay_order_response(order: BillingOrder) -> dict:
        return {
            "order_id": order.id,
            "status": order.status,
            "payment_method": "razorpay",
            "summary": _order_summary(order),
            "razorpay": {
                "key_id": razorpay_key_id,
                "order_id": order.razorpay_order_id,
                "amount": order.total_amount_paise,
                "currency": "INR",
                "name": seller_details.get("legal_name") or "BYOC Platform",
                "description": f"BYOC {order.plan_name} - {order.billing_period} subscription",
            },
        }

    def _bank_order_response(order: BillingOrder) -> dict:
        return {
            "order_id": order.id,
            "status": order.status,
            "payment_method": "bank_transfer",
            "summary": _order_summary(order),
            "bank_transfer": {
                **public_bank_details(),
                "reference": order.bank_transfer_reference,
                "amount_paise": order.total_amount_paise,
                "currency": "INR",
                "instructions": "Transfer the exact amount by NEFT or RTGS and submit the UTR. Paid access activates only after BYOC verifies the actual bank credit.",
            },
        }

    def _existing_checkout_response(order: BillingOrder) -> dict:
        if order.status in {"cancelled", "expired", "refunded"}:
            raise HTTPException(status_code=409, detail=f"This checkout is {order.status}; start a new checkout.")
        if order.payment_method == "razorpay" and order.razorpay_order_id:
            return _razorpay_order_response(order)
        if order.payment_method == "bank_transfer" and order.status in {"awaiting_transfer", "pending_verification"}:
            return _bank_order_response(order)
        raise HTTPException(status_code=409, detail=f"This checkout is in {order.status} state; contact billing support before retrying.")

    @app.get("/v1/organizations/{org_id}/billing")
    def organization_billing(
        org_id: str,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        membership = require_membership(org_id, user, authorization)
        subscription = db.get(BillingSubscription, org_id)
        entitlement = db.get(OrganizationEntitlement, org_id)
        orders = db.scalars(select(BillingOrder).where(BillingOrder.org_id == org_id).order_by(BillingOrder.created_at.desc()).limit(10)).all()
        invoices = db.scalars(select(BillingInvoice).where(BillingInvoice.org_id == org_id).order_by(BillingInvoice.issued_at.desc()).limit(20)).all()
        period_end = _aware(subscription.current_period_end) if subscription else None
        subscription_status = subscription.status if subscription else "free"
        if subscription_status == "active" and period_end and period_end <= datetime.now(timezone.utc):
            subscription_status = "expired"
        return {
            "org_id": org_id,
            "role": membership.get("role"),
            "plan_name": canonical_plan(subscription.plan_name if subscription else (entitlement.plan_name if entitlement else "Free")),
            "subscription_status": subscription_status,
            "current_period_start": subscription.current_period_start.isoformat() if subscription and subscription.current_period_start else None,
            "current_period_end": subscription.current_period_end.isoformat() if subscription and subscription.current_period_end else None,
            "billing_period": subscription.billing_period if subscription else None,
            "payment_provider": subscription.payment_provider if subscription else None,
            "payment_method": subscription.payment_method if subscription else None,
            "auto_renew": False,
            "payment_processing": "enabled" if ((razorpay_configured or bank_transfer_ready) and tax_configured) else "not_configured",
            "payment_methods": [method for method, ready in (("razorpay", razorpay_configured), ("bank_transfer", bank_transfer_ready)) if ready and tax_configured],
            "orders": [_order_summary(order) for order in orders],
            "invoices": [{"id": inv.id, "invoice_number": inv.invoice_number, "issued_at": inv.issued_at.isoformat()} for inv in invoices],
        }

    @app.post("/v1/organizations/{org_id}/billing/checkout", status_code=201)
    def create_billing_checkout(
        org_id: str,
        payload: BillingCheckoutRequest,
        authorization: str = Header(default="", alias="Authorization"),
        idempotency_key: str = Header(default="", alias="Idempotency-Key"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        _billing_owner(org_id, user, authorization)
        if not tax_configured:
            raise HTTPException(status_code=503, detail="Billing tax identity is not configured. Contact BYOC billing support.")
        if payload.billing_address.gstin:
            buyer_gstin = payload.billing_address.gstin.strip().upper()
            if not valid_gstin(buyer_gstin):
                raise HTTPException(status_code=422, detail="Billing GSTIN format is invalid")
            if buyer_gstin[:2] != payload.billing_address.state_code:
                raise HTTPException(status_code=422, detail="Billing GSTIN state code must match the billing address state code")
        if not idempotency_key or len(idempotency_key) > 255 or not re.fullmatch(r"[A-Za-z0-9._:-]{8,255}", idempotency_key):
            raise HTTPException(status_code=422, detail="Idempotency-Key must contain 8-255 safe characters")
        if payload.payment_method == "razorpay" and not razorpay_configured:
            raise HTTPException(status_code=503, detail="Razorpay checkout is not configured")
        if payload.payment_method == "bank_transfer" and not bank_transfer_ready:
            raise HTTPException(status_code=503, detail="NEFT/RTGS bank transfer is not ready: beneficiary details and billing reconciliation operator must both be configured")
        price = pricing_summary(payload.plan_name, payload.billing_period)
        buyer = payload.billing_address.model_dump(exclude_none=True)
        tax = tax_breakdown(taxable_paise=price["taxable_amount_paise"], seller_state_code=seller_details["state_code"], buyer_state_code=payload.billing_address.state_code)
        gst_amount = tax["gst_amount_paise"]
        total_amount = price["taxable_amount_paise"] + gst_amount
        existing = db.scalar(select(BillingOrder).where(BillingOrder.org_id == org_id, BillingOrder.idempotency_key == idempotency_key))
        if existing is not None:
            # Idempotency replays refer to the original quote, not today's catalogue.
            # The order row stores the amount already committed to the payment provider.
            expected = (payload.plan_name, payload.billing_period, payload.payment_method, buyer)
            actual = (existing.plan_name, existing.billing_period, existing.payment_method, existing.billing_address)
            if expected != actual:
                raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different checkout request")
            return _existing_checkout_response(existing)

        # Prevent duplicate live orders when a browser retries with a new idempotency key.
        # A retry of the same plan/method/address reuses the existing order instead of charging twice.
        open_statuses = {"creating", "provider_unknown", "created", "payment_failed", "awaiting_transfer", "pending_verification"}
        open_orders = db.scalars(
            select(BillingOrder).where(BillingOrder.org_id == org_id, BillingOrder.status.in_(open_statuses))
            .order_by(BillingOrder.created_at.desc()).limit(10)
        ).all()
        for open_order in open_orders:
            same_request = (
                open_order.plan_name == payload.plan_name
                and open_order.billing_period == payload.billing_period
                and open_order.payment_method == payload.payment_method
                and open_order.billing_address == buyer
            )
            if same_request:
                return _existing_checkout_response(open_order)
            raise HTTPException(
                status_code=409,
                detail=f"An unpaid billing order ({open_order.id}) is still {open_order.status}. Complete it or cancel the bank-transfer order before creating another checkout.",
            )

        now = datetime.now(timezone.utc)
        order_id = str(uuid.uuid4())
        fy = financial_year(now)
        bank_reference = f"BYOC-{fy}-{order_id[:8].upper()}" if payload.payment_method == "bank_transfer" else None
        order = BillingOrder(
            id=order_id, org_id=org_id, plan_name=payload.plan_name,
            billing_period=payload.billing_period, period_months=price["months"],
            payment_method=payload.payment_method, provider=payload.payment_method, currency="INR",
            taxable_amount_paise=price["taxable_amount_paise"], gst_rate_percent=18,
            cgst_paise=tax["cgst_paise"], sgst_paise=tax["sgst_paise"], igst_paise=tax["igst_paise"],
            gst_amount_paise=gst_amount, total_amount_paise=total_amount,
            status="creating" if payload.payment_method == "razorpay" else "awaiting_transfer",
            idempotency_key=idempotency_key, bank_transfer_reference=bank_reference,
            billing_address=buyer, seller_snapshot=seller_details, created_at=now, updated_at=now,
        )
        db.add(order)
        # Persist the exact commercial catalogue version and server-derived quote
        # beside the order. This audit record remains immutable with the order.
        db.add(BillingPaymentAudit(
            id=str(uuid.uuid4()), billing_order_id=order.id,
            actor=str(user.get("sub", "customer")), action="checkout_price_locked",
            details={
                "pricing_catalog_version": price["pricing_catalog_version"],
                "plan_name": payload.plan_name,
                "billing_period": payload.billing_period,
                "currency": "INR",
                "monthly_rate_paise": price["monthly_rate_paise"],
                "period_months": price["months"],
                "taxable_amount_paise": price["taxable_amount_paise"],
                "gst_rate_percent": 18,
                "cgst_paise": tax["cgst_paise"],
                "sgst_paise": tax["sgst_paise"],
                "igst_paise": tax["igst_paise"],
                "gst_amount_paise": gst_amount,
                "total_amount_paise": total_amount,
            }, created_at=now,
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(select(BillingOrder).where(BillingOrder.org_id == org_id, BillingOrder.idempotency_key == idempotency_key))
            if existing:
                expected = (payload.plan_name, payload.billing_period, payload.payment_method, buyer)
                actual = (existing.plan_name, existing.billing_period, existing.payment_method, existing.billing_address)
                if expected != actual:
                    raise HTTPException(status_code=409, detail="Idempotency-Key was already used for a different checkout request")
                return _existing_checkout_response(existing)
            concurrent_open = db.scalar(
                select(BillingOrder).where(BillingOrder.org_id == org_id, BillingOrder.status.in_(open_statuses))
                .order_by(BillingOrder.created_at.desc())
            )
            if concurrent_open is not None:
                same_request = (
                    concurrent_open.plan_name == payload.plan_name
                    and concurrent_open.billing_period == payload.billing_period
                    and concurrent_open.payment_method == payload.payment_method
                    and concurrent_open.billing_address == buyer
                )
                if same_request:
                    return _existing_checkout_response(concurrent_open)
                raise HTTPException(
                    status_code=409,
                    detail=f"Another checkout ({concurrent_open.id}) was created concurrently and remains {concurrent_open.status}. Resolve it before starting another payment.",
                )
            raise HTTPException(status_code=409, detail="A checkout with this idempotency key is already being created")
        db.refresh(order)
        if payload.payment_method == "bank_transfer":
            return _bank_order_response(order)

        receipt = f"b-{order.id.replace('-', '')}"[:40]
        razorpay_payload = {
            "amount": order.total_amount_paise, "currency": "INR", "receipt": receipt,
            "notes": {"byoc_order_id": order.id, "organization_id": org_id, "plan_name": order.plan_name, "billing_period": order.billing_period},
        }
        try:
            response = httpx.post(f"{razorpay_api_base}/orders", auth=(razorpay_key_id, razorpay_key_secret), json=razorpay_payload, timeout=httpx.Timeout(20.0, connect=5.0))
        except httpx.RequestError as exc:
            order.status = "provider_unknown"
            order.failure_reason = "Razorpay order creation outcome is unknown; reconcile before retrying"
            order.updated_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=502, detail="Razorpay did not return a definitive response. The order is held for reconciliation; do not create a second payment.") from exc
        if response.status_code not in (200, 201):
            order.status = "provider_failed"
            order.failure_reason = f"Razorpay rejected order creation (HTTP {response.status_code})"
            order.updated_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=502, detail="Razorpay rejected the order. Start a new checkout after reviewing the error.")
        try:
            gateway_order = response.json()
        except ValueError as exc:
            order.status = "provider_unknown"
            order.failure_reason = "Razorpay returned invalid JSON"
            order.updated_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=502, detail="Razorpay returned invalid order details; contact billing support") from exc
        gateway_id = gateway_order.get("id") if isinstance(gateway_order, dict) else None
        if not isinstance(gateway_id, str) or not gateway_id.startswith("order_") or gateway_order.get("amount") != order.total_amount_paise or gateway_order.get("currency") != "INR":
            order.status = "provider_unknown"
            order.failure_reason = "Razorpay response did not match requested amount/currency"
            order.updated_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(status_code=502, detail="Razorpay order response failed amount/currency validation")
        order.razorpay_order_id = gateway_id
        order.status = "created"
        order.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(order)
        return _razorpay_order_response(order)

    @app.post("/v1/organizations/{org_id}/billing/razorpay/verify")
    def verify_razorpay_payment(
        org_id: str,
        payload: RazorpayVerifyRequest,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        _billing_owner(org_id, user, authorization)
        if not razorpay_configured:
            raise HTTPException(status_code=503, detail="Razorpay verification is not configured")
        order = db.scalar(select(BillingOrder).where(BillingOrder.org_id == org_id, BillingOrder.razorpay_order_id == payload.razorpay_order_id).with_for_update())
        if order is None:
            raise HTTPException(status_code=404, detail="Billing order not found")
        if order.status == "paid":
            return {"status": "paid", "order": _order_summary(order), "invoice_number": order.invoice_number}
        if not verify_razorpay_checkout_signature(payload.razorpay_order_id, payload.razorpay_payment_id, payload.razorpay_signature):
            raise HTTPException(status_code=400, detail="Razorpay checkout signature verification failed")
        try:
            response = httpx.get(f"{razorpay_api_base}/payments/{payload.razorpay_payment_id}", auth=(razorpay_key_id, razorpay_key_secret), timeout=httpx.Timeout(15.0, connect=5.0))
        except httpx.RequestError as exc:
            raise HTTPException(status_code=502, detail="Could not confirm payment status with Razorpay; retry verification") from exc
        if response.status_code != 200:
            raise HTTPException(status_code=502, detail="Razorpay could not confirm the payment")
        payment = response.json()
        if payment.get("order_id") != order.razorpay_order_id or payment.get("amount") != order.total_amount_paise or payment.get("currency") != "INR":
            raise HTTPException(status_code=409, detail="Payment does not match stored order amount or currency")
        if payment.get("status") != "captured" or payment.get("captured") is not True:
            raise HTTPException(status_code=409, detail="Payment is not captured yet; BYOC activates the plan after capture is confirmed")
        if order.razorpay_payment_id and order.razorpay_payment_id != payload.razorpay_payment_id:
            raise HTTPException(status_code=409, detail="A different payment is already linked to this order")
        order.razorpay_payment_id = payload.razorpay_payment_id
        invoice = _apply_paid_order(db, order, actor="razorpay_checkout_verification", payment_reference=payload.razorpay_payment_id)
        db.commit()
        db.refresh(order)
        return {"status": "paid", "order": _order_summary(order), "invoice_number": invoice.invoice_number}

    @app.post("/v1/webhooks/razorpay")
    async def razorpay_webhook(
        request: Request,
        razorpay_signature: str = Header(default="", alias="X-Razorpay-Signature"),
        razorpay_event_id: str = Header(default="", alias="x-razorpay-event-id"),
        db: Session = Depends(get_session),
    ) -> dict:
        if not razorpay_configured:
            raise HTTPException(status_code=503, detail="Razorpay webhook processing is not configured")
        raw_body = await request.body()
        if len(raw_body) > 1024 * 1024:
            raise HTTPException(status_code=413, detail="Webhook payload is too large")
        if not verify_razorpay_webhook(raw_body, razorpay_signature):
            raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature")
        if not razorpay_event_id or len(razorpay_event_id) > 150 or not re.fullmatch(r"[A-Za-z0-9._:-]+", razorpay_event_id):
            raise HTTPException(status_code=400, detail="Missing or invalid Razorpay event id")
        try:
            event = json.loads(raw_body)
            event_type = event["event"]
            entity = event["payload"]["payment"]["entity"]
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid Razorpay webhook payload") from exc
        if not isinstance(event_type, str) or not isinstance(entity, dict):
            raise HTTPException(status_code=400, detail="Invalid Razorpay webhook event")
        event_key = f"razorpay:{razorpay_event_id}"
        payload_digest = hashlib.sha256(raw_body).hexdigest()
        previous_event = db.get(BillingWebhookEvent, event_key)
        if previous_event is not None:
            if not hmac.compare_digest(previous_event.payload_sha256, payload_digest):
                raise HTTPException(status_code=409, detail="Razorpay event id was previously received with a different payload")
            return {"status": "already_processed", "event_id": razorpay_event_id}
        now = datetime.now(timezone.utc)
        recorded = BillingWebhookEvent(event_id=event_key, event_type=event_type, payload_sha256=payload_digest, received_at=now, processed_at=None)
        db.add(recorded)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            concurrent_event = db.get(BillingWebhookEvent, event_key)
            if concurrent_event is not None and hmac.compare_digest(concurrent_event.payload_sha256, payload_digest):
                return {"status": "already_processed", "event_id": razorpay_event_id}
            raise HTTPException(status_code=409, detail="Razorpay event id was concurrently used with a different payload")
        changed = False
        if event_type == "payment.captured":
            gateway_order_id = entity.get("order_id")
            payment_id = entity.get("id")
            order = db.scalar(select(BillingOrder).where(BillingOrder.razorpay_order_id == gateway_order_id).with_for_update()) if isinstance(gateway_order_id, str) else None
            if order is None:
                raise HTTPException(status_code=404, detail="No BYOC order matches this Razorpay payment")
            if entity.get("status") != "captured" or entity.get("captured") is not True or entity.get("amount") != order.total_amount_paise or entity.get("currency") != "INR" or not isinstance(payment_id, str):
                raise HTTPException(status_code=409, detail="Captured payment does not match the BYOC order")
            if order.razorpay_payment_id and order.razorpay_payment_id != payment_id:
                raise HTTPException(status_code=409, detail="A different payment is already linked to this order")
            order.razorpay_payment_id = payment_id
            _apply_paid_order(db, order, actor="razorpay_webhook", payment_reference=payment_id)
            changed = True
        elif event_type == "payment.failed":
            gateway_order_id = entity.get("order_id")
            order = db.scalar(select(BillingOrder).where(BillingOrder.razorpay_order_id == gateway_order_id).with_for_update()) if isinstance(gateway_order_id, str) else None
            if order is not None and order.status != "paid":
                order.status = "payment_failed"
                order.failure_reason = "Razorpay reported payment.failed"
                order.updated_at = now
                changed = True
        recorded.processed_at = now
        db.commit()
        return {"status": "processed", "event_id": razorpay_event_id, "order_updated": changed}

    @app.post("/v1/organizations/{org_id}/billing/orders/{order_id}/bank-transfer")
    def submit_bank_transfer(
        org_id: str,
        order_id: str,
        payload: BankTransferSubmit,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        _billing_owner(org_id, user, authorization)
        order = db.scalar(select(BillingOrder).where(BillingOrder.id == order_id).with_for_update())
        if order is None or order.org_id != org_id:
            raise HTTPException(status_code=404, detail="Billing order not found")
        if order.payment_method != "bank_transfer":
            raise HTTPException(status_code=409, detail="This order was not created for bank transfer")
        if order.status == "paid":
            return {"status": "paid", "order": _order_summary(order)}
        if order.status not in {"awaiting_transfer", "pending_verification"}:
            raise HTTPException(status_code=409, detail=f"Bank transfer cannot be submitted for an order in {order.status} state")
        if payload.transfer_date.tzinfo is None or payload.transfer_date.utcoffset() is None:
            raise HTTPException(status_code=422, detail="transfer_date must include a timezone")
        transfer_at = payload.transfer_date.astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if transfer_at > now + timedelta(minutes=10):
            raise HTTPException(status_code=422, detail="transfer_date cannot be in the future")
        if transfer_at < now - timedelta(days=90):
            raise HTTPException(status_code=422, detail="transfer_date is outside the 90-day reconciliation window")
        order.bank_transfer_utr = payload.utr.strip().upper()
        order.bank_transfer_at = transfer_at
        order.status = "pending_verification"
        order.updated_at = datetime.now(timezone.utc)
        db.add(BillingPaymentAudit(id=str(uuid.uuid4()), billing_order_id=order.id, actor=str(user.get("sub", "customer")), action="bank_transfer_submitted", details={"utr": order.bank_transfer_utr}, created_at=order.updated_at))
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="This UTR has already been submitted") from exc
        db.refresh(order)
        return {"status": order.status, "message": "Transfer details submitted. Paid access activates only after bank-credit reconciliation.", "order": _order_summary(order)}

    @app.post("/v1/organizations/{org_id}/billing/orders/{order_id}/cancel")
    def cancel_unsubmitted_bank_transfer(
        org_id: str,
        order_id: str,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        _billing_owner(org_id, user, authorization)
        order = db.scalar(select(BillingOrder).where(BillingOrder.id == order_id).with_for_update())
        if order is None or order.org_id != org_id:
            raise HTTPException(status_code=404, detail="Billing order not found")
        if order.payment_method != "bank_transfer" or order.status != "awaiting_transfer" or order.bank_transfer_utr:
            raise HTTPException(status_code=409, detail="Only a bank-transfer order with no UTR submitted can be cancelled by the customer")
        now = datetime.now(timezone.utc)
        order.status = "cancelled"
        order.updated_at = now
        db.add(BillingPaymentAudit(
            id=str(uuid.uuid4()), billing_order_id=order.id, actor=str(user.get("sub", "customer")),
            action="bank_transfer_cancelled_before_submission", details={}, created_at=now,
        ))
        db.commit()
        return {"status": "cancelled", "order_id": order.id}

    @app.get("/v1/internal/billing/bank-transfers/pending")
    def pending_bank_transfers(
        x_billing_admin_key: str = Header(default="", alias="X-Billing-Admin-Key"),
        db: Session = Depends(get_session),
    ) -> dict:
        require_billing_admin(x_billing_admin_key)
        rows = db.scalars(select(BillingOrder).where(BillingOrder.payment_method == "bank_transfer", BillingOrder.status == "pending_verification").order_by(BillingOrder.created_at.asc()).limit(500)).all()
        return {"items": [_order_summary(row) | {"org_id": row.org_id, "utr": row.bank_transfer_utr, "billing_address": row.billing_address} for row in rows]}

    @app.post("/v1/internal/billing/bank-transfers/{order_id}/confirm")
    def confirm_bank_transfer(
        order_id: str,
        payload: BankTransferApproval,
        x_billing_admin_key: str = Header(default="", alias="X-Billing-Admin-Key"),
        db: Session = Depends(get_session),
    ) -> dict:
        require_billing_admin(x_billing_admin_key)
        order = db.scalar(select(BillingOrder).where(BillingOrder.id == order_id).with_for_update())
        if order is None:
            raise HTTPException(status_code=404, detail="Billing order not found")
        if order.payment_method != "bank_transfer":
            raise HTTPException(status_code=409, detail="Order is not a bank transfer")
        if order.status == "paid":
            return {"status": "paid", "invoice_number": order.invoice_number, "order": _order_summary(order)}
        if order.status != "pending_verification":
            raise HTTPException(status_code=409, detail="Bank transfer must be submitted before reconciliation")
        if order.bank_transfer_utr != payload.utr.strip().upper():
            raise HTTPException(status_code=409, detail="UTR does not match the submitted transfer reference")
        if payload.amount_received_paise != order.total_amount_paise:
            raise HTTPException(status_code=409, detail="Bank credit does not match the exact invoiced amount")
        operator_actor = "billing-admin-key"
        invoice = _apply_paid_order(db, order, actor=operator_actor, payment_reference=order.bank_transfer_utr or "")
        db.add(BillingPaymentAudit(id=str(uuid.uuid4()), billing_order_id=order.id, actor=operator_actor, action="bank_transfer_reconciled", details={"amount_received_paise": payload.amount_received_paise, "notes": payload.notes}, created_at=datetime.now(timezone.utc)))
        db.commit()
        db.refresh(order)
        return {"status": "paid", "invoice_number": invoice.invoice_number, "order": _order_summary(order)}

    @app.get("/v1/organizations/{org_id}/billing/invoices")
    def list_billing_invoices(
        org_id: str,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> dict:
        require_membership(org_id, user, authorization)
        rows = db.scalars(select(BillingInvoice).where(BillingInvoice.org_id == org_id).order_by(BillingInvoice.issued_at.desc()).limit(100)).all()
        return {"items": [{"id": row.id, "invoice_number": row.invoice_number, "issued_at": row.issued_at.isoformat(), "invoice_data": row.invoice_data} for row in rows]}

    @app.get("/v1/organizations/{org_id}/billing/invoices/{invoice_id}/print", response_class=HTMLResponse)
    def print_billing_invoice(
        org_id: str,
        invoice_id: str,
        authorization: str = Header(default="", alias="Authorization"),
        user: dict = Depends(get_current_user),
        db: Session = Depends(get_session),
    ) -> HTMLResponse:
        require_membership(org_id, user, authorization)
        invoice = db.get(BillingInvoice, invoice_id)
        if invoice is None or invoice.org_id != org_id:
            raise HTTPException(status_code=404, detail="Payment receipt not found")
        data = invoice.invoice_data
        seller = data["seller"]
        buyer = data["buyer"]
        def cell(value: object) -> str:
            return html_escape(str(value if value is not None else ""))
        def rupees(paise: int) -> str:
            return f"₹{Decimal(paise) / Decimal(100):,.2f}"
        tax_rows = "".join(
            f"<tr><td>{label}</td><td>9%</td><td>{rupees(data[key])}</td></tr>"
            for label, key in (("CGST", "cgst_paise"), ("SGST", "sgst_paise")) if data.get(key, 0)
        )
        if data.get("igst_paise", 0):
            tax_rows += f"<tr><td>IGST</td><td>18%</td><td>{rupees(data['igst_paise'])}</td></tr>"
        signatory = seller.get("authorized_signatory") or "Authorised Signatory"
        document = f'''<!doctype html><html><head><meta charset="utf-8"><title>{cell(data['invoice_number'])}</title>
        <style>body{{font:14px Arial,sans-serif;color:#172033;margin:40px}}header{{display:flex;justify-content:space-between;gap:24px}}section{{margin:24px 0}}table{{width:100%;border-collapse:collapse}}td,th{{padding:11px;border:1px solid #d8deea;text-align:left}}.total{{font-size:18px}}button{{padding:10px 18px}}.sign{{margin:54px 0 0 auto;max-width:280px;text-align:center;border-top:1px solid #65748a;padding-top:9px}}.muted{{color:#52647b;font-size:12px}}@media print{{button{{display:none}}body{{margin:12mm}}}}</style></head><body>
        <button onclick="window.print()">Print / Save as PDF</button><header><div><h1>Payment Receipt / Advance Receipt Voucher</h1><strong>Document no. {cell(data['invoice_number'])}</strong><p>Issue date: {cell(data['issued_at'])}</p><p class="muted">Financial year: {cell(financial_year(datetime.fromisoformat(data['issued_at'])))} · Currency: INR</p></div><div><h2>{cell(seller.get('legal_name'))}</h2><p>{cell(seller.get('address'))}</p><p>GSTIN: {cell(seller.get('gstin'))}</p><p>State code: {cell(seller.get('state_code'))}</p></div></header>
        <section><h3>Bill to</h3><strong>{cell(buyer.get('legal_name'))}</strong><p>{cell(buyer.get('address_line1'))} {cell(buyer.get('address_line2'))}</p><p>{cell(buyer.get('city'))}, {cell(buyer.get('state'))} {cell(buyer.get('postal_code'))}, India</p><p>State code: {cell(buyer.get('state_code'))} · GSTIN: {cell(buyer.get('gstin') or 'Unregistered')}</p><p>Place of supply: {cell(data.get('place_of_supply', {}).get('state'))} ({cell(data.get('place_of_supply', {}).get('state_code'))})</p></section>
        <table><tr><th>Description</th><th>SAC</th><th>Qty</th><th>Taxable value</th></tr><tr><td>{cell(data.get('description'))}</td><td>{cell(data.get('sac'))}</td><td>1</td><td>{rupees(data['taxable_amount_paise'])}</td></tr><tr><th colspan="3">Tax component</th><th>Rate / amount</th></tr>{tax_rows}<tr class="total"><th colspan="3">Total payable (INR)</th><td><strong>{rupees(data['total_amount_paise'])}</strong></td></tr></table>
        <p class="muted">Reverse charge: {"Yes" if data.get("reverse_charge") else "No"} · Supply type: {cell(data.get('supply_type'))}</p><p class="muted">Payment method: {cell(data.get('payment_method'))} · Reference: {cell(data.get('payment_reference'))}</p><div class="sign">For {cell(seller.get('legal_name'))}<br/><strong>{cell(signatory)}</strong><br/>Authorised Signatory</div></body></html>'''
        return HTMLResponse(content=document, headers={"Content-Disposition": f"inline; filename={invoice.invoice_number.replace('/', '-')}.html"})

    return app


app = create_app()
