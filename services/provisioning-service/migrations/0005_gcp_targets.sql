BEGIN;

-- Additive GCP target metadata. Existing AWS/Azure target rows remain unchanged.
ALTER TABLE provisioning_targets ALTER COLUMN state_bucket TYPE VARCHAR(222);
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS gcp_service_account_email VARCHAR(320) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS gcp_state_project_id VARCHAR(64) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS gcp_state_service_account_email VARCHAR(320) NULL;

CREATE INDEX IF NOT EXISTS ix_provisioning_targets_gcp_project
    ON provisioning_targets(provider, account_id) WHERE provider = 'gcp';

COMMIT;
