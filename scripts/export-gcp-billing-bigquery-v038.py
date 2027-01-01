#!/usr/bin/env python3
"""Export daily Google Cloud Billing BigQuery observations for BYOC FinOps.

Uses Google Cloud CLI Application Default Credentials and the BigQuery REST API. No service
account key is accepted or written by this tool. The billing table is read-only and the query
is parameterized; table identifiers are validated before being placed in SQL.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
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

BIGQUERY_HOST = "bigquery.googleapis.com"
BILLING_ACCOUNT_PATTERN = re.compile(r"^[A-Za-z0-9]{6}-[A-Za-z0-9]{6}-[A-Za-z0-9]{6}$")
PROJECT_PATTERN = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
TABLE_PATTERN = re.compile(r"^(?P<project>[a-z][a-z0-9-]{4,28}[a-z0-9])\.(?P<dataset>[A-Za-z0-9_]{1,1024})\.(?P<table>[A-Za-z0-9_-]{1,1024})$")


def _run_gcloud_token() -> str:
    try:
        completed = subprocess.run(
            ["gcloud", "auth", "application-default", "print-access-token"],
            check=True, capture_output=True, text=True, timeout=45,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Google Cloud CLI 'gcloud' was not found. Install it and configure Application Default Credentials.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("gcloud timed out while obtaining Application Default Credentials.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "gcloud credential command failed").strip().splitlines()
        raise RuntimeError(f"gcloud credential command failed: {(detail[-1] if detail else 'unknown error')[:300]}") from exc
    token = completed.stdout.strip()
    if len(token) < 100 or any(char.isspace() for char in token):
        raise RuntimeError("gcloud did not return a valid Application Default Credentials access token")
    return token


def _safe_api_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != BIGQUERY_HOST or parsed.username or parsed.password:
        raise RuntimeError("Refusing to send a Google bearer token to a non-BigQuery HTTPS endpoint")
    return url


def request_json(url: str, token: str, *, method: str, body: dict | None = None, timeout: int = 60) -> dict:
    _safe_api_url(url)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    for attempt in range(5):
        request = Request(url, data=data, headers=headers, method=method)
        try:
            with open_no_redirect(request, timeout=timeout) as response:
                payload = response.read(20 * 1024 * 1024 + 1)
            if len(payload) > 20 * 1024 * 1024:
                raise RuntimeError("BigQuery API response exceeded the 20 MiB safety limit")
            return json.loads(payload.decode("utf-8")) if payload else {}
        except HTTPError as exc:
            detail = exc.read(2048).decode("utf-8", errors="replace")
            if exc.code in {408, 429, 500, 502, 503, 504} and attempt < 4:
                retry_after = exc.headers.get("Retry-After", "")
                delay = int(retry_after) if retry_after.isdigit() else min(16, 2 ** attempt)
                time.sleep(min(30, max(1, delay)))
                continue
            raise RuntimeError(f"BigQuery API returned HTTP {exc.code}: {detail[:500]}") from exc
        except URLError as exc:
            if attempt < 4:
                time.sleep(min(16, 2 ** attempt))
                continue
            raise RuntimeError(f"BigQuery API request failed: {exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError("BigQuery API returned invalid JSON") from exc
    raise RuntimeError("BigQuery API request retries were exhausted")


def validate_table(table: str, billing_project_id: str) -> str:
    match = TABLE_PATTERN.fullmatch(table)
    if not match:
        raise ValueError("--table must be a fully-qualified project.dataset.table identifier")
    if match.group("project") != billing_project_id:
        raise ValueError("The BigQuery table project must match --billing-project-id")
    return f"`{match.group('project')}.{match.group('dataset')}.{match.group('table')}`"


def build_sql(quoted_table: str) -> str:
    return f"""SELECT
  DATE(usage_start_time) AS usage_date,
  billing_account_id AS billing_account_id,
  currency AS currency,
  COALESCE(project.id, '') AS billed_project_id,
  COALESCE(service.description, 'Unallocated') AS service_name,
  COALESCE(location.region, 'all') AS region,
  COALESCE(cost_type, 'regular') AS cost_type,
  SUM(cost + IFNULL((SELECT SUM(credit.amount) FROM UNNEST(credits) AS credit), 0)) AS net_cost
FROM {quoted_table}
WHERE billing_account_id = @billing_account_id
  AND usage_start_time >= TIMESTAMP(@start_date)
  AND usage_start_time < TIMESTAMP(@end_date)
GROUP BY usage_date, billing_account_id, currency, billed_project_id, service_name, region, cost_type
ORDER BY usage_date, billed_project_id, region, service_name, cost_type"""


def _row_values(result: dict) -> list[dict]:
    schema = result.get("schema", {}).get("fields") or []
    names = [field.get("name") for field in schema]
    rows = []
    for row in result.get("rows") or []:
        values = row.get("f") or []
        if len(values) != len(names):
            raise ValueError("BigQuery returned a row with an unexpected field count")
        rows.append({name: item.get("v") for name, item in zip(names, values, strict=True)})
    return rows


def build_observations(rows: list[dict], *, billing_project_id: str, billing_account_id: str) -> list[dict]:
    grouped: dict[tuple, Decimal] = {}
    for row in rows:
        returned_billing_id = str(row.get("billing_account_id") or "").strip()
        if returned_billing_id != billing_account_id:
            raise ValueError("BigQuery returned a row outside the requested billing account")
        day = parse_provider_day(row.get("usage_date"))
        currency = str(row.get("currency") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ValueError("BigQuery returned an invalid currency code")
        billed_project = str(row.get("billed_project_id") or "").strip()
        if billed_project and not PROJECT_PATTERN.fullmatch(billed_project):
            raise ValueError("BigQuery returned an invalid billed project ID")
        account_id = billed_project or billing_project_id
        if not PROJECT_PATTERN.fullmatch(account_id):
            raise ValueError("The billing project ID is not a valid Google Cloud project ID")
        service = str(row.get("service_name") or "Unallocated").strip() or "Unallocated"
        region = str(row.get("region") or "all").strip() or "all"
        if len(region) > 64:
            region = safe_service_code("GCP", region)[:64]
        cost_type = str(row.get("cost_type") or "regular").strip() or "regular"
        amount = money(row.get("net_cost"))
        key = (day, account_id, region, currency, service, cost_type, billed_project)
        grouped[key] = grouped.get(key, Decimal("0")) + amount

    by_observation: dict[tuple, list[tuple[str, Decimal, dict[str, str]]]] = {}
    for (day, account_id, region, currency, service, cost_type, billed_project), amount in grouped.items():
        key = (day, account_id, region, currency)
        tags = {
            "billing_account_id": billing_account_id,
            "cost_type": cost_type[:64],
            "allocation_status": "allocated" if billed_project else "unallocated",
        }
        if billed_project:
            tags["billed_project_id"] = billed_project
        by_observation.setdefault(key, []).append((service, amount, tags))

    observations = []
    for (day, account_id, region, currency), items in sorted(by_observation.items()):
        line_items = [as_observation_line(
            safe_service_code("GCP", service, f" / {tags.get('cost_type', 'regular')}"),
            amount, {**tags, "service_name": service[:200]},
        ) for service, amount, tags in sorted(items, key=lambda item: (item[0], item[2].get("cost_type", "")))]
        if len(line_items) > 500:
            raise ValueError(f"GCP observation {day} for project {account_id} in {region} has more than 500 lines")
        if len({item["service_code"] for item in line_items}) != len(line_items):
            raise ValueError("GCP service names collide after normalization; split the source export before importing")
        total = sum((Decimal(item["amount"]) for item in line_items), Decimal("0"))
        observations.append({
            "provider": "gcp", "account_id": account_id, "region": region[:64] or "all",
            "observed_on": day.isoformat(), "currency": currency, "total_amount": str(total),
            "source_name": "Google Cloud Billing BigQuery net cost (cost plus credits)",
            "source_reference": f"https://console.cloud.google.com/bigquery?project={billing_project_id}",
            "line_items": line_items,
        })
    keys = [(item["account_id"], item["region"], item["observed_on"]) for item in observations]
    if len(keys) != len(set(keys)):
        raise ValueError("GCP billing export has multiple currencies for the same project, region and date; the FinOps ledger requires one currency per daily observation")
    if len(observations) > MAX_OBSERVATIONS:
        raise ValueError(f"Google Cloud export produced more than {MAX_OBSERVATIONS} daily observations; reduce the date range or narrow the source scope before importing")
    return observations


def query_bigquery(*, billing_project_id: str, table: str, billing_account_id: str,
                   start_day: date, end_day: date, token: str, max_bytes_billed: int) -> list[dict]:
    quoted_table = validate_table(table, billing_project_id)
    url = f"https://{BIGQUERY_HOST}/bigquery/v2/projects/{quote(billing_project_id, safe='')}/queries"
    body = {
        "query": build_sql(quoted_table), "useLegacySql": False, "parameterMode": "NAMED",
        "queryParameters": [
            {"name": "billing_account_id", "parameterType": {"type": "STRING"}, "parameterValue": {"value": billing_account_id}},
            {"name": "start_date", "parameterType": {"type": "DATE"}, "parameterValue": {"value": start_day.isoformat()}},
            {"name": "end_date", "parameterType": {"type": "DATE"}, "parameterValue": {"value": end_day.isoformat()}},
        ],
        "maximumBytesBilled": str(max_bytes_billed), "useQueryCache": True, "timeoutMs": 10000,
        "maxResults": 10000,
    }
    result = request_json(url, token, method="POST", body=body)
    job = result.get("jobReference") or {}
    job_id = job.get("jobId")
    location = job.get("location")
    deadline = time.monotonic() + 600
    delay = 1
    while not result.get("jobComplete", False):
        if not job_id or time.monotonic() >= deadline:
            raise RuntimeError("BigQuery query did not finish within the 10-minute safety limit")
        poll_url = f"https://{BIGQUERY_HOST}/bigquery/v2/projects/{quote(billing_project_id, safe='')}/queries/{quote(job_id, safe='')}"
        if location:
            poll_url += f"?location={quote(str(location), safe='')}"
        time.sleep(delay)
        delay = min(8, delay * 2)
        result = request_json(poll_url, token, method="GET")
    rows = _row_values(result)
    page_token = result.get("pageToken")
    seen_page_tokens = set()
    while page_token:
        if page_token in seen_page_tokens:
            raise RuntimeError("BigQuery returned a repeated pagination token")
        seen_page_tokens.add(page_token)
        if len(rows) > 100_000:
            raise RuntimeError("BigQuery result exceeded the 100,000-row safety limit")
        page_url = f"https://{BIGQUERY_HOST}/bigquery/v2/projects/{quote(billing_project_id, safe='')}/queries/{quote(job_id or '', safe='')}?maxResults=10000&pageToken={quote(str(page_token), safe='')}"
        if location:
            page_url += f"&location={quote(str(location), safe='')}"
        page = request_json(page_url, token, method="GET")
        rows.extend(_row_values(page))
        page_token = page.get("pageToken")
    if len(rows) > 100_000:
        raise RuntimeError("BigQuery result exceeded the 100,000-row safety limit")
    errors = result.get("errors") or []
    if errors:
        message = str(errors[0].get("message", "query failed"))[:400]
        raise RuntimeError(f"BigQuery query failed: {message}")
    return build_observations(rows, billing_project_id=billing_project_id, billing_account_id=billing_account_id)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export daily Google Cloud Billing BigQuery data into BYOC FinOps JSON.")
    parser.add_argument("--billing-project-id", required=True, help="Project hosting the BigQuery billing export table")
    parser.add_argument("--table", required=True, help="Fully qualified project.dataset.table billing export identifier")
    parser.add_argument("--billing-account-id", required=True, help="Cloud Billing account ID, e.g. 010101-F0FFF0-10X10X")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--start", help="Inclusive start date YYYY-MM-DD")
    parser.add_argument("--end", help="Exclusive end date YYYY-MM-DD; defaults to today")
    parser.add_argument("--max-bytes-billed", type=int, default=10 * 1024**3, help="BigQuery maximumBytesBilled cap (default 10 GiB)")
    parser.add_argument("--output", default="byoc-gcp-daily-spend.json")
    args = parser.parse_args()
    try:
        if not PROJECT_PATTERN.fullmatch(args.billing_project_id):
            raise ValueError("--billing-project-id must be a valid Google Cloud project ID")
        if not BILLING_ACCOUNT_PATTERN.fullmatch(args.billing_account_id):
            raise ValueError("--billing-account-id must use the Google Cloud billing account ID format")
        if args.max_bytes_billed < 1 or args.max_bytes_billed > 10 * 1024**12:
            raise ValueError("--max-bytes-billed must be between 1 byte and 10 TiB")
        start_day, end_day = validate_date_range(args.start, args.end, args.days)
        token = _run_gcloud_token()
        observations = query_bigquery(
            billing_project_id=args.billing_project_id, table=args.table,
            billing_account_id=args.billing_account_id, start_day=start_day,
            end_day=end_day, token=token, max_bytes_billed=args.max_bytes_billed,
        )
        path = write_private_json(args.output, observations)
    except Exception as exc:  # noqa: BLE001
        print(f"Google Cloud FinOps export failed: {exc}", file=sys.stderr)
        return 2
    print(f"Exported {len(observations)} daily project/region observations from billing account {args.billing_account_id}.")
    print(f"Date range: {start_day.isoformat()} through {(end_day - timedelta(days=1)).isoformat()} (inclusive)")
    print(f"Output: {path} ({private_file_permission_description()})")
    print("Metric: BigQuery cost plus credits; reconcile taxes, adjustments and invoice timing with Cloud Billing.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
