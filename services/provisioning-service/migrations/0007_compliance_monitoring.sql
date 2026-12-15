BEGIN;

CREATE TABLE IF NOT EXISTS provisioning_compliance_monitors (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    stack_id VARCHAR(64) NOT NULL REFERENCES provisioning_stacks(id) ON DELETE CASCADE,
    interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (interval_minutes BETWEEN 15 AND 10080),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    next_run_at TIMESTAMPTZ NULL,
    last_run_at TIMESTAMPTZ NULL,
    last_assessment_id VARCHAR(64) NULL,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_compliance_monitor_org_stack UNIQUE (organization_id, stack_id)
);
CREATE INDEX IF NOT EXISTS ix_compliance_monitor_due
    ON provisioning_compliance_monitors(enabled, next_run_at);
CREATE INDEX IF NOT EXISTS ix_provisioning_compliance_monitors_organization_id
    ON provisioning_compliance_monitors(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_compliance_assessments (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    target_id VARCHAR(64) NOT NULL REFERENCES provisioning_targets(id) ON DELETE RESTRICT,
    stack_id VARCHAR(64) NOT NULL REFERENCES provisioning_stacks(id) ON DELETE CASCADE,
    monitor_id VARCHAR(64) NULL REFERENCES provisioning_compliance_monitors(id) ON DELETE SET NULL,
    job_id VARCHAR(64) NULL REFERENCES provisioning_jobs(id) ON DELETE SET NULL,
    drift_assessment_id VARCHAR(64) NULL REFERENCES provisioning_drift_assessments(id) ON DELETE SET NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    posture_score INTEGER NOT NULL DEFAULT 0 CHECK (posture_score BETWEEN 0 AND 100),
    risk_level VARCHAR(16) NOT NULL DEFAULT 'unknown',
    passed_count INTEGER NOT NULL DEFAULT 0,
    warned_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    summary_json JSON NOT NULL DEFAULT '{}'::json,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS ix_compliance_assessment_org_created
    ON provisioning_compliance_assessments(organization_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_compliance_assessment_stack_created
    ON provisioning_compliance_assessments(stack_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_provisioning_compliance_assessments_organization_id
    ON provisioning_compliance_assessments(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_compliance_findings (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    assessment_id VARCHAR(64) NOT NULL REFERENCES provisioning_compliance_assessments(id) ON DELETE CASCADE,
    stack_id VARCHAR(64) NOT NULL,
    rule_id VARCHAR(80) NOT NULL,
    category VARCHAR(48) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    summary VARCHAR(1000) NOT NULL,
    evidence_json JSON NOT NULL DEFAULT '{}'::json,
    status VARCHAR(24) NOT NULL DEFAULT 'open',
    acknowledged_by_sub VARCHAR(255) NULL,
    acknowledged_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_compliance_finding_org_status
    ON provisioning_compliance_findings(organization_id, status);
CREATE INDEX IF NOT EXISTS ix_compliance_finding_assessment
    ON provisioning_compliance_findings(assessment_id);
CREATE INDEX IF NOT EXISTS ix_compliance_finding_stack_rule
    ON provisioning_compliance_findings(stack_id, rule_id);
CREATE INDEX IF NOT EXISTS ix_provisioning_compliance_findings_organization_id
    ON provisioning_compliance_findings(organization_id);

COMMIT;
