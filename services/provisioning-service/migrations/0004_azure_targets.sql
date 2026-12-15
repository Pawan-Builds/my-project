BEGIN;

-- Additive Azure target metadata. Existing AWS target values and Terraform state remain unchanged.
ALTER TABLE provisioning_targets ALTER COLUMN account_id TYPE VARCHAR(64);
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS tenant_id VARCHAR(64) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS resource_group_name VARCHAR(90) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS state_resource_group VARCHAR(90) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS state_container VARCHAR(63) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS state_tenant_id VARCHAR(64) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS state_subscription_id VARCHAR(64) NULL;
ALTER TABLE provisioning_targets ADD COLUMN IF NOT EXISTS state_client_id VARCHAR(64) NULL;

CREATE INDEX IF NOT EXISTS ix_provisioning_targets_provider_scope
    ON provisioning_targets(provider, account_id);

COMMIT;
