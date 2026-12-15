-- BYOC v0.14.0: FinOps budgets, daily actual spend, alerts and audit trail.
-- Additive only. Existing architecture and pricing records are preserved.

CREATE TABLE IF NOT EXISTS finops_budgets (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    name VARCHAR(120) NOT NULL,
    provider VARCHAR(16) NOT NULL CHECK (provider IN ('aws', 'azure', 'gcp')),
    account_id VARCHAR(128),
    region VARCHAR(64),
    currency VARCHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    monthly_limit NUMERIC(18,4) NOT NULL CHECK (monthly_limit > 0),
    thresholds_pct JSONB NOT NULL DEFAULT '[50, 80, 100]'::jsonb,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_finops_budget_org_name UNIQUE (org_id, name)
);
CREATE INDEX IF NOT EXISTS ix_finops_budget_org_active ON finops_budgets(org_id, active);

CREATE TABLE IF NOT EXISTS finops_spend_observations (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    provider VARCHAR(16) NOT NULL CHECK (provider IN ('aws', 'azure', 'gcp')),
    account_id VARCHAR(128) NOT NULL,
    region VARCHAR(64) NOT NULL DEFAULT 'all',
    observed_on DATE NOT NULL,
    currency VARCHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    total_amount NUMERIC(18,4) NOT NULL,
    source_name VARCHAR(120) NOT NULL,
    source_reference VARCHAR(1000),
    checksum_sha256 VARCHAR(64) NOT NULL,
    imported_by_sub VARCHAR(255) NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_finops_spend_org_scope_day UNIQUE (org_id, provider, account_id, region, observed_on)
);
CREATE INDEX IF NOT EXISTS ix_finops_spend_org_date ON finops_spend_observations(org_id, observed_on);
CREATE INDEX IF NOT EXISTS ix_finops_spend_org_provider_date ON finops_spend_observations(org_id, provider, observed_on);

CREATE TABLE IF NOT EXISTS finops_spend_line_items (
    id VARCHAR(36) PRIMARY KEY,
    observation_id VARCHAR(36) NOT NULL REFERENCES finops_spend_observations(id) ON DELETE CASCADE,
    service_code VARCHAR(120) NOT NULL,
    amount NUMERIC(18,4) NOT NULL,
    usage_quantity NUMERIC(20,6),
    usage_unit VARCHAR(64),
    tags_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_finops_spend_line_observation_service UNIQUE (observation_id, service_code)
);
CREATE INDEX IF NOT EXISTS ix_finops_spend_line_observation ON finops_spend_line_items(observation_id);

CREATE TABLE IF NOT EXISTS finops_signals (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    signal_type VARCHAR(40) NOT NULL,
    severity VARCHAR(16) NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    title VARCHAR(160) NOT NULL,
    summary VARCHAR(1000) NOT NULL,
    fingerprint VARCHAR(255) NOT NULL,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(24) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    acknowledged_at TIMESTAMPTZ,
    acknowledged_by_sub VARCHAR(255),
    CONSTRAINT uq_finops_signal_org_fingerprint UNIQUE (org_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS ix_finops_signal_org_status_created ON finops_signals(org_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS finops_audit_events (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    actor_sub VARCHAR(255) NOT NULL,
    event_type VARCHAR(64) NOT NULL,
    resource_id VARCHAR(36),
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_finops_audit_org_created ON finops_audit_events(org_id, created_at DESC);
