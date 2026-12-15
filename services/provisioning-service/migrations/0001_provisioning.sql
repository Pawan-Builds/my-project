BEGIN;

CREATE TABLE IF NOT EXISTS provisioning_targets (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    name VARCHAR(120) NOT NULL,
    provider VARCHAR(16) NOT NULL DEFAULT 'aws',
    account_id VARCHAR(12) NOT NULL,
    region VARCHAR(32) NOT NULL,
    role_arn VARCHAR(512) NOT NULL,
    external_id_ciphertext TEXT NOT NULL,
    state_bucket VARCHAR(63) NOT NULL,
    state_key_prefix VARCHAR(255) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending_authorization',
    config_revision INTEGER NOT NULL DEFAULT 1,
    created_by_sub VARCHAR(255) NOT NULL,
    verified_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_provisioning_target_org_name UNIQUE (organization_id, name),
    CONSTRAINT uq_provisioning_target_org_idempotency UNIQUE (organization_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_provisioning_target_org_status ON provisioning_targets(organization_id, status);
CREATE INDEX IF NOT EXISTS ix_provisioning_targets_organization_id ON provisioning_targets(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_stacks (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    target_id VARCHAR(64) NOT NULL REFERENCES provisioning_targets(id) ON DELETE RESTRICT,
    name VARCHAR(120) NOT NULL,
    template_key VARCHAR(64) NOT NULL,
    template_version VARCHAR(32) NOT NULL,
    inputs_json JSON NOT NULL,
    state_key VARCHAR(512) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    config_hash VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_provisioning_stack_org_name UNIQUE (organization_id, name),
    CONSTRAINT uq_provisioning_stack_org_idempotency UNIQUE (organization_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_provisioning_stack_org_status ON provisioning_stacks(organization_id, status);
CREATE INDEX IF NOT EXISTS ix_provisioning_stacks_organization_id ON provisioning_stacks(organization_id);
CREATE INDEX IF NOT EXISTS ix_provisioning_stacks_target_id ON provisioning_stacks(target_id);

CREATE TABLE IF NOT EXISTS provisioning_plans (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    stack_id VARCHAR(64) NOT NULL REFERENCES provisioning_stacks(id) ON DELETE CASCADE,
    target_id VARCHAR(64) NOT NULL REFERENCES provisioning_targets(id) ON DELETE RESTRICT,
    plan_sha256 VARCHAR(64) NOT NULL,
    binding_hash VARCHAR(64) NOT NULL,
    encrypted_plan TEXT NOT NULL,
    summary_json JSON NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'planned',
    expires_at TIMESTAMPTZ NOT NULL,
    approved_by_sub VARCHAR(255) NULL,
    approved_at TIMESTAMPTZ NULL,
    apply_started_at TIMESTAMPTZ NULL,
    applied_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_provisioning_plan_org_stack_created ON provisioning_plans(organization_id, stack_id, created_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_plan_status_expiry ON provisioning_plans(status, expires_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_plans_organization_id ON provisioning_plans(organization_id);
CREATE INDEX IF NOT EXISTS ix_provisioning_plans_stack_id ON provisioning_plans(stack_id);

CREATE TABLE IF NOT EXISTS provisioning_jobs (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    target_id VARCHAR(64) NULL REFERENCES provisioning_targets(id) ON DELETE SET NULL,
    stack_id VARCHAR(64) NULL REFERENCES provisioning_stacks(id) ON DELETE SET NULL,
    plan_id VARCHAR(64) NULL REFERENCES provisioning_plans(id) ON DELETE SET NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_token_hash VARCHAR(64) NULL,
    lease_expires_at TIMESTAMPTZ NULL,
    error_code VARCHAR(64) NULL,
    error_summary VARCHAR(1000) NULL,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    started_at TIMESTAMPTZ NULL,
    completed_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_provisioning_job_org_idempotency UNIQUE (organization_id, idempotency_key),
    CONSTRAINT uq_provisioning_job_plan UNIQUE (plan_id)
);
CREATE INDEX IF NOT EXISTS ix_provisioning_job_status_created ON provisioning_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_jobs_organization_id ON provisioning_jobs(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_audit_events (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    actor_sub VARCHAR(255) NULL,
    actor_type VARCHAR(24) NOT NULL DEFAULT 'user',
    event_type VARCHAR(64) NOT NULL,
    resource_id VARCHAR(64) NULL,
    summary VARCHAR(1000) NOT NULL,
    details_json JSON NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_provisioning_audit_org_created ON provisioning_audit_events(organization_id, created_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_audit_events_organization_id ON provisioning_audit_events(organization_id);

COMMIT;
