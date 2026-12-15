-- v0.12.0: deployment rollback linkage and pull-request preview lifecycle.
-- Additive only. Does not drop or rewrite customer deployments.
ALTER TABLE deployments
  ADD COLUMN IF NOT EXISTS rollback_of_deployment_id VARCHAR(64),
  ADD COLUMN IF NOT EXISTS rollback_to_deployment_id VARCHAR(64),
  ADD COLUMN IF NOT EXISTS is_preview BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS pull_request_number INTEGER;

CREATE INDEX IF NOT EXISTS ix_deployments_rollback_of
  ON deployments (rollback_of_deployment_id);
CREATE INDEX IF NOT EXISTS ix_deployments_rollback_to
  ON deployments (rollback_to_deployment_id);
CREATE INDEX IF NOT EXISTS ix_deployments_pull_request
  ON deployments (pull_request_number);

CREATE TABLE IF NOT EXISTS preview_environments (
  id VARCHAR(64) PRIMARY KEY,
  organization_id VARCHAR(128) NOT NULL,
  target_id VARCHAR(64) NOT NULL REFERENCES deployment_targets(id) ON DELETE CASCADE,
  deployment_id VARCHAR(64) NOT NULL REFERENCES deployments(id) ON DELETE CASCADE,
  repository_id VARCHAR(32) NOT NULL,
  pull_request_number INTEGER NOT NULL,
  preview_key VARCHAR(255) NOT NULL,
  status VARCHAR(32) NOT NULL DEFAULT 'pending',
  expires_at TIMESTAMPTZ NOT NULL,
  preview_ttl_hours INTEGER NOT NULL DEFAULT 24,
  cleanup_requested_at TIMESTAMPTZ NULL,
  lease_token_hash VARCHAR(64) NULL,
  lease_expires_at TIMESTAMPTZ NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error VARCHAR(1000) NULL,
  created_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL,
  cleaned_at TIMESTAMPTZ NULL,
  CONSTRAINT uq_preview_target_repo_pr UNIQUE (target_id, repository_id, pull_request_number)
);
CREATE INDEX IF NOT EXISTS ix_preview_org_status_expiry
  ON preview_environments (organization_id, status, expires_at);
CREATE INDEX IF NOT EXISTS ix_preview_cleanup_lease
  ON preview_environments (status, lease_expires_at);
CREATE INDEX IF NOT EXISTS ix_preview_target_id
  ON preview_environments (target_id);
CREATE INDEX IF NOT EXISTS ix_preview_deployment_id
  ON preview_environments (deployment_id);

ALTER TABLE preview_environments ADD COLUMN IF NOT EXISTS preview_ttl_hours INTEGER NOT NULL DEFAULT 24;
