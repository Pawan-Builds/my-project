-- BYOC v0.13.0: tenant-scoped architecture drafts, immutable versions and price snapshots.
CREATE TABLE IF NOT EXISTS architecture_designs (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    project_name VARCHAR(120) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'draft',
    current_version INTEGER NOT NULL DEFAULT 1 CHECK (current_version >= 1),
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_architecture_designs_org_id ON architecture_designs(org_id);
CREATE INDEX IF NOT EXISTS ix_architecture_design_org_updated ON architecture_designs(org_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS architecture_versions (
    id VARCHAR(36) PRIMARY KEY,
    design_id VARCHAR(36) NOT NULL REFERENCES architecture_designs(id) ON DELETE CASCADE,
    org_id VARCHAR(128) NOT NULL,
    version INTEGER NOT NULL CHECK (version >= 1),
    payload JSONB NOT NULL,
    change_note VARCHAR(500) NOT NULL,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_architecture_version_number UNIQUE (design_id, version)
);
CREATE INDEX IF NOT EXISTS ix_architecture_versions_org_id ON architecture_versions(org_id);
CREATE INDEX IF NOT EXISTS ix_architecture_version_org_design ON architecture_versions(org_id, design_id);

CREATE TABLE IF NOT EXISTS pricing_snapshots (
    id VARCHAR(36) PRIMARY KEY,
    provider VARCHAR(16) NOT NULL CHECK (provider IN ('aws', 'azure', 'gcp')),
    region VARCHAR(64) NOT NULL,
    currency VARCHAR(3) NOT NULL,
    source_name VARCHAR(120) NOT NULL,
    source_url VARCHAR(1000) NOT NULL,
    checksum_sha256 VARCHAR(64) NOT NULL,
    effective_at TIMESTAMPTZ NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT uq_pricing_snapshot_source_checksum UNIQUE (provider, region, checksum_sha256)
);
CREATE INDEX IF NOT EXISTS ix_pricing_snapshot_lookup ON pricing_snapshots(provider, region, active, effective_at DESC);

CREATE TABLE IF NOT EXISTS pricing_rates (
    id VARCHAR(36) PRIMARY KEY,
    snapshot_id VARCHAR(36) NOT NULL REFERENCES pricing_snapshots(id) ON DELETE CASCADE,
    service_code VARCHAR(100) NOT NULL,
    unit VARCHAR(40) NOT NULL,
    amount NUMERIC(18, 8) NOT NULL CHECK (amount >= 0),
    CONSTRAINT uq_pricing_rate_service_unit UNIQUE (snapshot_id, service_code, unit)
);
CREATE INDEX IF NOT EXISTS ix_pricing_rate_snapshot_code ON pricing_rates(snapshot_id, service_code);

CREATE UNIQUE INDEX IF NOT EXISTS uq_pricing_snapshot_one_active_region
    ON pricing_snapshots(provider, region) WHERE active IS TRUE;
