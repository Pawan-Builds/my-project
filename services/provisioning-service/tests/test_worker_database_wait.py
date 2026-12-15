from __future__ import annotations

import pytest

from app.worker import wait_for_database


class _Connection:
    def __init__(self, owner):
        self.owner = owner

    def __enter__(self):
        self.owner.entered += 1
        if self.owner.entered <= self.owner.failures:
            raise OSError("temporary DNS resolution failure")
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, _statement):
        return 1


class _Engine:
    def __init__(self, failures=0):
        self.failures = failures
        self.entered = 0

    def connect(self):
        return _Connection(self)


def test_worker_database_wait_retries_transient_dns_failure():
    engine = _Engine(failures=2)
    sleeps = []
    wait_for_database(engine, attempts=3, initial_delay_seconds=0.1, max_delay_seconds=1, sleep=sleeps.append)
    assert engine.entered == 3
    assert sleeps == [0.1, 0.2]


def test_worker_database_wait_fails_with_actionable_message_after_attempts():
    engine = _Engine(failures=5)
    with pytest.raises(RuntimeError, match="provisioning-postgres DNS alias"):
        wait_for_database(engine, attempts=2, initial_delay_seconds=0.1, sleep=lambda _: None)


def test_development_schema_bootstrap_adds_v010_columns_to_existing_v09_sqlite(tmp_path, monkeypatch):
    from sqlalchemy import inspect, text
    from app.db import apply_migrations, build_engine

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("PROVISIONING_AUTO_CREATE_SCHEMA", "true")
    engine = build_engine(f"sqlite:///{tmp_path / 'legacy-v09.db'}")
    try:
        # Simulate the provisioning_stacks table that already exists from v0.9.
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE provisioning_stacks (id VARCHAR(64) PRIMARY KEY)"))
        apply_migrations(engine)
        columns = {column["name"] for column in inspect(engine).get_columns("provisioning_stacks")}
        assert {"outputs_json", "verified_at"}.issubset(columns)
    finally:
        engine.dispose()
