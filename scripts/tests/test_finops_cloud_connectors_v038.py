from __future__ import annotations

import importlib.util
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def load_script(filename: str, module_name: str):
    path = SCRIPTS / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


azure = load_script("export-azure-cost-management-v038.py", "azure_finops_v038")
gcp = load_script("export-gcp-billing-bigquery-v038.py", "gcp_finops_v038")
uploader = load_script("import-finops-spend-v038.py", "finops_import_v038")


def test_azure_export_normalizes_daily_service_and_region_rows():
    props = {
        "columns": [
            {"name": "Currency"}, {"name": "UsageDate"}, {"name": "ResourceLocation"},
            {"name": "PreTaxCost"}, {"name": "ServiceName"},
        ],
        "rows": [
            ["USD", 20261228, "eastus", 1.25, "Virtual Machines"],
            ["USD", 20261228, "eastus", 2.50, "Storage"],
            ["USD", 20261228, "westeurope", -0.25, "Credits"],
        ],
    }
    rows = azure.build_observations(props, subscription_id="12345678-1234-1234-1234-123456789abc")
    assert len(rows) == 2
    east = next(row for row in rows if row["region"] == "eastus")
    assert east["observed_on"] == "2026-12-28"
    assert Decimal(east["total_amount"]) == Decimal("3.7500")
    assert {line["service_code"] for line in east["line_items"]} == {"Azure:Virtual Machines", "Azure:Storage"}
    assert all(line["tags"]["cost_metric"] == "PreTaxCost" for line in east["line_items"])


def test_azure_export_rejects_missing_required_column_and_external_next_link():
    with pytest.raises(ValueError, match="missing required columns"):
        azure.build_observations({"columns": [{"name": "UsageDate"}], "rows": []}, subscription_id="12345678-1234-1234-1234-123456789abc")
    with pytest.raises(RuntimeError, match="unsafe pagination URL"):
        azure._safe_management_url("https://attacker.example/subscriptions/12345678-1234-1234-1234-123456789abc/providers/Microsoft.CostManagement/query", "12345678-1234-1234-1234-123456789abc")


def test_azure_export_rejects_mixed_currency_for_same_daily_scope():
    props = {
        "columns": [{"name": name} for name in ("PreTaxCost", "ServiceName", "ResourceLocation", "UsageDate", "Currency")],
        "rows": [[1, "Compute", "eastus", 20261228, "USD"], [1, "Storage", "eastus", 20261228, "EUR"]],
    }
    with pytest.raises(ValueError, match="multiple currencies"):
        azure.build_observations(props, subscription_id="12345678-1234-1234-1234-123456789abc")


def test_gcp_table_identifier_is_strict_and_bound_to_billing_project():
    assert gcp.validate_table("billing-project.billing_export.gcp_billing_export_v1_ABC", "billing-project") == "`billing-project.billing_export.gcp_billing_export_v1_ABC`"
    with pytest.raises(ValueError, match="fully-qualified"):
        gcp.validate_table("billing-project.billing_export.table; DROP TABLE x", "billing-project")
    with pytest.raises(ValueError, match="must match"):
        gcp.validate_table("other-project.billing_export.table", "billing-project")


def test_gcp_sql_uses_parameters_and_includes_credits():
    sql = gcp.build_sql("`billing-project.billing_export.table`")
    assert "@billing_account_id" in sql
    assert "@start_date" in sql and "@end_date" in sql
    assert "UNNEST(credits)" in sql
    assert "GROUP BY usage_date" in sql
    assert "billing-project.billing_export.table" in sql
    with pytest.raises(RuntimeError, match="non-BigQuery HTTPS endpoint"):
        gcp._safe_api_url("https://attacker.example/bigquery/v2/projects/billing-project/queries")


def test_gcp_export_groups_by_billed_project_region_and_cost_type():
    billing_id = "010101-F0FFF0-10X10X"
    rows = [
        {"usage_date": "2026-12-28", "billing_account_id": billing_id, "currency": "USD", "billed_project_id": "app-prod-1", "service_name": "Compute Engine", "region": "us-central1", "cost_type": "regular", "net_cost": "10.125"},
        {"usage_date": "2026-12-28", "billing_account_id": billing_id, "currency": "USD", "billed_project_id": "app-prod-1", "service_name": "Compute Engine", "region": "us-central1", "cost_type": "regular", "net_cost": "-1.125"},
        {"usage_date": "2026-12-28", "billing_account_id": billing_id, "currency": "USD", "billed_project_id": "app-prod-1", "service_name": "Cloud Storage", "region": "us-central1", "cost_type": "regular", "net_cost": "3.00"},
        {"usage_date": "2026-12-28", "billing_account_id": billing_id, "currency": "USD", "billed_project_id": "", "service_name": "Support", "region": "global", "cost_type": "tax", "net_cost": "2.00"},
    ]
    result = gcp.build_observations(rows, billing_project_id="billing-project", billing_account_id=billing_id)
    assert len(result) == 2
    allocated = next(row for row in result if row["account_id"] == "app-prod-1")
    assert Decimal(allocated["total_amount"]) == Decimal("12.0000")
    assert len(allocated["line_items"]) == 2
    unallocated = next(row for row in result if row["account_id"] == "billing-project")
    assert unallocated["line_items"][0]["tags"]["allocation_status"] == "unallocated"
    assert unallocated["line_items"][0]["tags"]["billing_account_id"] == billing_id


def test_gcp_export_rejects_cross_billing_account_rows_and_multiple_currencies():
    base = {"usage_date": "2026-12-28", "billing_account_id": "010101-F0FFF0-10X10X", "currency": "USD", "billed_project_id": "app-prod-1", "service_name": "Compute", "region": "us-central1", "cost_type": "regular", "net_cost": "1.00"}
    with pytest.raises(ValueError, match="outside the requested"):
        gcp.build_observations([{**base, "billing_account_id": "999999-AAAAAA-BBBBBB"}], billing_project_id="billing-project", billing_account_id="010101-F0FFF0-10X10X")
    with pytest.raises(ValueError, match="multiple currencies"):
        gcp.build_observations([base, {**base, "currency": "EUR", "net_cost": "2.00"}], billing_project_id="billing-project", billing_account_id="010101-F0FFF0-10X10X")


def test_gcp_bigquery_rows_are_decoded_using_schema_names():
    result = {
        "schema": {"fields": [{"name": "usage_date"}, {"name": "net_cost"}]},
        "rows": [{"f": [{"v": "2026-12-28"}, {"v": "1.25"}]}],
    }
    assert gcp._row_values(result) == [{"usage_date": "2026-12-28", "net_cost": "1.25"}]


def valid_observation(**overrides):
    row = {
        "provider": "aws", "account_id": "123456789012", "region": "all",
        "observed_on": (date.today() - timedelta(days=1)).isoformat(), "currency": "USD",
        "total_amount": "3.00", "source_name": "AWS Cost Explorer UnblendedCost",
        "source_reference": "https://console.aws.amazon.com/costmanagement/home",
        "line_items": [{"service_code": "AWS:EC2", "amount": "3.00", "usage_quantity": None, "usage_unit": None, "tags": {}}],
    }
    row.update(overrides)
    return row


def test_importer_injects_workspace_and_rejects_duplicate_daily_keys():
    rows = uploader.validate_observations([valid_observation(org_id="attacker-org")], "org_correct")
    assert rows[0]["org_id"] == "org_correct"
    assert rows[0]["org_id"] != "attacker-org"
    with pytest.raises(ValueError, match="duplicate provider/account/region/date"):
        uploader.validate_observations([valid_observation(), valid_observation()], "org_correct")


def test_importer_rejects_bad_reconciliation_and_future_dates():
    with pytest.raises(ValueError, match="do not reconcile"):
        uploader.validate_observations([valid_observation(total_amount="4.00")], "org_correct")
    future = (date.today() + timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match="completed ISO date"):
        uploader.validate_observations([valid_observation(observed_on=future)], "org_correct")


def test_importer_enforces_https_and_allows_localhost_for_development():
    assert uploader._validate_api_base_url("http://127.0.0.1:8002") == "http://127.0.0.1:8002"
    assert uploader._validate_api_base_url("https://finops.example.com/") == "https://finops.example.com"
    with pytest.raises(ValueError, match="must use HTTPS"):
        uploader._validate_api_base_url("http://finops.example.com")
    with pytest.raises(ValueError, match="credentials"):
        uploader._validate_api_base_url("https://user:pass@finops.example.com")


def test_importer_disables_redirect_forwarding():
    redirect = uploader._NoRedirect()
    assert redirect.redirect_request(None, None, 302, "Found", {}, "https://attacker.example") is None


def test_cloud_export_shared_helpers_bound_dates_and_write_private_files(tmp_path):
    from finops_cloud_common_v038 import validate_date_range, write_private_json

    today = date.today()
    start, end = validate_date_range(None, None, 7)
    assert (end - start).days == 7
    with pytest.raises(ValueError, match="cannot be in the future"):
        validate_date_range(None, (today + timedelta(days=1)).isoformat(), 7)
    target = write_private_json(tmp_path / "cost-export.json", [{"total_amount": "1.00"}])
    assert target.read_text(encoding="utf-8").startswith("[\n")
    if sys.platform != "win32":
        assert target.stat().st_mode & 0o777 == 0o600


def test_importer_posts_bearer_token_and_payload_without_logging_it(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return b'{"status":"imported"}'

    class FakeOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://finops.example.com/v1/finops/spend/daily"
            assert request.get_header("Authorization") == "Bearer test-access-token"
            assert timeout == 30
            return Response()

    monkeypatch.setattr(uploader, "build_opener", lambda _handler: FakeOpener())
    result = uploader.post_observation(
        "https://finops.example.com/v1/finops/spend/daily",
        "test-access-token", {"org_id": "org_correct"},
    )
    assert result == {"status": "imported"}


def test_importer_retries_transient_http_responses_with_bounded_retry(monkeypatch):
    from io import BytesIO
    from urllib.error import HTTPError

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return b'{"status":"already_imported"}'

    class FakeOpener:
        def __init__(self):
            self.calls = 0

        def open(self, request, timeout):
            self.calls += 1
            if self.calls == 1:
                raise HTTPError(request.full_url, 503, "Unavailable", {"Retry-After": "1"}, BytesIO(b"busy"))
            return Response()

    fake = FakeOpener()
    monkeypatch.setattr(uploader, "build_opener", lambda _handler: fake)
    monkeypatch.setattr(uploader.time, "sleep", lambda _seconds: None)
    result = uploader.post_observation("https://finops.example.com/v1/finops/spend/daily", "token", {})
    assert fake.calls == 2
    assert result["status"] == "already_imported"


def test_azure_export_fails_closed_above_daily_observation_limit():
    columns = [{"name": name} for name in ("PreTaxCost", "ServiceName", "ResourceLocation", "UsageDate", "Currency")]
    rows = [[1, "Compute", f"region-{index:04d}", 20261228, "USD"] for index in range(401)]
    with pytest.raises(ValueError, match="more than 400 daily observations"):
        azure.build_observations({"columns": columns, "rows": rows}, subscription_id="12345678-1234-1234-1234-123456789abc")


def test_gcp_export_fails_closed_above_daily_observation_limit():
    billing_id = "010101-F0FFF0-10X10X"
    rows = [
        {"usage_date": "2026-12-28", "billing_account_id": billing_id, "currency": "USD",
         "billed_project_id": f"project-{index:04d}", "service_name": "Compute", "region": "us-central1",
         "cost_type": "regular", "net_cost": "1.00"}
        for index in range(401)
    ]
    with pytest.raises(ValueError, match="more than 400 daily observations"):
        gcp.build_observations(rows, billing_project_id="billing-project", billing_account_id=billing_id)
