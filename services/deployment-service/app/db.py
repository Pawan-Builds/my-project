from __future__ import annotations

import os
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint, create_engine, inspect, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class DeploymentTarget(Base):
    __tablename__ = "deployment_targets"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_deployment_target_org_name"),
        Index("ix_deployment_target_org_status", "organization_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    runtime_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_enrollment")
    enrollment_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    enrollment_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agent_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(128))
    agent_version: Mapped[str | None] = mapped_column(String(64))
    capabilities_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSON, nullable=False, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    deployments: Mapped[list["Deployment"]] = relationship(back_populates="target")


class Deployment(Base):
    __tablename__ = "deployments"
    __table_args__ = (
        Index("ix_deployment_org_created", "organization_id", "created_at"),
        Index("ix_deployment_target_status", "target_id", "status"),
        Index("ix_deployment_lease", "status", "lease_expires_at"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_deployment_org_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("deployment_targets.id", ondelete="CASCADE"), nullable=False, index=True)
    pipeline_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    image_ref: Mapped[str] = mapped_column(String(1000), nullable=False)
    image_digest: Mapped[str] = mapped_column(String(255), nullable=False)
    immutable_image_ref: Mapped[str] = mapped_column(String(1200), nullable=False)
    application_name: Mapped[str] = mapped_column(String(120), nullable=False)
    runtime_type: Mapped[str] = mapped_column(String(32), nullable=False)
    runtime_config_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="planning_queued")
    plan_hash: Mapped[str | None] = mapped_column(String(64))
    plan_summary_json: Mapped[dict | None] = mapped_column(JSON)
    plan_output: Mapped[str | None] = mapped_column(Text)
    approval_by_sub: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_phase: Mapped[str | None] = mapped_column(String(24))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(1000))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rollback_of_deployment_id: Mapped[str | None] = mapped_column(String(64), index=True)
    rollback_to_deployment_id: Mapped[str | None] = mapped_column(String(64), index=True)
    is_preview: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pull_request_number: Mapped[int | None] = mapped_column(Integer, index=True)

    target: Mapped[DeploymentTarget] = relationship(back_populates="deployments")
    events: Mapped[list["DeploymentEvent"]] = relationship(
        back_populates="deployment", cascade="all, delete-orphan"
    )


class PreviewEnvironment(Base):
    __tablename__ = "preview_environments"
    __table_args__ = (
        UniqueConstraint("target_id", "repository_id", "pull_request_number", name="uq_preview_target_repo_pr"),
        Index("ix_preview_org_status_expiry", "organization_id", "status", "expires_at"),
        Index("ix_preview_cleanup_lease", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("deployment_targets.id", ondelete="CASCADE"), nullable=False, index=True)
    deployment_id: Mapped[str] = mapped_column(ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False)
    pull_request_number: Mapped[int] = mapped_column(Integer, nullable=False)
    preview_key: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    preview_ttl_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    cleanup_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cleaned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeploymentTargetEvent(Base):
    __tablename__ = "deployment_target_events"
    __table_args__ = (Index("ix_deployment_target_event_org_created", "organization_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("deployment_targets.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(String(1000), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DeploymentEvent(Base):
    __tablename__ = "deployment_events"
    __table_args__ = (
        Index("ix_deployment_event_org_created", "organization_id", "created_at"),
        Index("ix_deployment_event_deployment_created", "deployment_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    deployment_id: Mapped[str] = mapped_column(ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False)
    actor_sub: Mapped[str | None] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(String(1000), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    deployment: Mapped[Deployment] = relationship(back_populates="events")


class DeploymentReconciliationEvidence(Base):
    __tablename__ = "deployment_reconciliation_evidence"
    __table_args__ = (
        Index("ix_deployment_reconcile_org_created", "organization_id", "created_at"),
        Index("ix_deployment_reconcile_deployment_created", "deployment_id", "created_at"),
        UniqueConstraint("deployment_id", "attempt", name="uq_deployment_reconcile_attempt"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    deployment_id: Mapped[str] = mapped_column(
        ForeignKey("deployments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    agent_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_version: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    runtime_state: Mapped[str] = mapped_column(String(24), nullable=False)
    observed_image_ref: Mapped[str | None] = mapped_column(String(1200))
    observed_image_digest: Mapped[str | None] = mapped_column(String(255))
    desired_image_digest: Mapped[str] = mapped_column(String(255), nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    report_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./deployments-local.db")
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def apply_migrations(engine) -> None:
    """Create the initial schema and apply idempotent additive compatibility migrations.

    Use SQLAlchemy inspection for idempotency instead of PostgreSQL-only
    ``ADD COLUMN IF NOT EXISTS`` so local SQLite tests/dev databases work too.
    """
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    def add_missing_columns(table_name: str, definitions: dict[str, str]) -> None:
        if table_name not in tables:
            return
        existing = {column["name"] for column in inspect(engine).get_columns(table_name)}
        for column_name, sql_type in definitions.items():
            if column_name in existing:
                continue
            with engine.begin() as connection:
                connection.execute(text(
                    f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {sql_type}'
                ))

    add_missing_columns("deployments", {
        "idempotency_key": "VARCHAR(128)",
        "rollback_of_deployment_id": "VARCHAR(64)",
        "rollback_to_deployment_id": "VARCHAR(64)",
        "is_preview": "BOOLEAN NOT NULL DEFAULT FALSE",
        "pull_request_number": "INTEGER",
    })
    if "deployments" in tables:
        with engine.begin() as connection:
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_deployment_org_idempotency "
                "ON deployments (organization_id, idempotency_key)"
            ))

    add_missing_columns("preview_environments", {
        "preview_ttl_hours": "INTEGER NOT NULL DEFAULT 24",
    })


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
