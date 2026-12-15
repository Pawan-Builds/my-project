-- v0.12.0 application-delivery artifact metadata and PR cleanup outbox. Additive only.
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS sbom_sha256 VARCHAR(64);
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS sbom_cyclonedx_json TEXT;
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS build_provenance_json JSONB;

CREATE TABLE IF NOT EXISTS pipeline_preview_event_outbox (
    delivery_id VARCHAR(128) PRIMARY KEY,
    organization_id VARCHAR(128) NOT NULL,
    payload_json JSONB NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at TIMESTAMPTZ NOT NULL,
    claimed_until TIMESTAMPTZ NULL,
    delivered_at TIMESTAMPTZ NULL,
    last_error VARCHAR(500) NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_pipeline_preview_outbox_status_available
  ON pipeline_preview_event_outbox(status, available_at);
