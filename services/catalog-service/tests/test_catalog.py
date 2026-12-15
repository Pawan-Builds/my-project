from fastapi.testclient import TestClient
from app.catalog import CATALOG, CATALOG_VERSION, get_catalog_item, list_catalog
from app.main import app

client = TestClient(app)


def test_public_catalog_has_three_workflows():
    response = client.get("/v1/catalog")
    assert response.status_code == 200
    categories = {item["category"] for item in response.json()["items"]}
    assert categories == {"build", "identify", "adapt"}


def test_catalog_can_filter_build_templates():
    response = client.get("/v1/catalog?category=build")
    assert response.status_code == 200
    assert response.json()["items"]
    assert all(item["category"] == "build" for item in response.json()["items"])


def test_catalog_does_not_publish_customer_specific_plan():
    response = client.get("/v1/catalog")
    assert response.status_code == 200
    assert all("terraform_plan" not in item for item in response.json()["items"])


def test_catalog_maturity_never_claims_unqualified_implementation():
    response = client.get("/v1/catalog")
    assert response.status_code == 200
    items = response.json()["items"]
    assert CATALOG
    assert all(item["maturity"] in {"reference", "limited"} for item in items)
    assert all(item.get("capability_note") for item in items)
    assert all("planned" not in item["capability_note"].lower() for item in items)


def test_catalog_item_detail_includes_the_same_scope_contract():
    for entry in CATALOG:
        response = client.get(f"/v1/catalog/{entry['id']}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["catalog_version"] == CATALOG_VERSION
        assert payload["item"]["maturity"] in {"reference", "limited"}
        assert payload["item"]["capability_note"]


def test_catalog_returns_defensive_copies():
    original = get_catalog_item("build-docker-vm")
    assert original is not None
    original["maturity"] = "production"
    original["providers"].append("unexpected")

    fresh = get_catalog_item("build-docker-vm")
    assert fresh is not None
    assert fresh["maturity"] == "reference"
    assert "unexpected" not in fresh["providers"]


def test_catalog_version_is_present_and_items_have_unique_ids():
    ids = [item["id"] for item in CATALOG]
    assert CATALOG_VERSION
    assert len(ids) == len(set(ids))
