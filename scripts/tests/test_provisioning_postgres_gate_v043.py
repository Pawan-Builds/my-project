from __future__ import annotations

import pytest
from sqlalchemy.engine import make_url

from scripts.run_provisioning_postgres_gate_v043 import (
    GateError,
    build_database_url,
    migration_paths,
    new_database_name,
    parse_published_port,
    _drop_database,
    _run_postgres_pytest,
)


def test_temporary_database_name_is_unique_and_identifier_safe():
    first = new_database_name("a" * 20)
    second = new_database_name("b" * 20)
    assert first == "byoc_prov_test_aaaaaaaaaaaaaaaaaaaa"
    assert first != second
    assert len(first) <= 63
    with pytest.raises(ValueError):
        new_database_name("unsafe;drop database")


def test_port_parser_accepts_ipv4_ipv6_and_rejects_ambiguous_output():
    assert parse_published_port("0.0.0.0:5432\n") == 5432
    assert parse_published_port("[::]:55432\n") == 55432
    with pytest.raises(GateError):
        parse_published_port("postgres is not published")
    with pytest.raises(GateError):
        parse_published_port("127.0.0.1:70000")


def test_database_url_encodes_credentials_without_losing_components():
    url = make_url(build_database_url(
        username="byoc-user",
        password="contains:@/special%chars",
        port=55432,
        database="byoc_prov_test_0123456789abcdef0123",
    ))
    assert url.drivername == "postgresql+psycopg"
    assert url.username == "byoc-user"
    assert url.password == "contains:@/special%chars"
    assert url.host == "127.0.0.1"
    assert url.port == 55432
    assert url.database == "byoc_prov_test_0123456789abcdef0123"


def test_all_ordered_provisioning_migrations_are_present():
    paths = migration_paths()
    names = [path.name for path in paths]
    assert names == sorted(names)
    assert names[0].startswith("0001_")
    assert names[-1].startswith("0009_")
    assert len(names) == 9


def test_cleanup_refuses_non_generated_database_names():
    with pytest.raises(GateError, match="outside the generated disposable-test pattern"):
        _drop_database("provisioning")


def test_release_gate_rejects_sqlite_even_if_explicitly_configured():
    with pytest.raises(GateError, match="must use a PostgreSQL driver"):
        _run_postgres_pytest("sqlite:///not-a-postgres-release-database.db")


def test_migration_max_selects_only_requested_contiguous_chain(monkeypatch):
    monkeypatch.setenv("BYOC_PROVISIONING_MIGRATION_MAX", "10")
    names = [path.name for path in migration_paths()]
    assert len(names) == 10
    assert names[0].startswith("0001_")
    assert names[-1] == "0010_cost_impact_review.sql"
    monkeypatch.setenv("BYOC_PROVISIONING_MIGRATION_MAX", "9")
    assert len(migration_paths()) == 9
    monkeypatch.setenv("BYOC_PROVISIONING_MIGRATION_MAX", "not-a-number")
    with pytest.raises(GateError, match="positive integer"):
        migration_paths()
