#!/usr/bin/env python3
"""Export daily Azure Cost Management PreTaxCost observations for BYOC FinOps.

Authentication is delegated to Azure CLI (az login / workload identity), and the access token
is held only in process memory. No Azure credentials are persisted or sent to BYOC.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, time as daytime, timezone, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from finops_cloud_common_v038 import (  # noqa: E402
    as_observation_line,
    money,
    MAX_OBSERVATIONS,
    open_no_redirect,
    private_file_permission_description,
    parse_provider_day,
    safe_service_code,
    validate_date_range,
    write_private_json,
)

API_VERSION = "2023-11-01"
MANAGEMENT_HOST = "management.azure.com"
COST_SOURCE_URL = "https://portal.azure.com/#view/Microsoft_Azure_CostManagement/Menu/~/costanalysis"


def _run_azure_cli(args: list[str]) -> str:
    try:
        completed = subprocess.run(args, check=True, capture_output=True, text=True, timeout=45)
    except FileNotFoundError as exc:
        raise RuntimeError("Azure CLI 'az' was not found. Install Azure CLI and sign in before exporting costs.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Azure CLI timed out while obtaining customer-authorized credentials.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "Azure CLI command failed").strip().splitlines()
        raise RuntimeError(f"Azure CLI failed: {(detail[-1] if detail else 'unknown error')[:300]}") from exc
    return completed.stdout.strip()


def get_subscription_token(subscription_id: str) -> str:
    identity_raw = _run_azure_cli([
        "az", "account", "show", "--subscription", subscription_id, "--output", "json",
    ])
    try:
        identity = json.loads(identity_raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Azure CLI returned an invalid account identity response") from exc
    if str(identity.get("id", "")).lower() != subscription_id.lower():
        raise RuntimeError("The selected Azure CLI subscription did not match the requested subscription ID")
    token_raw = _run_azure_cli([
        "az", "account", "get-access-token", "--subscription", subscription_id,
        "--resource", "https://management.azure.com/", "--output", "json",
    ])
    try:
        token = json.loads(token_raw).get("accessToken")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Azure CLI returned an invalid access-token response") from exc
    if not isinstance(token, str) or len(token) < 100:
        raise RuntimeError("Azure CLI did not return a usable Management API access token")
    return token


def _safe_management_url(url: str, subscription_id: str) -> str:
    parsed = urlparse(url)
    expected_path = f"/subscriptions/{subscription_id}/providers/Microsoft.CostManagement/query"
    if parsed.scheme != "https" or parsed.hostname != MANAGEMENT_HOST or parsed.username or parsed.password:
        raise RuntimeError("Azure Cost Management returned an unsafe pagination URL")
    if parsed.path.lower() != expected_path.lower():
        raise RuntimeError("Azure Cost Management pagination URL escaped the selected subscription scope")
    return url


def request_json(url: str, token: str, *, method: str, body: dict | None = None, timeout: int = 45) -> dict:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != MANAGEMENT_HOST or parsed.username or parsed.password:
        raise RuntimeError("Refusing to send an Azure bearer token to a non-Management HTTPS endpoint")
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(4):
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with open_no_redirect(request, timeout=timeout) as response:
                payload = response.read(20 * 1024 * 1024 + 1)
            if len(payload) > 20 * 1024 * 1024:
                raise RuntimeError("Azure Cost Management response exceeded the 20 MiB safety limit")
            return json.loads(payload.decode("utf-8")) if payload else {}
        except HTTPError as exc:
            detail = exc.read(2048).decode("utf-8", errors="replace")
            if exc.code in {408, 429, 500, 502, 503, 504} and attempt < 3:
                retry_after = exc.headers.get("Retry-After", "")
                delay = int(retry_after) if retry_after.isdigit() else (2 ** attempt)
                time.sleep(min(30, max(1, delay)))
                continue
            raise RuntimeError(f"Azure Cost Management returned HTTP {exc.code}: {detail[:500]}") from exc
        except URLError as exc:
            if attempt < 3:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Azure Cost Management request failed: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("Azure Cost Management returned invalid JSON") from exc
    raise RuntimeError("Azure Cost Management request retries were exhausted")


def _column_indexes(columns: list[dict]) -> dict[str, int]:
    indexes: dict[str, int] = {}
    for index, column in enumerate(columns):
        name = column.get("name") if isinstance(column, dict) else column
        if isinstance(name, str):
            indexes[name.casefold()] = index
    required = {"pretaxcost", "servicename", "resourcelocation", "usagedate", "currency"}
    missing = sorted(required - set(indexes))
    if missing:
        raise ValueError(f"Azure Cost Management response is missing required columns: {', '.join(missing)}")
    return indexes


def build_observations(properties: dict, *, subscription_id: str) -> list[dict]:
    columns = properties.get("columns") or []
    rows = properties.get("rows") or []
    indexes = _column_indexes(columns)
    grouped: dict[tuple, Decimal] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < len(columns):
            raise ValueError("Azure Cost Management returned a malformed row")
        day = parse_provider_day(row[indexes["usagedate"]])
        currency = str(row[indexes["currency"]]).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("Azure Cost Management returned an invalid currency code")
        service = str(row[indexes["servicename"]] or "Unallocated").strip() or "Unallocated"
        region = str(row[indexes["resourcelocation"]] or "all").strip() or "all"
        if len(region) > 64:
            region = safe_service_code("AZ", region)[:64]
        amount = money(row[indexes["pretaxcost"]])
        key = (day, region, currency, service)
        grouped[key] = grouped.get(key, Decimal("0")) + amount

    by_observation: dict[tuple, list[tuple[str, Decimal]]] = {}
    for (day, region, currency, service), amount in grouped.items():
        key = (day, region, currency)
        by_observation.setdefault(key, []).append((service, amount))

    scope_currencies: dict[tuple[date, str], set[str]] = {}
    for day, region, currency in by_observation:
        scope_currencies.setdefault((day, region), set()).add(currency)
    mixed = [scope for scope, values in scope_currencies.items() if len(values) > 1]
    if mixed:
        raise ValueError("Azure returned multiple currencies for the same subscription, region and date; the FinOps ledger requires one currency per daily observation")

    observations = []
    for (day, region, currency), items in sorted(by_observation.items()):
        line_items = [as_observation_line(
            safe_service_code("Azure", service), amount,
            {"service_name": service[:200], "cost_metric": "PreTaxCost"},
        ) for service, amount in sorted(items)]
        if len(line_items) > 500:
            raise ValueError(f"Azure observation {day} in {region} has more than 500 service lines; narrow the source scope")
        if len({item["service_code"] for item in line_items}) != len(line_items):
            raise ValueError("Azure service names collide after normalization; review the source export before importing")
        total = sum((Decimal(item["amount"]) for item in line_items), Decimal("0"))
        observations.append({
            "provider": "azure", "account_id": subscription_id, "region": region[:64] or "all",
            "observed_on": day.isoformat(), "currency": currency, "total_amount": str(total),
            "source_name": "Azure Cost Management PreTaxCost", "source_reference": COST_SOURCE_URL,
            "line_items": line_items,
        })
    if len(observations) > MAX_OBSERVATIONS:
        raise ValueError(f"Azure export produced more than {MAX_OBSERVATIONS} daily observations; reduce the date range or narrow the source scope before importing")
    return observations


def fetch_cost_query(subscription_id: str, token: str, start_day, end_day) -> list[dict]:
    endpoint = f"https://{MANAGEMENT_HOST}/subscriptions/{subscription_id}/providers/Microsoft.CostManagement/query?api-version={API_VERSION}"
    body = {
        "type": "Usage",
        "timeframe": "Custom",
        "timePeriod": {
            "from": datetime.combine(start_day, daytime.min, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
            "to": datetime.combine(end_day, daytime.min, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        "dataset": {
            "granularity": "Daily",
            "aggregation": {"totalCost": {"name": "PreTaxCost", "function": "Sum"}},
            "grouping": [
                {"type": "Dimension", "name": "ServiceName"},
                {"type": "Dimension", "name": "ResourceLocation"},
            ],
        },
    }
    response = request_json(endpoint, token, method="POST", body=body)
    properties = response.get("properties") or {}
    collected = [properties]
    seen = set()
    next_link = properties.get("nextLink")
    pages = 1
    while next_link:
        if pages >= 100:
            raise RuntimeError("Azure Cost Management exceeded the 100-page safety limit")
        next_url = _safe_management_url(str(next_link), subscription_id)
        if next_url in seen:
            raise RuntimeError("Azure Cost Management returned a repeated pagination URL")
        seen.add(next_url)
        response = request_json(next_url, token, method="GET")
        properties = response.get("properties") or {}
        collected.append(properties)
        next_link = properties.get("nextLink")
        pages += 1
    merged = []
    for page in collected:
        columns = page.get("columns") or []
        if merged and columns != merged[0]:
            raise RuntimeError("Azure Cost Management changed the response columns between pages")
        if not merged:
            merged.append(columns)
            merged.append([])
        merged[1].extend(page.get("rows") or [])
    return build_observations({"columns": merged[0], "rows": merged[1]}, subscription_id=subscription_id)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export daily Azure Cost Management actual usage into BYOC FinOps JSON.")
    parser.add_argument("--subscription-id", required=True, help="Azure subscription UUID to query")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--start", help="Inclusive start date YYYY-MM-DD")
    parser.add_argument("--end", help="Exclusive end date YYYY-MM-DD; defaults to today")
    parser.add_argument("--output", default="byoc-azure-daily-spend.json")
    args = parser.parse_args()
    try:
        subscription_id = str(uuid.UUID(args.subscription_id))
        start_day, end_day = validate_date_range(args.start, args.end, args.days)
        token = get_subscription_token(subscription_id)
        observations = fetch_cost_query(subscription_id, token, start_day, end_day)
        path = write_private_json(args.output, observations)
    except Exception as exc:  # noqa: BLE001
        print(f"Azure FinOps export failed: {exc}", file=sys.stderr)
        return 2
    print(f"Exported {len(observations)} daily cost observations for Azure subscription {subscription_id}.")
    print(f"Date range: {start_day.isoformat()} through {(end_day - timedelta(days=1)).isoformat()} (inclusive)")
    print(f"Output: {path} ({private_file_permission_description()})")
    print("Metric: PreTaxCost. Review currency and report coverage; this is not a final tax-inclusive invoice.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
