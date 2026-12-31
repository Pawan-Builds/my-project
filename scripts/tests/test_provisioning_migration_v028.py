from __future__ import annotations

from scripts.validate_provisioning_migration_v028 import MIGRATION, validate_migration


def test_provisioning_migration_v028_contains_all_execution_safety_contracts():
    assert validate_migration(MIGRATION.read_text(encoding="utf-8")) == []


def test_migration_validator_rejects_missing_partial_unique_index():
    sql = MIGRATION.read_text(encoding="utf-8").replace("CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_job_active_stack", "CREATE INDEX uq_missing")
    assert "missing unique active-stack index" in validate_migration(sql)


def test_migration_validator_rejects_destructive_ddl():
    sql = MIGRATION.read_text(encoding="utf-8") + "\nDROP TABLE provisioning_jobs;\n"
    assert any("destructive DDL" in item for item in validate_migration(sql))


def test_migration_validator_rejects_non_unique_or_wrong_stack_index():
    sql = MIGRATION.read_text(encoding="utf-8").replace(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_provisioning_job_active_stack",
        "CREATE INDEX IF NOT EXISTS uq_provisioning_job_active_stack",
    )
    assert "missing unique active-stack index" in validate_migration(sql)


def test_migration_validator_requires_old_worker_drain_guard():
    sql = MIGRATION.read_text(encoding="utf-8").replace(
        "WHERE status = 'running'", "WHERE status = 'queued'", 1,
    )
    assert "missing old-worker drain guard" in validate_migration(sql)
