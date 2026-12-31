-- v0.32.0: immutable, tenant-scoped evidence for post-lease target reconciliation.
CREATE TABLE IF NOT EXISTS deployment_reconciliation_evidence (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    deployment_id VARCHAR(64) NOT NULL REFERENCES deployments(id) ON DELETE CASCADE,
    target_id VARCHAR(64) NOT NULL,
    agent_id VARCHAR(64) NOT NULL,
    agent_version VARCHAR(64),
    attempt INTEGER NOT NULL,
    runtime_state VARCHAR(24) NOT NULL,
    observed_image_ref VARCHAR(1200),
    observed_image_digest VARCHAR(255),
    desired_image_digest VARCHAR(255) NOT NULL,
    summary_json JSON NOT NULL DEFAULT '{}'::json,
    report_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_deployment_reconcile_attempt UNIQUE (deployment_id, attempt)
);
CREATE INDEX IF NOT EXISTS ix_deployment_reconcile_org_created
    ON deployment_reconciliation_evidence (organization_id, created_at);
CREATE INDEX IF NOT EXISTS ix_deployment_reconcile_deployment_created
    ON deployment_reconciliation_evidence (deployment_id, created_at);
CREATE INDEX IF NOT EXISTS ix_deployment_reconciliation_target
    ON deployment_reconciliation_evidence (target_id);
