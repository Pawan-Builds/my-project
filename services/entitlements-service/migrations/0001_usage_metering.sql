-- BYOC v0.20.0: append-only usage ledger for the entitlements database.
-- Safe to re-run. Does not alter existing organization entitlement rows.
CREATE TABLE IF NOT EXISTS usage_events (
    id VARCHAR(36) PRIMARY KEY,
    org_id VARCHAR(128) NOT NULL,
    meter_name VARCHAR(64) NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL CHECK (quantity > 0),
    unit VARCHAR(24) NOT NULL,
    source VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) NOT NULL,
    payload_sha256 VARCHAR(64) NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL,
    metadata JSON NOT NULL DEFAULT '{}'::json,
    CONSTRAINT uq_usage_events_org_source_idem UNIQUE (org_id, source, idempotency_key),
    CONSTRAINT ck_usage_events_meter_name CHECK (meter_name IN (
        'api_requests', 'deployments', 'resource_scans', 'compute_minutes', 'storage_gb_hours'
    ))
);

CREATE INDEX IF NOT EXISTS ix_usage_events_org_period
    ON usage_events (org_id, occurred_at);
CREATE INDEX IF NOT EXISTS ix_usage_events_org_meter_period
    ON usage_events (org_id, meter_name, occurred_at);

COMMENT ON TABLE usage_events IS
    'Append-only, idempotent BYOC usage ledger. Corrections are new events; rows are not updated or deleted by the service.';

-- Prevent application and ordinary SQL sessions from mutating recorded meter facts.
CREATE OR REPLACE FUNCTION byoc_reject_usage_event_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'usage_events is append-only; historical usage events cannot be modified or deleted';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_usage_events_immutable ON usage_events;
CREATE TRIGGER trg_usage_events_immutable
    BEFORE UPDATE OR DELETE ON usage_events
    FOR EACH ROW EXECUTE FUNCTION byoc_reject_usage_event_mutation();
