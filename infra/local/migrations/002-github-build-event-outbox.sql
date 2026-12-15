-- Additive migration for the durable GitHub-to-pipeline event outbox.
-- Run against the github_integrations database. Safe to apply repeatedly.
CREATE TABLE IF NOT EXISTS github_build_event_outbox (
    delivery_id VARCHAR(128) PRIMARY KEY
        REFERENCES github_webhook_deliveries(delivery_id) ON DELETE CASCADE,
    payload_json JSON NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TIMESTAMPTZ NOT NULL,
    claimed_until TIMESTAMPTZ NULL,
    delivered_at TIMESTAMPTZ NULL,
    last_error VARCHAR(500) NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_github_build_outbox_ready
    ON github_build_event_outbox (status, available_at, created_at);

CREATE INDEX IF NOT EXISTS ix_github_build_outbox_claim
    ON github_build_event_outbox (status, claimed_until);
