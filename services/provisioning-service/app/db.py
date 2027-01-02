from __future__ import annotations

import os
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Integer, BigInteger, JSON, Numeric, String, text,
    Text, UniqueConstraint, create_engine, inspect,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class CloudTarget(Base):
    __tablename__ = "provisioning_targets"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_provisioning_target_org_name"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_provisioning_target_org_idempotency"),
        Index("ix_provisioning_target_org_status", "organization_id", "status"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="aws")
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    region: Mapped[str] = mapped_column(String(32), nullable=False)
    role_arn: Mapped[str] = mapped_column(String(512), nullable=False)
    external_id_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    state_bucket: Mapped[str] = mapped_column(String(222), nullable=False)
    state_key_prefix: Mapped[str] = mapped_column(String(255), nullable=False)
    tenant_id: Mapped[str | None] = mapped_column(String(64))
    resource_group_name: Mapped[str | None] = mapped_column(String(90))
    state_resource_group: Mapped[str | None] = mapped_column(String(90))
    state_container: Mapped[str | None] = mapped_column(String(63))
    state_tenant_id: Mapped[str | None] = mapped_column(String(64))
    state_subscription_id: Mapped[str | None] = mapped_column(String(64))
    state_client_id: Mapped[str | None] = mapped_column(String(64))
    gcp_service_account_email: Mapped[str | None] = mapped_column(String(320))
    gcp_state_project_id: Mapped[str | None] = mapped_column(String(64))
    gcp_state_service_account_email: Mapped[str | None] = mapped_column(String(320))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_authorization")
    config_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProvisioningStack(Base):
    __tablename__ = "provisioning_stacks"
    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_provisioning_stack_org_name"),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_provisioning_stack_org_idempotency"),
        Index("ix_provisioning_stack_org_status", "organization_id", "status"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("provisioning_targets.id", ondelete="RESTRICT"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    template_key: Mapped[str] = mapped_column(String(64), nullable=False)
    template_version: Mapped[str] = mapped_column(String(32), nullable=False)
    inputs_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    state_key: Mapped[str] = mapped_column(String(512), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    config_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    outputs_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProvisioningPlan(Base):
    __tablename__ = "provisioning_plans"
    __table_args__ = (
        Index("ix_provisioning_plan_org_stack_created", "organization_id", "stack_id", "created_at"),
        Index("ix_provisioning_plan_status_expiry", "status", "expires_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    stack_id: Mapped[str] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="CASCADE"), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("provisioning_targets.id", ondelete="RESTRICT"), nullable=False)
    plan_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_plan: Mapped[str] = mapped_column(Text, nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="planned")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_by_sub: Mapped[str | None] = mapped_column(String(255))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    apply_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProvisioningPlanCostReview(Base):
    __tablename__ = "provisioning_plan_cost_reviews"
    __table_args__ = (
        UniqueConstraint("organization_id", "plan_id", name="uq_provisioning_cost_review_org_plan"),
        Index("ix_provisioning_cost_review_org_created", "organization_id", "created_at"),
        CheckConstraint("monthly_cost_delta > 0", name="ck_provisioning_cost_review_positive_delta"),
        CheckConstraint("impact_status IN ('within_budget', 'over_budget', 'no_budget_configured')", name="ck_provisioning_cost_review_status"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("provisioning_plans.id", ondelete="CASCADE"), nullable=False)
    reviewer_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    plan_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    binding_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    monthly_cost_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    rationale: Mapped[str] = mapped_column(String(500), nullable=False)
    impact_status: Mapped[str] = mapped_column(String(32), nullable=False)
    budget_snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    review_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProvisioningJob(Base):
    __tablename__ = "provisioning_jobs"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_provisioning_job_org_idempotency"),
        UniqueConstraint("plan_id", name="uq_provisioning_job_plan"),
        Index("ix_provisioning_job_status_created", "status", "created_at"),
        # A stack has one durable execution lane. The partial index allows
        # completed/failed jobs to remain queryable while preventing two live
        # Terraform operations from racing against the same remote state key.
        Index(
            "uq_provisioning_job_active_stack", "stack_id", unique=True,
            postgresql_where=text("stack_id IS NOT NULL AND status IN ('queued', 'running')"),
            sqlite_where=text("stack_id IS NOT NULL AND status IN ('queued', 'running')"),
        ),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_targets.id", ondelete="SET NULL"))
    stack_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="SET NULL"))
    plan_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_plans.id", ondelete="SET NULL"))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lease_token_hash: Mapped[str | None] = mapped_column(String(64))
    lease_generation: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    lease_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_summary: Mapped[str | None] = mapped_column(String(1000))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    context_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class ProvisioningAuditEvent(Base):
    __tablename__ = "provisioning_audit_events"
    __table_args__ = (
        Index("ix_provisioning_audit_org_created", "organization_id", "created_at"),
        UniqueConstraint("organization_id", "chain_sequence", name="uq_provisioning_audit_org_chain_sequence"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor_sub: Mapped[str | None] = mapped_column(String(255))
    actor_type: Mapped[str] = mapped_column(String(24), nullable=False, default="user")
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    chain_sequence: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    previous_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditChainHead(Base):
    __tablename__ = "provisioning_audit_chain_heads"
    organization_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    last_sequence: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    last_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


def build_engine(database_url: str | None = None):
    url = database_url or os.getenv("DATABASE_URL", "sqlite:///./provisioning-local.db")
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in {"sqlite://", "sqlite:///:memory:"} or url.endswith(":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def apply_migrations(engine) -> None:
    auto = os.getenv("PROVISIONING_AUTO_CREATE_SCHEMA", "").strip().lower()
    if auto not in {"", "0", "false", "no", "off", "1", "true", "yes", "on"}:
        raise RuntimeError("PROVISIONING_AUTO_CREATE_SCHEMA must be a boolean")
    prod = os.getenv("APP_ENV", "development").strip().lower() == "production"
    enabled = auto in {"1", "true", "yes", "on"}
    if prod and enabled:
        raise RuntimeError("PROVISIONING_AUTO_CREATE_SCHEMA must be false in production")
    if enabled or (not prod and not auto):
        Base.metadata.create_all(engine)
        if engine.dialect.name == "sqlite":
            with engine.begin() as connection:
                stack_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_stacks")}
                if "outputs_json" not in stack_columns:
                    connection.execute(text("ALTER TABLE provisioning_stacks ADD COLUMN outputs_json JSON NOT NULL DEFAULT '{}'"))
                if "verified_at" not in stack_columns:
                    connection.execute(text("ALTER TABLE provisioning_stacks ADD COLUMN verified_at DATETIME NULL"))
                audit_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_audit_events")}
                for name, ddl in {
                    "chain_sequence": "BIGINT NULL", "previous_hash": "VARCHAR(64) NULL", "event_hash": "VARCHAR(64) NULL",
                }.items():
                    if name not in audit_columns:
                        connection.execute(text(f"ALTER TABLE provisioning_audit_events ADD COLUMN {name} {ddl}"))
                job_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_jobs")}

                if "context_json" not in job_columns:
                    connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN context_json JSON NOT NULL DEFAULT '{}'"))
                if "lease_generation" not in job_columns:
                    connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN lease_generation BIGINT NOT NULL DEFAULT 0"))
                if "lease_heartbeat_at" not in job_columns:
                    connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN lease_heartbeat_at DATETIME NULL"))
                duplicate_stack = connection.execute(text(
                    "SELECT stack_id, COUNT(*) AS active_count FROM provisioning_jobs "
                    "WHERE stack_id IS NOT NULL AND status IN ('queued', 'running') "
                    "GROUP BY stack_id HAVING COUNT(*) > 1 LIMIT 1"
                )).first()
                if duplicate_stack:
                    raise RuntimeError(
                        "Provisioning migration 0009 is blocked: multiple active jobs exist for stack "
                        f"{duplicate_stack[0]}; inspect and reconcile these jobs before retrying."
                    )
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_job_active_stack "
                    "ON provisioning_jobs (stack_id) "
                    "WHERE stack_id IS NOT NULL AND status IN ('queued', 'running')"
                ))
                target_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_targets")}
                for name, ddl in {
                    "tenant_id": "VARCHAR(64) NULL", "resource_group_name": "VARCHAR(90) NULL",
                    "state_resource_group": "VARCHAR(90) NULL", "state_container": "VARCHAR(63) NULL",
                    "state_tenant_id": "VARCHAR(64) NULL", "state_subscription_id": "VARCHAR(64) NULL",
                    "state_client_id": "VARCHAR(64) NULL", "gcp_service_account_email": "VARCHAR(320) NULL",
                    "gcp_state_project_id": "VARCHAR(64) NULL", "gcp_state_service_account_email": "VARCHAR(320) NULL",
                }.items():
                    if name not in target_columns:
                        connection.execute(text(f"ALTER TABLE provisioning_targets ADD COLUMN {name} {ddl}"))
        else:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE provisioning_stacks ADD COLUMN IF NOT EXISTS outputs_json JSON NOT NULL DEFAULT '{}'"))
                connection.execute(text("ALTER TABLE provisioning_stacks ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ NULL"))
                connection.execute(text("ALTER TABLE provisioning_targets ALTER COLUMN account_id TYPE VARCHAR(64)"))
                connection.execute(text("ALTER TABLE provisioning_targets ALTER COLUMN state_bucket TYPE VARCHAR(222)"))
                connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN IF NOT EXISTS context_json JSON NOT NULL DEFAULT '{}'"))
                connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN IF NOT EXISTS lease_generation BIGINT NOT NULL DEFAULT 0"))
                connection.execute(text("ALTER TABLE provisioning_jobs ADD COLUMN IF NOT EXISTS lease_heartbeat_at TIMESTAMPTZ NULL"))
                duplicate_stack = connection.execute(text(
                    "SELECT stack_id, COUNT(*) AS active_count FROM provisioning_jobs "
                    "WHERE stack_id IS NOT NULL AND status IN ('queued', 'running') "
                    "GROUP BY stack_id HAVING COUNT(*) > 1 LIMIT 1"
                )).first()
                if duplicate_stack:
                    raise RuntimeError(
                        "Provisioning migration 0009 is blocked: multiple active jobs exist for stack "
                        f"{duplicate_stack[0]}; inspect and reconcile these jobs before retrying."
                    )
                connection.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_job_active_stack "
                    "ON provisioning_jobs (stack_id) "
                    "WHERE stack_id IS NOT NULL AND status IN ('queued', 'running')"
                ))
                for name, ddl in {
                    "tenant_id": "VARCHAR(64) NULL", "resource_group_name": "VARCHAR(90) NULL",
                    "state_resource_group": "VARCHAR(90) NULL", "state_container": "VARCHAR(63) NULL",
                    "state_tenant_id": "VARCHAR(64) NULL", "state_subscription_id": "VARCHAR(64) NULL",
                    "state_client_id": "VARCHAR(64) NULL", "gcp_service_account_email": "VARCHAR(320) NULL",
                    "gcp_state_project_id": "VARCHAR(64) NULL", "gcp_state_service_account_email": "VARCHAR(320) NULL",
                }.items():
                    connection.execute(text(f"ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS {name} {ddl}"))
        return

    existing = set(inspect(engine).get_table_names())
    missing = sorted(set(Base.metadata.tables) - existing)
    if missing:
        raise RuntimeError("Provisioning database schema is missing required tables: " + ", ".join(missing))
    if "provisioning_deliveries" not in existing:
        raise RuntimeError("Provisioning schema migration 0003 is required; missing provisioning_deliveries table")
    columns = {column["name"] for column in inspect(engine).get_columns("provisioning_stacks")}
    missing_columns = {"outputs_json", "verified_at"} - columns
    if missing_columns:
        raise RuntimeError("Provisioning schema migration 0002 is required; missing provisioning_stacks columns: " + ", ".join(sorted(missing_columns)))
    job_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_jobs")}
    required_job_columns = {"context_json", "lease_generation", "lease_heartbeat_at"}
    missing_job_columns = sorted(required_job_columns - job_columns)
    if missing_job_columns:
        raise RuntimeError(
            "Provisioning schema migration 0009 is required; missing provisioning_jobs columns: "
            + ", ".join(missing_job_columns)
        )
    job_indexes = {item["name"] for item in inspect(engine).get_indexes("provisioning_jobs")}
    if "uq_provisioning_job_active_stack" not in job_indexes:
        raise RuntimeError("Provisioning schema migration 0009 is required; missing uq_provisioning_job_active_stack")
    target_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_targets")}
    required_target_columns = {"tenant_id", "resource_group_name", "state_resource_group", "state_container", "state_tenant_id", "state_subscription_id", "state_client_id", "gcp_service_account_email", "gcp_state_project_id", "gcp_state_service_account_email"}
    missing_target_columns = sorted(required_target_columns - target_columns)
    if missing_target_columns:
        raise RuntimeError("Provisioning schema migration 0005 is required; missing target columns: " + ", ".join(missing_target_columns))
    audit_columns = {column["name"] for column in inspect(engine).get_columns("provisioning_audit_events")}
    required_audit_columns = {"chain_sequence", "previous_hash", "event_hash"}
    missing_audit_columns = sorted(required_audit_columns - audit_columns)
    if missing_audit_columns or "provisioning_audit_chain_heads" not in existing:
        raise RuntimeError(
            "Provisioning schema migration 0008 is required for v0.19 audit integrity; missing columns/tables: "
            + ", ".join(missing_audit_columns + ([] if "provisioning_audit_chain_heads" in existing else ["provisioning_audit_chain_heads"]))
        )


class GovernancePolicy(Base):
    __tablename__ = "provisioning_governance_policies"
    __table_args__ = (UniqueConstraint("organization_id", name="uq_governance_policy_org"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    policy_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class DriftAssessment(Base):
    __tablename__ = "provisioning_drift_assessments"
    __table_args__ = (
        Index("ix_drift_assessment_org_created", "organization_id", "created_at"),
        Index("ix_drift_assessment_stack_status", "stack_id", "status"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("provisioning_targets.id", ondelete="RESTRICT"), nullable=False)
    stack_id: Mapped[str] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="CASCADE"), nullable=False)
    job_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_jobs.id", ondelete="SET NULL"))
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    drift_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GovernanceFinding(Base):
    __tablename__ = "provisioning_governance_findings"
    __table_args__ = (
        Index("ix_governance_finding_org_status", "organization_id", "status"),
        Index("ix_governance_finding_assessment", "assessment_id"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("provisioning_drift_assessments.id", ondelete="CASCADE"), nullable=False)
    stack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_key: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_address: Mapped[str] = mapped_column(String(512), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(128), nullable=False)
    actions_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    acknowledged_by_sub: Mapped[str | None] = mapped_column(String(255))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class RemediationProposal(Base):
    __tablename__ = "provisioning_remediation_proposals"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_remediation_proposal_org_idempotency"),
        Index("ix_remediation_proposal_org_status", "organization_id", "status"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("provisioning_drift_assessments.id", ondelete="CASCADE"), nullable=False)
    stack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    rationale: Mapped[str] = mapped_column(String(1000), nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(64), nullable=False, default="operator_review_and_replan")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="proposed")
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_by_sub: Mapped[str | None] = mapped_column(String(255))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ComplianceMonitor(Base):
    __tablename__ = "provisioning_compliance_monitors"
    __table_args__ = (
        UniqueConstraint("organization_id", "stack_id", name="uq_compliance_monitor_org_stack"),
        CheckConstraint("interval_minutes >= 15 AND interval_minutes <= 10080", name="ck_compliance_monitor_interval"),
        Index("ix_compliance_monitor_due", "enabled", "next_run_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    stack_id: Mapped[str] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="CASCADE"), nullable=False)
    interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_assessment_id: Mapped[str | None] = mapped_column(String(64))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ComplianceAssessment(Base):
    __tablename__ = "provisioning_compliance_assessments"
    __table_args__ = (
        CheckConstraint("posture_score >= 0 AND posture_score <= 100", name="ck_compliance_assessment_score"),
        Index("ix_compliance_assessment_org_created", "organization_id", "created_at"),
        Index("ix_compliance_assessment_stack_created", "stack_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    target_id: Mapped[str] = mapped_column(ForeignKey("provisioning_targets.id", ondelete="RESTRICT"), nullable=False)
    stack_id: Mapped[str] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="CASCADE"), nullable=False)
    monitor_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_compliance_monitors.id", ondelete="SET NULL"))
    job_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_jobs.id", ondelete="SET NULL"))
    drift_assessment_id: Mapped[str | None] = mapped_column(ForeignKey("provisioning_drift_assessments.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    posture_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    passed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warned_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ComplianceFinding(Base):
    __tablename__ = "provisioning_compliance_findings"
    __table_args__ = (
        Index("ix_compliance_finding_org_status", "organization_id", "status"),
        Index("ix_compliance_finding_assessment", "assessment_id"),
        Index("ix_compliance_finding_stack_rule", "stack_id", "rule_id"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("provisioning_compliance_assessments.id", ondelete="CASCADE"), nullable=False)
    stack_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    summary: Mapped[str] = mapped_column(String(1000), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    acknowledged_by_sub: Mapped[str | None] = mapped_column(String(255))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ProvisioningDelivery(Base):
    __tablename__ = "provisioning_deliveries"
    __table_args__ = (
        UniqueConstraint("organization_id", "idempotency_key", name="uq_provisioning_delivery_org_idempotency"),
        Index("ix_provisioning_delivery_org_stack_created", "organization_id", "stack_id", "created_at"),
        Index("ix_provisioning_delivery_status_updated", "status", "updated_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    stack_id: Mapped[str] = mapped_column(ForeignKey("provisioning_stacks.id", ondelete="CASCADE"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    package_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    status_detail: Mapped[str | None] = mapped_column(String(1000))
    repository_id: Mapped[str | None] = mapped_column(String(32))
    repository_full_name: Mapped[str | None] = mapped_column(String(512))
    branch_name: Mapped[str | None] = mapped_column(String(255))
    pull_request_url: Mapped[str | None] = mapped_column(String(1000))
    commit_sha: Mapped[str | None] = mapped_column(String(64))
    callback_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    callback_token_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    latest_run_id: Mapped[str | None] = mapped_column(String(64))
    latest_run_attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    latest_run_url: Mapped[str | None] = mapped_column(String(1000))
    created_by_sub: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
