BEGIN;

ALTER TABLE provisioning_stacks
    ADD COLUMN IF NOT EXISTS outputs_json JSON NOT NULL DEFAULT '{}'::json;

ALTER TABLE provisioning_stacks
    ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ NULL;

COMMIT;
