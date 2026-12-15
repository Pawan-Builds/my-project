BEGIN;

ALTER TABLE provisioning_jobs
    ADD COLUMN IF NOT EXISTS context_json JSON NOT NULL DEFAULT '{}'::json;

CREATE TABLE IF NOT EXISTS provisioning_governance_policies (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL UNIQUE,
    version INTEGER NOT NULL DEFAULT 1,
    policy_json JSON NOT NULL DEFAULT '{}'::json,
    updated_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_provisioning_governance_policies_organization_id
    ON provisioning_governance_policies(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_drift_assessments (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    target_id VARCHAR(64) NOT NULL REFERENCES provisioning_targets(id) ON DELETE RESTRICT,
    stack_id VARCHAR(64) NOT NULL REFERENCES provisioning_stacks(id) ON DELETE CASCADE,
    job_id VARCHAR(64) NULL REFERENCES provisioning_jobs(id) ON DELETE SET NULL,
    provider VARCHAR(16) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    risk_level VARCHAR(16) NOT NULL DEFAULT 'none',
    drift_count INTEGER NOT NULL DEFAULT 0,
    summary_json JSON NOT NULL DEFAULT '{}'::json,
    policy_version INTEGER NOT NULL DEFAULT 1,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NULL
);
CREATE INDEX IF NOT EXISTS ix_drift_assessment_org_created
    ON provisioning_drift_assessments(organization_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_drift_assessment_stack_status
    ON provisioning_drift_assessments(stack_id, status);
CREATE INDEX IF NOT EXISTS ix_provisioning_drift_assessments_organization_id
    ON provisioning_drift_assessments(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_governance_findings (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    assessment_id VARCHAR(64) NOT NULL REFERENCES provisioning_drift_assessments(id) ON DELETE CASCADE,
    stack_id VARCHAR(64) NOT NULL,
    policy_key VARCHAR(80) NOT NULL,
    severity VARCHAR(16) NOT NULL,
    resource_address VARCHAR(512) NOT NULL,
    resource_type VARCHAR(128) NOT NULL,
    actions_json JSON NOT NULL DEFAULT '[]'::json,
    summary VARCHAR(1000) NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'open',
    acknowledged_by_sub VARCHAR(255) NULL,
    acknowledged_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_governance_finding_org_status
    ON provisioning_governance_findings(organization_id, status);
CREATE INDEX IF NOT EXISTS ix_governance_finding_assessment
    ON provisioning_governance_findings(assessment_id);
CREATE INDEX IF NOT EXISTS ix_provisioning_governance_findings_organization_id
    ON provisioning_governance_findings(organization_id);

CREATE TABLE IF NOT EXISTS provisioning_remediation_proposals (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    assessment_id VARCHAR(64) NOT NULL REFERENCES provisioning_drift_assessments(id) ON DELETE CASCADE,
    stack_id VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    rationale VARCHAR(1000) NOT NULL,
    proposed_action VARCHAR(64) NOT NULL DEFAULT 'operator_review_and_replan',
    status VARCHAR(24) NOT NULL DEFAULT 'proposed',
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    closed_by_sub VARCHAR(255) NULL,
    closed_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_remediation_proposal_org_idempotency UNIQUE (organization_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS ix_remediation_proposal_org_status
    ON provisioning_remediation_proposals(organization_id, status);
CREATE INDEX IF NOT EXISTS ix_provisioning_remediation_proposals_organization_id
    ON provisioning_remediation_proposals(organization_id);

COMMIT;
