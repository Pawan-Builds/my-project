from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import Boolean, DateTime, Integer, JSON, Numeric, String, Text, UniqueConstraint, Index, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class OrganizationEntitlement(Base):
    __tablename__ = "organization_entitlements"

    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    plan_name: Mapped[str] = mapped_column(String(32), nullable=False, default="Base")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="trial")
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_days_at_signup: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./entitlements-local.db")
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


def seed_demo_org(session: Session, org_id: str, trial_days: int, plan_name: str = "Professional") -> None:
    existing = session.get(OrganizationEntitlement, org_id)
    if existing:
        return
    now = datetime.now(timezone.utc)
    session.add(
        OrganizationEntitlement(
            org_id=org_id,
            plan_name=plan_name,
            status="trial",
            trial_started_at=now,
            trial_ends_at=now + timedelta(days=trial_days),
            paid_until=None,
            trial_days_at_signup=trial_days,
            created_at=now,
            updated_at=now,
            metadata_json={"seeded_for_local_development": True},
        )
    )
    session.commit()


def entitlement_payload(row: OrganizationEntitlement) -> dict:
    now = datetime.now(timezone.utc)
    ends = row.paid_until if row.status == "paid" else row.trial_ends_at
    if ends is not None and ends.tzinfo is None:
        ends = ends.replace(tzinfo=timezone.utc)
    if row.status == "paid":
        active = ends is None or ends > now
    else:
        # v0.21 freemium policy: Free and legacy trial records are browse-only.
        # Premium features unlock only after a verified paid subscription.
        active = False

    plan = row.plan_name.lower()
    enterprise = plan == "enterprise"
    return {
        "org_id": row.org_id,
        "plan": row.plan_name,
        "status": row.status,
        "is_active": active,
        "trial_started_at": row.trial_started_at.isoformat() if row.trial_started_at else None,
        "trial_ends_at": row.trial_ends_at.isoformat() if row.trial_ends_at else None,
        "paid_until": row.paid_until.isoformat() if row.paid_until else None,
        "trial_days_at_signup": row.trial_days_at_signup,
        "features": {
            "public_catalogue": True,
            "workspace_access": True,
            "usage_view": True,
            "free_plan": row.plan_name.lower() == "free",
            # Advisor, guided architecture drafts, immutable versions and cost estimation are
            # separately checked by the Architecture Advisor service.
            "architecture_advisor": active,
            "architecture_builder": active,
            "architecture_versioning": active,
            "cost_estimation": active,
            "finops_dashboard": active,
            "finops_budgets": active,
            "finops_actual_spend": active,
            "finops_optimization": active,
            "personalized_blueprints": active,
            "github_integration": active,
            "repository_discovery": active,
            "build_pipelines": active,
            "governance": active,
            "compliance_monitoring": active,
            "audit_logs": active,
            "audit_export": active,
            # v0.7 read-only Identify capability. Adapt/Build remain separately gated.
            "infrastructure_discovery": active,
            "existing_infrastructure_identification": active,
            # Planned capabilities stay disabled until their services and controls are implemented.
            # v0.8 customer-controlled Terraform import bundle. Full source export remains a separate future feature.
            # BYOC does not execute imports or operate customer Terraform state.
            "infrastructure_adoption": active,
            # Local-only opt-in for the v0.9 provisioning sandbox. Production must
            # receive this entitlement from verified billing logic in a later release.
            "infrastructure_provisioning": active and (
                os.getenv("APP_ENV", "development").strip().lower() != "production"
                and os.getenv("ENTITLEMENTS_DEV_ENABLE_INFRASTRUCTURE_PROVISIONING", "false").strip().lower() in {"1", "true", "yes", "on"}
            ),
            "infrastructure_mutation": False,
            "source_export": False,
            "managed_execution": False,
            "git_based_deployment": False,
            "preview_environments": False,
            "ai_troubleshooting": False,
            "mcp_read_access": False,
            "terraform_provider": False,
            "sso_saml_oidc": False,
            "scim": False,
            "self_hosted_control_plane": False,
            "custom_enterprise_governance": False,
        },
        "limits": {
            "plan": row.plan_name,
            "quotas_are_configured_by_billing": False,
        },
        "note": "Free workspaces retain public catalogue and workspace visibility. Premium features require a verified active paid subscription; legacy trial records are browse-only.",
    }


class UsageEvent(Base):
    __tablename__ = "usage_events"
    __table_args__ = (
        UniqueConstraint("org_id", "source", "idempotency_key", name="uq_usage_events_org_source_idem"),
        Index("ix_usage_events_org_period", "org_id", "occurred_at"),
        Index("ix_usage_events_org_meter_period", "org_id", "meter_name", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False)
    meter_name: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)


class BillingSubscription(Base):
    __tablename__ = "billing_subscriptions"

    org_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # Legacy Stripe references are retained for historical records only; new checkout uses Razorpay or bank transfer.
    stripe_customer_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True, index=True)
    plan_name: Mapped[str] = mapped_column(String(32), nullable=False, default="Free")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="free")
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    billing_period: Mapped[str | None] = mapped_column(String(16), nullable=True)
    payment_provider: Mapped[str] = mapped_column(String(24), nullable=False, default="legacy")
    payment_method: Mapped[str | None] = mapped_column(String(24), nullable=True)
    last_order_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class BillingWebhookEvent(Base):
    __tablename__ = "billing_webhook_events"

    event_id: Mapped[str] = mapped_column(String(160), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BillingOrder(Base):
    __tablename__ = "billing_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "idempotency_key", name="uq_billing_orders_org_idempotency"),
        Index("ix_billing_orders_org_created", "org_id", "created_at"),
        Index("ix_billing_orders_status_created", "status", "created_at"),
        # Atomic DB guard against two concurrent checkouts for one organization.
        # Releasing the order to paid/cancelled/expired/provider_failed frees the slot.
        Index(
            "uq_billing_orders_one_open_per_org", "org_id", unique=True,
            postgresql_where=text("status IN ('creating','provider_unknown','created','payment_failed','awaiting_transfer','pending_verification')"),
            sqlite_where=text("status IN ('creating','provider_unknown','created','payment_failed','awaiting_transfer','pending_verification')"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    plan_name: Mapped[str] = mapped_column(String(32), nullable=False)
    billing_period: Mapped[str] = mapped_column(String(16), nullable=False)
    period_months: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    taxable_amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    gst_rate_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=18)
    cgst_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sgst_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    igst_paise: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gst_amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    total_amount_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    razorpay_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    razorpay_payment_id: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    bank_transfer_reference: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    bank_transfer_utr: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    bank_transfer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    billing_address: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    seller_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invoice_number: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    failure_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingInvoiceSequence(Base):
    __tablename__ = "billing_invoice_sequences"
    financial_year: Mapped[str] = mapped_column(String(7), primary_key=True)
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class BillingInvoice(Base):
    __tablename__ = "billing_invoices"
    __table_args__ = (UniqueConstraint("billing_order_id", name="uq_billing_invoices_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    billing_order_id: Mapped[str] = mapped_column(String(36), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    invoice_data: Mapped[dict] = mapped_column(JSON, nullable=False)


class BillingPaymentAudit(Base):
    __tablename__ = "billing_payment_audit"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    billing_order_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
