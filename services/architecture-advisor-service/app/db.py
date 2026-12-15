from __future__ import annotations

import os
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    Date,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ArchitectureDesign(Base):
    __tablename__ = "architecture_designs"
    __table_args__ = (
        Index("ix_architecture_design_org_updated", "org_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    project_name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    versions: Mapped[list["ArchitectureVersion"]] = relationship(
        back_populates="design", cascade="all, delete-orphan", order_by="ArchitectureVersion.version"
    )


class ArchitectureVersion(Base):
    __tablename__ = "architecture_versions"
    __table_args__ = (
        UniqueConstraint("design_id", "version", name="uq_architecture_version_number"),
        Index("ix_architecture_version_org_design", "org_id", "design_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    design_id: Mapped[str] = mapped_column(ForeignKey("architecture_designs.id", ondelete="CASCADE"), nullable=False)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    change_note: Mapped[str] = mapped_column(String(500), nullable=False, default="Saved architecture draft")
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    design: Mapped[ArchitectureDesign] = relationship(back_populates="versions")


class PricingSnapshot(Base):
    __tablename__ = "pricing_snapshots"
    __table_args__ = (
        Index("ix_pricing_snapshot_lookup", "provider", "region", "active", "effective_at"),
        Index(
            "uq_pricing_snapshot_one_active_region", "provider", "region", unique=True,
            postgresql_where=text("active IS TRUE"), sqlite_where=text("active = 1"),
        ),
        UniqueConstraint("provider", "region", "checksum_sha256", name="uq_pricing_snapshot_source_checksum"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    rates: Mapped[list["PricingRate"]] = relationship(back_populates="snapshot", cascade="all, delete-orphan")


class PricingRate(Base):
    __tablename__ = "pricing_rates"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "service_code", "unit", name="uq_pricing_rate_service_unit"),
        Index("ix_pricing_rate_snapshot_code", "snapshot_id", "service_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("pricing_snapshots.id", ondelete="CASCADE"), nullable=False)
    service_code: Mapped[str] = mapped_column(String(100), nullable=False)
    unit: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)

    snapshot: Mapped[PricingSnapshot] = relationship(back_populates="rates")


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./architecture-advisor-local.db")
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def build_session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def initialize_schema(engine, auto_create: bool) -> None:
    if auto_create:
        Base.metadata.create_all(engine)
        return
    from sqlalchemy import inspect

    required = {"architecture_designs", "architecture_versions", "pricing_snapshots", "pricing_rates", "finops_budgets", "finops_spend_observations", "finops_spend_line_items", "finops_signals", "finops_audit_events"}
    existing = set(inspect(engine).get_table_names())
    missing = sorted(required - existing)
    if missing:
        raise RuntimeError(
            "Architecture Advisor schema is not ready. Apply the architecture-advisor migration before startup; "
            f"missing tables: {', '.join(missing)}"
        )


class FinOpsBudget(Base):
    __tablename__ = "finops_budgets"
    __table_args__ = (
        Index("ix_finops_budget_org_active", "org_id", "active"),
        UniqueConstraint("org_id", "name", name="uq_finops_budget_org_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    account_id: Mapped[str | None] = mapped_column(String(128))
    region: Mapped[str | None] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    monthly_limit: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    thresholds_pct: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: [50, 80, 100])
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class FinOpsSpendObservation(Base):
    __tablename__ = "finops_spend_observations"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "provider", "account_id", "region", "observed_on",
            name="uq_finops_spend_org_scope_day",
        ),
        Index("ix_finops_spend_org_date", "org_id", "observed_on"),
        Index("ix_finops_spend_org_provider_date", "org_id", "provider", "observed_on"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    account_id: Mapped[str] = mapped_column(String(128), nullable=False)
    region: Mapped[str] = mapped_column(String(64), nullable=False, default="all")
    observed_on: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String(1000))
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    imported_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    line_items: Mapped[list["FinOpsSpendLineItem"]] = relationship(
        back_populates="observation", cascade="all, delete-orphan", order_by="FinOpsSpendLineItem.service_code"
    )


class FinOpsSpendLineItem(Base):
    __tablename__ = "finops_spend_line_items"
    __table_args__ = (
        UniqueConstraint("observation_id", "service_code", name="uq_finops_spend_line_observation_service"),
        Index("ix_finops_spend_line_observation", "observation_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    observation_id: Mapped[str] = mapped_column(ForeignKey("finops_spend_observations.id", ondelete="CASCADE"), nullable=False)
    service_code: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    usage_quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))
    usage_unit: Mapped[str | None] = mapped_column(String(64))
    tags_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    observation: Mapped[FinOpsSpendObservation] = relationship(back_populates="line_items")


class FinOpsSignal(Base):
    __tablename__ = "finops_signals"
    __table_args__ = (
        UniqueConstraint("org_id", "fingerprint", name="uq_finops_signal_org_fingerprint"),
        Index("ix_finops_signal_org_status_created", "org_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(40), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(255), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_sub: Mapped[str | None] = mapped_column(String(255))


class FinOpsAuditEvent(Base):
    __tablename__ = "finops_audit_events"
    __table_args__ = (Index("ix_finops_audit_org_created", "org_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(36))
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
