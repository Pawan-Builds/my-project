-- Upgrade an existing local github_integrations database for Setup URL + OAuth PKCE.
-- Safe to run more than once. Run against the github_integrations database.
ALTER TABLE IF EXISTS github_install_states
    ADD COLUMN IF NOT EXISTS installation_id VARCHAR(32);

ALTER TABLE IF EXISTS github_install_states
    ADD COLUMN IF NOT EXISTS code_verifier_ciphertext TEXT;
