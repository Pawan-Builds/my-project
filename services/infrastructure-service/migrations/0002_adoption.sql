BEGIN;

-- v0.8.0: adoption metadata only. Customer Terraform state, credentials, and
-- saved binary plans remain outside BYOC and in customer-controlled systems.
CREATE TABLE IF NOT EXISTS infrastructure_adoption_bundles (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    connection_id VARCHAR(64) NOT NULL REFERENCES infrastructure_connections(id) ON DELETE RESTRICT,
    provider VARCHAR(24) NOT NULL,
    account_id VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'bundle_ready',
    state_backend_mode VARCHAR(24) NOT NULL,
    state_backend_json JSON NOT NULL DEFAULT '{}',
    files_json JSON NOT NULL DEFAULT '{}',
    manifest_json JSON NOT NULL DEFAULT '{}',
    bundle_sha256 VARCHAR(64) NOT NULL,
    request_fingerprint VARCHAR(64) NOT NULL,
    idempotency_key_hash VARCHAR(64) NOT NULL,
    created_by_sub VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    imported_report_json JSON NULL,
    imported_reported_at TIMESTAMPTZ NULL,
    CONSTRAINT uq_infra_adoption_org_idempotency UNIQUE (organization_id, idempotency_key_hash)
);

CREATE INDEX IF NOT EXISTS ix_infrastructure_adoption_bundles_organization_id
    ON infrastructure_adoption_bundles (organization_id);
CREATE INDEX IF NOT EXISTS ix_infra_adoption_bundle_org_created
    ON infrastructure_adoption_bundles (organization_id, created_at);
CREATE INDEX IF NOT EXISTS ix_infrastructure_adoption_bundles_connection_id
    ON infrastructure_adoption_bundles (connection_id);

CREATE TABLE IF NOT EXISTS infrastructure_adoption_resources (
    id VARCHAR(64) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    bundle_id VARCHAR(64) NOT NULL REFERENCES infrastructure_adoption_bundles(id) ON DELETE CASCADE,
    inventory_resource_id VARCHAR(64) NOT NULL REFERENCES infrastructure_inventory(id) ON DELETE RESTRICT,
    provider VARCHAR(24) NOT NULL,
    resource_type VARCHAR(160) NOT NULL,
    resource_id VARCHAR(1024) NOT NULL,
    terraform_type VARCHAR(128) NOT NULL,
    terraform_address VARCHAR(255) NOT NULL,
    import_id VARCHAR(1024) NOT NULL,
    region VARCHAR(128) NOT NULL,
    status VARCHAR(40) NOT NULL DEFAULT 'bundle_ready',
    baseline_fingerprint VARCHAR(64) NULL,
    observed_fingerprint VARCHAR(64) NULL,
    change_status VARCHAR(40) NOT NULL DEFAULT 'not_reported',
    last_observed_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT uq_infra_adoption_org_inventory_resource UNIQUE (organization_id, inventory_resource_id)
);

CREATE INDEX IF NOT EXISTS ix_infrastructure_adoption_resources_organization_id
    ON infrastructure_adoption_resources (organization_id);
CREATE INDEX IF NOT EXISTS ix_infra_adoption_resource_org_status
    ON infrastructure_adoption_resources (organization_id, status);
CREATE INDEX IF NOT EXISTS ix_infrastructure_adoption_resources_bundle_id
    ON infrastructure_adoption_resources (bundle_id);
CREATE INDEX IF NOT EXISTS ix_infrastructure_adoption_resources_inventory_resource_id
    ON infrastructure_adoption_resources (inventory_resource_id);

CREATE TABLE IF NOT EXISTS infrastructure_schema_migrations (
    version VARCHAR(64) PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO infrastructure_schema_migrations (version)
VALUES ('0002_adoption')
ON CONFLICT (version) DO NOTHING;

COMMIT;
