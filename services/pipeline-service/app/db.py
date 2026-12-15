from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text,
    UniqueConstraint, create_engine, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class RegistryConnection(Base):
    __tablename__ = "pipeline_registry_connections"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_pipeline_registry_org_name"),
        Index("ix_pipeline_registry_org", "organization_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    registry_host: Mapped[str] = mapped_column(String(255), nullable=False)
    repository_prefix: Mapped[str] = mapped_column(String(255), nullable=False)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    password_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    configs: Mapped[list["PipelineConfig"]] = relationship(back_populates="registry")


class PipelineConfig(Base):
    __tablename__ = "pipeline_configs"
    __table_args__ = (
        UniqueConstraint("organization_id", "repository_id", name="uq_pipeline_config_org_repo"),
        Index("ix_pipeline_config_org_enabled", "organization_id", "enabled"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    installation_id: Mapped[str] = mapped_column(String(32), nullable=False)
    repository_full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dockerfile_path: Mapped[str] = mapped_column(String(512), nullable=False, default="Dockerfile")
    context_path: Mapped[str] = mapped_column(String(512), nullable=False, default=".")
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    test_target: Mapped[str | None] = mapped_column(String(64), nullable=True)
    branch_allowlist_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    trigger_push: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    trigger_pull_request: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    registry_id: Mapped[str | None] = mapped_column(ForeignKey("pipeline_registry_connections.id", ondelete="SET NULL"))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    registry: Mapped[RegistryConnection | None] = relationship(back_populates="configs")
    runs: Mapped[list["PipelineRun"]] = relationship(back_populates="config")


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = (
        UniqueConstraint("delivery_id", name="uq_pipeline_run_delivery"),
        Index("ix_pipeline_run_org_created", "organization_id", "created_at"),
        Index("ix_pipeline_run_status_lease", "status", "lease_expires_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    config_id: Mapped[str] = mapped_column(ForeignKey("pipeline_configs.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    repository_full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    delivery_id: Mapped[str | None] = mapped_column(String(128))
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_action: Mapped[str | None] = mapped_column(String(64))
    branch_name: Mapped[str] = mapped_column(String(512), nullable=False)
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    pull_request_number: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    image_ref: Mapped[str | None] = mapped_column(String(1000))
    image_digest: Mapped[str | None] = mapped_column(String(255))
    sbom_sha256: Mapped[str | None] = mapped_column(String(64))
    sbom_cyclonedx_json: Mapped[str | None] = mapped_column(Text)
    build_provenance_json: Mapped[dict | None] = mapped_column(JSON)
    failure_code: Mapped[str | None] = mapped_column(String(64))
    failure_message: Mapped[str | None] = mapped_column(String(1000))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    worker_id: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    triggered_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    config: Mapped[PipelineConfig] = relationship(back_populates="runs")
    logs: Mapped[list["PipelineLog"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class PipelineLog(Base):
    __tablename__ = "pipeline_logs"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_pipeline_log_run_sequence"),
        Index("ix_pipeline_logs_run_sequence", "run_id", "sequence"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("pipeline_runs.id", ondelete="CASCADE"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    run: Mapped[PipelineRun] = relationship(back_populates="logs")


class PipelinePreviewEventOutbox(Base):
    __tablename__ = "pipeline_preview_event_outbox"
    __table_args__ = (Index("ix_pipeline_preview_outbox_status_available", "status", "available_at"),)

    delivery_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GitHubEventInbox(Base):
    __tablename__ = "pipeline_github_event_inbox"

    delivery_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./pipeline-local.db")
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def apply_migrations(engine) -> None:
    """Apply small, additive migrations needed by this service.

    Fresh databases are created from SQLAlchemy metadata. Existing PostgreSQL
    volumes receive additive ALTER statements; no customer data is dropped.
    A future release will move these migrations into Alembic revisions.
    """
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE pipeline_configs ADD COLUMN IF NOT EXISTS test_target VARCHAR(64)"
            ))
            connection.execute(text("ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS sbom_sha256 VARCHAR(64)"))
            connection.execute(text("ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS sbom_cyclonedx_json TEXT"))
            connection.execute(text("ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS build_provenance_json JSONB"))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
