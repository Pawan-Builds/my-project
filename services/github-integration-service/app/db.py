from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class GitHubInstallState(Base):
    __tablename__ = "github_install_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    initiated_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    installation_id: Mapped[str | None] = mapped_column(String(32))
    code_verifier_ciphertext: Mapped[str | None] = mapped_column(Text)


class GitHubInstallation(Base):
    __tablename__ = "github_installations"

    installation_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    account_login: Mapped[str] = mapped_column(String(255), nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False, default="Unknown")
    repository_selection: Mapped[str] = mapped_column(String(24), nullable=False, default="selected")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="connected")
    connected_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    permissions_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    events_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    repositories: Mapped[list["GitHubRepository"]] = relationship(
        back_populates="installation", cascade="all, delete-orphan"
    )


class GitHubRepository(Base):
    __tablename__ = "github_repositories"
    __table_args__ = (
        UniqueConstraint("organization_id", "repository_id", name="uq_github_repo_org_repo"),
        Index("ix_github_repo_org_selected", "organization_id", "selected"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    installation_id: Mapped[str] = mapped_column(
        ForeignKey("github_installations.installation_id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_login: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(512), nullable=False)
    html_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_branch: Mapped[str] = mapped_column(String(255), nullable=False, default="main")
    language: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)
    selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    scan_status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_scanned")
    scan_error: Mapped[str | None] = mapped_column(String(500))
    detected_files_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    detected_technologies_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    installation: Mapped[GitHubInstallation] = relationship(back_populates="repositories")


class GitHubWebhookDelivery(Base):
    __tablename__ = "github_webhook_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_name: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str | None] = mapped_column(String(64))
    installation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    repository_id: Mapped[str | None] = mapped_column(String(32), index=True)
    processing_status: Mapped[str] = mapped_column(String(48), nullable=False, default="received")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class GitHubRepositoryEvent(Base):
    __tablename__ = "github_repository_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("github_webhook_deliveries.delivery_id", ondelete="CASCADE"), unique=True, nullable=False
    )
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    repository_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str | None] = mapped_column(String(64))
    ref_name: Mapped[str | None] = mapped_column(String(512))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    pull_request_number: Mapped[int | None] = mapped_column(Integer)
    head_ref: Mapped[str | None] = mapped_column(String(512))
    base_ref: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="received")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GitHubBuildEventOutbox(Base):
    """Durable hand-off from verified GitHub webhooks to the pipeline service.

    The outbox row is inserted in the same transaction as the webhook delivery
    and repository event. This prevents acknowledging a webhook while losing
    the corresponding pipeline trigger.
    """

    __tablename__ = "github_build_event_outbox"
    __table_args__ = (
        Index("ix_github_build_outbox_ready", "status", "available_at", "created_at"),
        Index("ix_github_build_outbox_claim", "status", "claimed_until"),
    )

    delivery_id: Mapped[str] = mapped_column(
        ForeignKey("github_webhook_deliveries.delivery_id", ondelete="CASCADE"),
        primary_key=True,
    )
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./github-integrations-local.db")
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
