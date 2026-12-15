from __future__ import annotations

import os
from datetime import datetime, timezone
from sqlalchemy import (
    DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint,
    create_engine, inspect,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class InfrastructureConnection(Base):
    __tablename__ = "infrastructure_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "provider", "name", name="uq_infra_connection_org_provider_name"),
        Index("ix_infra_connection_org_provider", "organization_id", "provider"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope_id: Mapped[str] = mapped_column(String(255), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(128))
    role_arn: Mapped[str | None] = mapped_column(String(512))
    external_id: Mapped[str | None] = mapped_column(String(128))
    config_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_authorization")
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    runs: Mapped[list["DiscoveryRun"]] = relationship(back_populates="connection")


class DiscoveryAgent(Base):
    __tablename__ = "infrastructure_agents"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_infra_agent_org_name"),
        Index("ix_infra_agent_org_status", "organization_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    agent_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_enrollment")
    enrollment_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    enrollment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    agent_version: Mapped[str | None] = mapped_column(String(64))
    capabilities_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    runs: Mapped[list["DiscoveryRun"]] = relationship(back_populates="agent")


class DiscoveryRun(Base):
    __tablename__ = "infrastructure_discovery_runs"
    __table_args__ = (
        Index("ix_infra_run_org_created", "organization_id", "created_at"),
        Index("ix_infra_run_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    connection_id: Mapped[str | None] = mapped_column(ForeignKey("infrastructure_connections.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("infrastructure_agents.id", ondelete="CASCADE"), index=True)
    scope_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_summary: Mapped[str | None] = mapped_column(String(1000))
    requested_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    connection: Mapped[InfrastructureConnection | None] = relationship(back_populates="runs")
    agent: Mapped[DiscoveryAgent | None] = relationship(back_populates="runs")


class InventoryResource(Base):
    __tablename__ = "infrastructure_inventory"
    __table_args__ = (
        UniqueConstraint("organization_id", "resource_key", name="uq_infra_inventory_org_resource_key"),
        Index("ix_infra_inventory_org_provider_type", "organization_id", "provider", "resource_type"),
        Index("ix_infra_inventory_org_seen", "organization_id", "last_seen_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    resource_key: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    connection_id: Mapped[str | None] = mapped_column(ForeignKey("infrastructure_connections.id", ondelete="SET NULL"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("infrastructure_agents.id", ondelete="SET NULL"), index=True)
    last_seen_run_id: Mapped[str | None] = mapped_column(ForeignKey("infrastructure_discovery_runs.id", ondelete="SET NULL"))
    resource_type: Mapped[str] = mapped_column(String(160), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    region: Mapped[str | None] = mapped_column(String(128))
    location: Mapped[str | None] = mapped_column(String(255))
    lifecycle_state: Mapped[str | None] = mapped_column(String(64))
    tags_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    inventory_status: Mapped[str] = mapped_column(String(24), nullable=False, default="present")


class InfrastructureAuditEvent(Base):
    __tablename__ = "infrastructure_audit_events"
    __table_args__ = (Index("ix_infra_audit_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_sub: Mapped[str | None] = mapped_column(String(255))
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128))
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)



class InfrastructureAdoptionBundle(Base):
    __tablename__ = "infrastructure_adoption_bundles"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key_hash", name="uq_infra_adoption_org_idempotency"),
        Index("ix_infra_adoption_bundle_org_created", "organization_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(ForeignKey("infrastructure_connections.id", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="bundle_ready")
    state_backend_mode: Mapped[str] = mapped_column(String(24), nullable=False)
    state_backend_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    files_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    bundle_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    imported_report_json: Mapped[dict | None] = mapped_column(JSON)
    imported_reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    resources: Mapped[list["InfrastructureAdoptionResource"]] = relationship(back_populates="bundle", cascade="all, delete-orphan")


class InfrastructureAdoptionResource(Base):
    __tablename__ = "infrastructure_adoption_resources"
    __table_args__ = (
        UniqueConstraint("organization_id", "inventory_resource_id", name="uq_infra_adoption_org_inventory_resource"),
        Index("ix_infra_adoption_resource_org_status", "organization_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    bundle_id: Mapped[str] = mapped_column(ForeignKey("infrastructure_adoption_bundles.id", ondelete="CASCADE"), nullable=False, index=True)
    inventory_resource_id: Mapped[str] = mapped_column(ForeignKey("infrastructure_inventory.id", ondelete="RESTRICT"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(24), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(160), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    terraform_type: Mapped[str] = mapped_column(String(128), nullable=False)
    terraform_address: Mapped[str] = mapped_column(String(255), nullable=False)
    import_id: Mapped[str] = mapped_column(String(1024), nullable=False)
    region: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="bundle_ready")
    baseline_fingerprint: Mapped[str | None] = mapped_column(String(64))
    observed_fingerprint: Mapped[str | None] = mapped_column(String(64))
    change_status: Mapped[str] = mapped_column(String(40), nullable=False, default="not_reported")
    last_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    bundle: Mapped[InfrastructureAdoptionBundle] = relationship(back_populates="resources")

def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./infrastructure-local.db")
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def apply_migrations(engine) -> None:
    """Create local development schemas or verify externally migrated production schemas.

    Production deployments must apply versioned SQL migrations before starting the
    service. Metadata.create_all is intentionally limited to non-production local
    environments so a production deployment cannot silently bypass migration review.
    """
    auto_setting = os.getenv("INFRA_AUTO_CREATE_SCHEMA", "").strip().lower()
    valid_settings = {"", "0", "false", "no", "off", "1", "true", "yes", "on"}
    if auto_setting not in valid_settings:
        raise RuntimeError("INFRA_AUTO_CREATE_SCHEMA must be an explicit boolean value")
    is_production = os.getenv("APP_ENV", "development").strip().lower() == "production"
    requested_auto_create = auto_setting in {"1", "true", "yes", "on"}
    if is_production and requested_auto_create:
        raise RuntimeError("INFRA_AUTO_CREATE_SCHEMA must be false in production; apply versioned migrations out of band")
    auto_create = (not is_production) if not auto_setting else requested_auto_create
    if auto_create:
        Base.metadata.create_all(bind=engine)
        return

    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    required = set(Base.metadata.tables)
    missing = sorted(required - existing)
    if missing:
        raise RuntimeError(
            "Infrastructure database schema is missing required tables; apply the approved "
            f"versioned migrations before startup: {', '.join(missing)}"
        )


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
