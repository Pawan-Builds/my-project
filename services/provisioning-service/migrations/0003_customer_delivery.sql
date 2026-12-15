BEGIN;

CREATE TABLE IF NOT EXISTS provisioning_deliveries (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    stack_id VARCHAR(64) NOT NULL REFERENCES provisioning_stacks(id) ON DELETE CASCADE,
    mode VARCHAR(24) NOT NULL CHECK (mode IN ('source_export', 'github_pr')),
    idempotency_key VARCHAR(128) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    package_sha256 VARCHAR(64) NOT NULL,
    status VARCHAR(32) NOT NULL,
    status_detail VARCHAR(1000) NULL,
    repository_id VARCHAR(32) NULL,
    repository_full_name VARCHAR(512) NULL,
    branch_name VARCHAR(255) NULL,
    pull_request_url VARCHAR(1000) NULL,
    commit_sha VARCHAR(64) NULL,
    callback_token_hash VARCHAR(64) NOT NULL,
    callback_token_ciphertext TEXT NOT NULL,
    latest_run_id VARCHAR(64) NULL,
    latest_run_attempt INTEGER NOT NULL DEFAULT 0,
    latest_run_url VARCHAR(1000) NULL,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_provisioning_delivery_org_idempotency UNIQUE (organization_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS ix_provisioning_delivery_org_stack_created
    ON provisioning_deliveries (organization_id, stack_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_provisioning_delivery_status_updated
    ON provisioning_deliveries (status, updated_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_deliveries_organization_id
    ON provisioning_deliveries (organization_id);
CREATE INDEX IF NOT EXISTS ix_provisioning_deliveries_stack_id
    ON provisioning_deliveries (stack_id);

COMMIT;
