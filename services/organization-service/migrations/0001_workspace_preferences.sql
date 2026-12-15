-- BYOC v0.21.0: persist the user's default workspace by immutable OIDC subject.
-- Additive and safe to re-run. Never derive organization membership from email.
CREATE TABLE IF NOT EXISTS user_workspace_preferences (
    user_sub VARCHAR(255) PRIMARY KEY,
    organization_id VARCHAR(64) NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_user_workspace_preferences_organization_id
    ON user_workspace_preferences (organization_id);

-- New workspaces default to Free; existing promised trial/paid rows are not changed.
ALTER TABLE organizations ALTER COLUMN plan_name SET DEFAULT 'Free';
