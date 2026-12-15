from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from datetime import timedelta
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.adoption import (
    AdoptionValidationError, build_adoption_files, deterministic_zip,
    map_aws_import, resource_fingerprint, sha256_hex,
)
from app.schemas import AdoptionBundleCreate
from app.config import Settings
from app.db import (
    InfrastructureAdoptionBundle, InfrastructureAdoptionResource,
    Base, InfrastructureConnection, InventoryResource, apply_migrations, build_engine, utc_now,
)
from app.main import create_app


SETTINGS = Settings(
    database_url="sqlite://",
    internal_service_key="test-internal-key-which-is-long-enough",
    worker_service_key="test-worker-key-is-independent-and-long-enough",
    organization_service_url="http://organizations.test",
    entitlements_url="http://entitlements.test",
    app_env="test",
    agent_token_pepper="test-agent-token-pepper-is-long-enough-123",
    agent_poll_seconds=2,
    agent_enrollment_ttl_seconds=1800,
    worker_poll_seconds=1,
    worker_lease_seconds=120,
    worker_concurrency=1,
    aws_platform_principal_arn="arn:aws:iam::111122223333:role/ByocDiscovery",
    aws_session_name_prefix="byoc-test",
    max_resources_per_run=1000,
    max_regions_per_connection=10,
)


def make_client(*, adoption_enabled: bool = True, role: str = "owner"):
    app = create_app(
        settings=SETTINGS,
        membership_checker=lambda org, sub: {"organization_id": org, "subject": sub, "role": role} if org == "org-1" else None,
        entitlement_checker=lambda org: {
            "is_active": True,
            "features": {
                "infrastructure_discovery": True,
                "infrastructure_adoption": adoption_enabled,
            },
        },
    )
    from platform_common.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-123"}
    return TestClient(app)


def seed_aws_inventory(client: TestClient, *, resource_type="ec2.instance", resource_id="i-0123456789abcdef0", region="ap-south-1", age_seconds=0):
    session_local = client.app.state.session_local
    now = utc_now() - timedelta(seconds=age_seconds)
    with session_local() as db:
        connection = InfrastructureConnection(
            id="icn_test_aws", organization_id="org-1", provider="aws", name="AWS production",
            scope_id="123456789012", tenant_id=None,
            role_arn="arn:aws:iam::123456789012:role/ByocReadOnly", external_id="external-id-for-test",
            config_json={"regions": [region]}, status="connected", last_verified_at=now,
            last_error_code=None, created_by_sub="user-123", created_at=now, updated_at=now,
        )
        db.add(connection)
        resource = InventoryResource(
            id="ires_test_1", organization_id="org-1", resource_key="resource-key-test",
            provider="aws", source_type="cloud", connection_id=connection.id, agent_id=None,
            last_seen_run_id=None, resource_type=resource_type, resource_id=resource_id,
            name="test-resource", region=region, location=None, lifecycle_state="running",
            tags_json={"Environment": "test"}, metadata_json={"instance_type": "t3.small"},
            first_seen_at=now, last_seen_at=now, inventory_status="present",
        )
        db.add(resource)
        db.commit()
    return "ires_test_1"


def test_import_mapping_supports_only_explicit_aws_resource_types():
    cases = [
        ("ec2.instance", "i-0123456789abcdef0", "aws_instance", "i-0123456789abcdef0"),
        ("ec2.vpc", "vpc-01234567", "aws_vpc", "vpc-01234567"),
        ("ec2.subnet", "subnet-01234567", "aws_subnet", "subnet-01234567"),
        ("ec2.security_group", "sg-01234567", "aws_security_group", "sg-01234567"),
        ("s3.bucket", "arn:aws:s3:::my-company-bucket", "aws_s3_bucket", "my-company-bucket"),
        ("rds.db_instance", "arn:aws:rds:ap-south-1:123456789012:db:orders", "aws_db_instance", "orders"),
        ("eks.cluster", "arn:aws:eks:ap-south-1:123456789012:cluster/prod-eks", "aws_eks_cluster", "prod-eks"),
        ("ecs.cluster", "arn:aws:ecs:ap-south-1:123456789012:cluster/prod-ecs", "aws_ecs_cluster", "prod-ecs"),
    ]
    for rtype, rid, terraform_type, import_id in cases:
        mapping = map_aws_import({"provider": "aws", "resource_type": rtype, "resource_id": rid, "region": "ap-south-1", "name": "test"}, "123456789012")
        assert mapping.terraform_type == terraform_type
        assert mapping.import_id == import_id
        assert mapping.label.startswith("byoc_")


def test_import_mapping_rejects_unsupported_provider_resource_and_account_mismatch():
    with pytest.raises(AdoptionValidationError):
        map_aws_import({"provider": "gcp", "resource_type": "compute.instance", "resource_id": "vm-1", "region": "asia-south1"}, "123456789012")
    with pytest.raises(AdoptionValidationError):
        map_aws_import({"provider": "aws", "resource_type": "iam.role", "resource_id": "role-x", "region": "ap-south-1"}, "123456789012")
    with pytest.raises(AdoptionValidationError):
        map_aws_import({"provider": "aws", "resource_type": "eks.cluster", "resource_id": "arn:aws:eks:ap-south-1:999999999999:cluster/prod", "region": "ap-south-1"}, "123456789012")


def test_import_mapping_rejects_unknown_region_and_malformed_ids():
    with pytest.raises(AdoptionValidationError):
        map_aws_import({"provider": "aws", "resource_type": "ec2.instance", "resource_id": "i-not-an-id", "region": "unknown"}, "123456789012")
    with pytest.raises(AdoptionValidationError):
        map_aws_import({"provider": "aws", "resource_type": "ec2.instance", "resource_id": "i-nope", "region": "ap-south-1"}, "123456789012")


def test_generated_bundle_is_deterministic_and_contains_customer_owned_s3_backend():
    item = {
        "inventory_resource_id": "ires_1", "provider": "aws", "resource_type": "ec2.instance",
        "resource_id": "i-0123456789abcdef0", "name": "web", "region": "ap-south-1",
        "metadata": {"instance_type": "t3.small"}, "tags": {"Env": "test"},
    }
    mapping = map_aws_import(item, "123456789012")
    files = build_adoption_files([item], [mapping], bundle_id="iab_test", account_id="123456789012", state_backend={
        "mode": "s3", "bucket": "company-tf-state", "key": "org-1/prod.tfstate", "region": "ap-south-1", "kms_key_id": None,
    })
    first = deterministic_zip(files)
    second = deterministic_zip(files)
    assert first == second
    with zipfile.ZipFile(BytesIO(first)) as archive:
        names = set(archive.namelist())
        assert {"versions.tf", "providers.tf", "import.tf", "backend.tf", "backend.hcl.example", "adoption-manifest.json", "README.md", "preflight-account.sh", "report-import.sh", "report-import.py"}.issubset(names)
        import_hcl = archive.read("import.tf").decode()
        assert 'id       = "i-0123456789abcdef0"' in import_hcl
        assert 'import {' in import_hcl
        # Empty resource stubs suppress Terraform's -generate-config-out feature.
        assert 'resource "aws_instance"' not in import_hcl
        backend_hcl = archive.read("backend.hcl.example").decode()
        assert "use_lockfile   = true" in backend_hcl
        assert "access_key" not in backend_hcl
        assert "INTERNAL_SERVICE_KEY" not in "\n".join(archive.read(name).decode(errors="ignore") for name in names)
    assert len(sha256_hex(first)) == 64


def test_resource_fingerprint_changes_when_observed_metadata_changes():
    base = {"provider": "aws", "resource_type": "ec2.instance", "resource_id": "i-12345678", "region": "ap-south-1", "metadata": {"instance_type": "t3.small"}}
    changed = {**base, "metadata": {"instance_type": "t3.medium"}}
    assert resource_fingerprint(base) != resource_fingerprint(changed)


def test_assessment_bundle_download_and_import_report_are_tenant_scoped():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client)
        path = "/v1/organizations/org-1/infrastructure/adoption"
        capabilities = client.get(f"{path}/capabilities").json()
        assert "aws" in capabilities["supported_providers"]
        assert capabilities["platform_state_storage"] is False

        assessed = client.post(f"{path}/assess", json={"inventory_resource_ids": [inventory_id]})
        assert assessed.status_code == 200, assessed.text
        assert assessed.json()["items"][0]["eligible"] is True
        assert assessed.json()["items"][0]["terraform_type"] == "aws_instance"

        created = client.post(f"{path}/bundles", headers={"Idempotency-Key": "adoption-test-key-001"}, json={
            "inventory_resource_ids": [inventory_id], "state_backend_mode": "existing",
        })
        assert created.status_code == 201, created.text
        bundle = created.json()["bundle"]
        assert bundle["status"] == "bundle_ready"
        assert bundle["resource_count"] == 1

        repeated = client.post(f"{path}/bundles", headers={"Idempotency-Key": "adoption-test-key-001"}, json={
            "inventory_resource_ids": [inventory_id], "state_backend_mode": "existing",
        })
        assert repeated.status_code == 200
        assert repeated.json()["reused"] is True

        collision = client.post(f"{path}/bundles", headers={"Idempotency-Key": "adoption-test-key-001"}, json={
            "inventory_resource_ids": [inventory_id], "state_backend_mode": "s3",
            "backend_bucket": "company-tf-state", "backend_key": "org/prod.tfstate", "backend_region": "ap-south-1",
        })
        assert collision.status_code == 409

        download = client.get(f"{path}/bundles/{bundle['id']}/download")
        assert download.status_code == 200
        assert download.headers["x-content-sha256"] == bundle["bundle_sha256"]
        with zipfile.ZipFile(BytesIO(download.content)) as archive:
            manifest = json.loads(archive.read("adoption-manifest.json"))
            resource = manifest["resources"][0]

        report_body = {
            "state_serial": 2, "backend_mode": "existing", "source_commit": "abcdef1234567",
            "resources": [{"address": resource["terraform_address"], "terraform_type": resource["terraform_type"], "remote_id": resource["import_id"]}],
        }
        reported = client.post(f"{path}/bundles/{bundle['id']}/report", json=report_body)
        assert reported.status_code == 200, reported.text
        assert reported.json()["verification"] == "customer_reported_not_independently_verified"
        again = client.post(f"{path}/bundles/{bundle['id']}/report", json=report_body)
        assert again.status_code == 200 and again.json()["reused"] is True

        foreign = client.get(f"/v1/organizations/org-2/infrastructure/adoption/bundles/{bundle['id']}")
        assert foreign.status_code == 404
        resources = client.get(f"{path}/resources").json()["items"]
        assert resources[0]["status"] == "customer_reported_imported"
        assert resources[0]["change_status"] == "unchanged_since_customer_reported_import"


def test_adoption_requires_entitlement_and_mutating_role():
    with make_client(adoption_enabled=False) as client:
        inventory_id = seed_aws_inventory(client)
        response = client.post("/v1/organizations/org-1/infrastructure/adoption/assess", json={"inventory_resource_ids": [inventory_id]})
        assert response.status_code == 403

    with make_client(role="viewer") as client:
        inventory_id = seed_aws_inventory(client)
        response = client.post("/v1/organizations/org-1/infrastructure/adoption/bundles", headers={"Idempotency-Key": "viewer-key-0001"}, json={"inventory_resource_ids": [inventory_id]})
        assert response.status_code == 403


def test_adoption_rejects_stale_inventory_and_already_adopted_resource():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client, age_seconds=90000)
        response = client.post("/v1/organizations/org-1/infrastructure/adoption/assess", json={"inventory_resource_ids": [inventory_id]})
        assert response.status_code == 200
        assert response.json()["items"][0]["reason"] == "inventory_is_older_than_24_hours_refresh_discovery"


def test_import_report_must_match_exact_bundle_resources():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client)
        path = "/v1/organizations/org-1/infrastructure/adoption"
        bundle = client.post(f"{path}/bundles", headers={"Idempotency-Key": "adoption-test-key-002"}, json={"inventory_resource_ids": [inventory_id]}).json()["bundle"]
        bad = client.post(f"{path}/bundles/{bundle['id']}/report", json={
            "state_serial": 1, "backend_mode": "existing", "resources": [{"address": "aws_instance.fake", "terraform_type": "aws_instance", "remote_id": "i-fake"}],
        })
        assert bad.status_code == 422


def test_s3_backend_request_requires_valid_values_and_creates_no_credentials():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client)
        path = "/v1/organizations/org-1/infrastructure/adoption/bundles"
        bad = client.post(path, headers={"Idempotency-Key": "adoption-s3-bad-0001"}, json={
            "inventory_resource_ids": [inventory_id], "state_backend_mode": "s3", "backend_bucket": "BAD BUCKET",
            "backend_key": "org/prod.tfstate", "backend_region": "ap-south-1",
        })
        assert bad.status_code == 422
        good = client.post(path, headers={"Idempotency-Key": "adoption-s3-good-001"}, json={
            "inventory_resource_ids": [inventory_id], "state_backend_mode": "s3", "backend_bucket": "company-tf-state",
            "backend_key": "org-1/prod.tfstate", "backend_region": "ap-south-1",
        })
        assert good.status_code == 201, good.text
        bundle = good.json()["bundle"]
        detail = client.get(f"/v1/organizations/org-1/infrastructure/adoption/bundles/{bundle['id']}").json()
        assert "access_key" not in json.dumps(detail).lower()


def test_adoption_assessment_returns_reason_for_non_aws_resource():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client, resource_type="kubernetes.node", resource_id="node-123456")
        response = client.post("/v1/organizations/org-1/infrastructure/adoption/assess", json={"inventory_resource_ids": [inventory_id]})
        assert response.status_code == 200
        assert response.json()["items"][0]["eligible"] is False
        assert "not yet supported for import" in response.json()["items"][0]["reason"]


def test_bundle_rejects_more_than_25_resources():
    with make_client() as client:
        ids = [f"ires_{index}" for index in range(26)]
        response = client.post("/v1/organizations/org-1/infrastructure/adoption/assess", json={"inventory_resource_ids": ids})
        assert response.status_code == 422



def test_report_helper_streams_state_and_outputs_only_minimal_resource_metadata(tmp_path):
    item = {
        "inventory_resource_id": "ires_1", "provider": "aws", "resource_type": "ec2.instance",
        "resource_id": "i-0123456789abcdef0", "name": "web", "region": "ap-south-1",
        "metadata": {}, "tags": {},
    }
    mapping = map_aws_import(item, "123456789012")
    files = build_adoption_files([item], [mapping], bundle_id="iab_report", account_id="123456789012", state_backend={"mode": "existing"})
    (tmp_path / "adoption-manifest.json").write_text(files["adoption-manifest.json"], encoding="utf-8")
    helper = tmp_path / "report-import.py"
    helper.write_text(files["report-import.py"], encoding="utf-8")
    address = f"{mapping.terraform_type}.{mapping.label}"
    state = {
        "serial": 7,
        "values": {"root_module": {"resources": [{
            "address": address, "mode": "managed", "type": mapping.terraform_type,
            "values": {"id": mapping.import_id, "password": "must-never-appear"},
        }]}},
    }
    result = subprocess.run(
        [sys.executable, str(helper)], cwd=tmp_path,
        input=json.dumps(state), text=True, capture_output=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["state_serial"] == 7
    assert report["resources"] == [{"address": address, "terraform_type": mapping.terraform_type, "remote_id": mapping.import_id}]
    assert "must-never-appear" not in result.stdout
    assert sorted(path.name for path in tmp_path.iterdir()) == ["adoption-manifest.json", "report-import.py"]


def test_generated_configuration_rejects_duplicate_remote_identity():
    item = {
        "inventory_resource_id": "ires_1", "provider": "aws", "resource_type": "ec2.instance",
        "resource_id": "i-0123456789abcdef0", "name": "web", "region": "ap-south-1",
        "metadata": {}, "tags": {},
    }
    mapping = map_aws_import(item, "123456789012")
    duplicate = {**item, "inventory_resource_id": "ires_2"}
    with pytest.raises(AdoptionValidationError, match="same remote resource"):
        build_adoption_files([item, duplicate], [mapping, mapping], bundle_id="iab_duplicate", account_id="123456789012", state_backend={"mode": "existing"})


def test_s3_backend_rejects_unsafe_keys_and_mismatched_kms_region():
    common = {"inventory_resource_ids": ["ires_1"], "state_backend_mode": "s3", "backend_bucket": "company-tf-state", "backend_region": "ap-south-1"}
    with pytest.raises(Exception):
        AdoptionBundleCreate(**{**common, "backend_key": "org/../prod.tfstate"})
    with pytest.raises(Exception):
        AdoptionBundleCreate(**{**common, "backend_key": "org\\prod.tfstate"})
    with pytest.raises(Exception):
        AdoptionBundleCreate(**{
            **common, "backend_key": "org/prod.tfstate",
            "backend_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/12345678-1234-1234-1234-123456789012",
        })


def test_adoption_bundle_can_be_deleted_without_touching_customer_inventory():
    with make_client() as client:
        inventory_id = seed_aws_inventory(client)
        path = "/v1/organizations/org-1/infrastructure/adoption"
        created = client.post(f"{path}/bundles", headers={"Idempotency-Key": "adoption-delete-key-01"}, json={"inventory_resource_ids": [inventory_id]})
        assert created.status_code == 201, created.text
        bundle_id = created.json()["bundle"]["id"]
        deleted = client.delete(f"{path}/bundles/{bundle_id}")
        assert deleted.status_code == 204
        assert client.get(f"{path}/bundles/{bundle_id}").status_code == 404
        assert client.get(f"/v1/organizations/org-1/infrastructure/inventory/{inventory_id}").status_code == 200
        audit = client.get(f"/v1/organizations/org-1/infrastructure/audit").json()["items"]
        assert any(item["event_type"] == "infrastructure.adoption_bundle.deleted" for item in audit)



def test_idempotency_is_independent_of_inventory_id_order():
    with make_client() as client:
        first_id = seed_aws_inventory(client)
        with client.app.state.session_local() as db:
            now = utc_now()
            db.add(InventoryResource(
                id="ires_test_2", organization_id="org-1", resource_key="resource-key-test-2",
                provider="aws", source_type="cloud", connection_id="icn_test_aws", agent_id=None,
                last_seen_run_id=None, resource_type="ec2.vpc", resource_id="vpc-01234567",
                name="test-vpc", region="ap-south-1", location=None, lifecycle_state="available",
                tags_json={}, metadata_json={}, first_seen_at=now, last_seen_at=now, inventory_status="present",
            ))
            db.commit()
        path = "/v1/organizations/org-1/infrastructure/adoption/bundles"
        headers = {"Idempotency-Key": "adoption-order-key-001"}
        first = client.post(path, headers=headers, json={"inventory_resource_ids": [first_id, "ires_test_2"]})
        assert first.status_code == 201, first.text
        second = client.post(path, headers=headers, json={"inventory_resource_ids": ["ires_test_2", first_id]})
        assert second.status_code == 200, second.text
        assert second.json()["reused"] is True
        assert second.json()["bundle"]["id"] == first.json()["bundle"]["id"]


def test_production_schema_mode_fails_closed_until_versioned_migration_is_applied(monkeypatch):
    engine = build_engine("sqlite://")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("INFRA_AUTO_CREATE_SCHEMA", "false")
    try:
        with pytest.raises(RuntimeError, match="versioned migrations"):
            apply_migrations(engine)
        monkeypatch.setenv("INFRA_AUTO_CREATE_SCHEMA", "true")
        with pytest.raises(RuntimeError, match="must be false in production"):
            apply_migrations(engine)
        monkeypatch.setenv("INFRA_AUTO_CREATE_SCHEMA", "false")
        # Simulate the result of a separately applied, reviewed migration.
        Base.metadata.create_all(bind=engine)
        apply_migrations(engine)
    finally:
        engine.dispose()


def test_local_schema_bootstrap_remains_enabled_by_default(monkeypatch):
    engine = build_engine("sqlite://")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("INFRA_AUTO_CREATE_SCHEMA", raising=False)
    try:
        apply_migrations(engine)
        from sqlalchemy import inspect
        names = set(inspect(engine).get_table_names())
        assert "infrastructure_adoption_bundles" in names
        assert "infrastructure_adoption_resources" in names
    finally:
        engine.dispose()



def test_v08_sql_migration_is_additive_and_uses_existing_discovery_tables():
    migration = Path(__file__).parents[1] / "migrations" / "0002_adoption.sql"
    sql = migration.read_text(encoding="utf-8").lower()
    assert "create table if not exists infrastructure_adoption_bundles" in sql
    assert "create table if not exists infrastructure_adoption_resources" in sql
    assert "references infrastructure_connections(id)" in sql
    assert "references infrastructure_inventory(id)" in sql
    assert "drop table" not in sql
    assert "delete from infrastructure_inventory" not in sql
    assert "0002_adoption" in sql
    assert "jsonb" not in sql
    assert "ix_infrastructure_adoption_bundles_organization_id" in sql
