BEGIN;

CREATE TABLE IF NOT EXISTS provisioning_plan_cost_reviews (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    plan_id VARCHAR(64) NOT NULL REFERENCES provisioning_plans(id) ON DELETE CASCADE,
    reviewer_sub VARCHAR(255) NOT NULL,
    plan_sha256 VARCHAR(64) NOT NULL,
    binding_hash VARCHAR(64) NOT NULL,
    provider VARCHAR(16) NOT NULL CHECK (provider IN ('aws', 'azure', 'gcp')),
    currency VARCHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    monthly_cost_delta NUMERIC(18,4) NOT NULL CHECK (monthly_cost_delta > 0),
    rationale VARCHAR(500) NOT NULL,
    impact_status VARCHAR(32) NOT NULL CHECK (impact_status IN ('within_budget', 'over_budget', 'no_budget_configured')),
    budget_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    request_fingerprint VARCHAR(64) NOT NULL,
    review_sha256 VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_provisioning_cost_review_org_plan UNIQUE (organization_id, plan_id)
);

CREATE INDEX IF NOT EXISTS ix_provisioning_cost_review_org_created
    ON provisioning_plan_cost_reviews (organization_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_provisioning_cost_review_plan_sha
    ON provisioning_plan_cost_reviews (plan_id, plan_sha256);

COMMIT;
