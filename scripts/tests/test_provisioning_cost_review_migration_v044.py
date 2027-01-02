from pathlib import Path

from scripts.validate_provisioning_migration_v044 import MIGRATION, REQUIRED, main


def test_cost_review_migration_has_security_and_integrity_constraints():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert all(requirement in sql for requirement in REQUIRED)
    assert "ON DELETE CASCADE" in sql
    assert "UNIQUE (organization_id, plan_id)" in sql
    assert "review_sha256" in sql


def test_cost_review_migration_is_non_destructive_and_transactional():
    sql = MIGRATION.read_text(encoding="utf-8").upper()
    assert "BEGIN;" in sql and "COMMIT;" in sql
    assert "DROP TABLE" not in sql
    assert "DROP COLUMN" not in sql
    assert "TRUNCATE" not in sql


def test_validator_passes():
    assert main() == 0


def test_persistent_migration_runner_requires_explicit_postgres_target_and_verifies_schema():
    from pathlib import Path

    script = Path(__file__).resolve().parents[1] / "migrate_provisioning_cost_review_v044.sh"
    source = script.read_text(encoding="utf-8")
    assert "BYOC_PROVISIONING_MIGRATION_DATABASE_URL" in source
    assert "to_regclass('public.provisioning_plans')" in source
    assert "psql \"$BYOC_PROVISIONING_MIGRATION_DATABASE_URL\"" in source
    assert "information_schema.columns" in source
    assert "DROP DATABASE" not in source.upper()
    assert "dropdb" not in source.lower()
