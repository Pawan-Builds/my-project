BEGIN;

-- v0.19.0 adds a per-organization append-only hash chain to audit records.
-- Historical v0.18 and earlier rows remain readable with NULL chain metadata.
ALTER TABLE provisioning_audit_events
    ADD COLUMN IF NOT EXISTS chain_sequence BIGINT NULL;
ALTER TABLE provisioning_audit_events
    ADD COLUMN IF NOT EXISTS previous_hash VARCHAR(64) NULL;
ALTER TABLE provisioning_audit_events
    ADD COLUMN IF NOT EXISTS event_hash VARCHAR(64) NULL;

CREATE TABLE IF NOT EXISTS provisioning_audit_chain_heads (
    organization_id VARCHAR(128) PRIMARY KEY,
    last_sequence BIGINT NOT NULL DEFAULT 0 CHECK (last_sequence >= 0),
    last_hash VARCHAR(64) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_audit_org_chain_sequence
    ON provisioning_audit_events (organization_id, chain_sequence)
    WHERE chain_sequence IS NOT NULL;

COMMIT;
