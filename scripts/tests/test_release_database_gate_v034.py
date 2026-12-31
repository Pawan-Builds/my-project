import pytest
from scripts.verify_release_databases_v034 import SERVICES, load_schema_contract


def test_schema_contracts_include_all_persistent_platform_services():
    assert set(SERVICES) == {
        "organizations", "entitlements", "architecture_advisor", "github_integrations",
        "infrastructure", "pipelines", "deployments", "provisioning",
    }
    for name, path in SERVICES.items():
        contract = load_schema_contract(name, path)
        assert contract, name
        assert all(columns for columns in contract.values()), name


def test_temporary_migration_database_names_are_unique_and_safe():
    from scripts.run_postgres_release_migrations_v034 import _make_database_name
    first = _make_database_name("architecture_advisor", "a" * 32)
    second = _make_database_name("architecture_advisor", "b" * 32)
    assert first.startswith("byoc_v034_")
    assert len(first) <= 63
    assert first != second
    assert all(character.islower() or character.isdigit() or character == "_" for character in first)


def test_postgres_migration_gate_requires_disposable_instance_and_exact_confirmation():
    from scripts.run_postgres_release_migrations_v034 import MigrationAcceptanceError, run_acceptance

    url = "postgresql+psycopg://byoc_test:secret@127.0.0.1:5432/byoc_test"
    with pytest.raises(MigrationAcceptanceError, match="disposable"):
        run_acceptance(url, confirm_host="127.0.0.1", confirm_database="byoc_test", disposable_confirmed=False)
    with pytest.raises(MigrationAcceptanceError, match="Confirmation host"):
        run_acceptance(url, confirm_host="production-db.internal", confirm_database="byoc_test", disposable_confirmed=True)
    with pytest.raises(MigrationAcceptanceError, match="Confirmation database"):
        run_acceptance(url, confirm_host="127.0.0.1", confirm_database="postgres", disposable_confirmed=True)
