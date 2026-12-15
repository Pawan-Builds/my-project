-- Applied idempotently by app.db.apply_migrations for existing PostgreSQL databases.
ALTER TABLE pipeline_configs ADD COLUMN IF NOT EXISTS test_target VARCHAR(64);
