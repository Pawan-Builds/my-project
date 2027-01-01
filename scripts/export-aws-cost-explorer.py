#!/usr/bin/env python3
"""Export daily AWS Cost Explorer UnblendedCost observations for manual BYOC FinOps import.

Uses the AWS SDK credential chain (prefer an IAM Identity Center SSO profile). It does not
write or print AWS credentials. Output contains cost data only, not Terraform state or secrets.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from finops_cloud_common_v038 import (  # noqa: E402
    private_file_permission_description,
    validate_date_range,
    write_private_json,
)


def money(value: str | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def safe_service_code(value: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.:/ -]+", "_", value.strip())
    clean = re.sub(r"\s+", " ", clean)
    return ("AWS:" + clean)[:120]


def build_observations(results: list[dict], *, account_id: str, source_name: str) -> list[dict]:
    observations = []
    for result in results:
        day = result["TimePeriod"]["Start"]
        total_info = result.get("Total", {}).get("UnblendedCost", {})
        total = money(total_info.get("Amount", "0"))
        currency = total_info.get("Unit", "USD").upper()
        items = []
        for group in result.get("Groups", []):
            keys = group.get("Keys", [])
            metric = group.get("Metrics", {}).get("UnblendedCost", {})
            amount = money(metric.get("Amount", "0"))
            group_currency = str(metric.get("Unit", currency)).upper()
            if group_currency != currency:
                raise ValueError("AWS Cost Explorer returned mixed currencies in one daily account observation")
            service = keys[0] if keys else "Unallocated"
            items.append({
                "service_code": safe_service_code(service),
                "amount": str(amount),
                "usage_quantity": None,
                "usage_unit": None,
                "tags": {},
            })
        if len({item["service_code"] for item in items}) != len(items):
            raise ValueError("AWS service names collide after normalization; review the source export before importing")
        if len(items) > 500:
            raise ValueError("AWS daily Cost Explorer response exceeds the 500-line FinOps import limit")
        grouped_total = sum((Decimal(item["amount"]) for item in items), Decimal("0"))
        residual = money(total - grouped_total)
        if not items:
            items.append({"service_code": "AWS:Unallocated", "amount": str(total), "usage_quantity": None, "usage_unit": None, "tags": {}})
        elif residual != 0:
            items.append({"service_code": "AWS:Unallocated-Rounding-Or-Other", "amount": str(residual), "usage_quantity": None, "usage_unit": None, "tags": {}})
        observations.append({
            "provider": "aws",
            "account_id": account_id,
            "region": "all",
            "observed_on": day,
            "currency": currency,
            "total_amount": str(total),
            "source_name": source_name,
            "source_reference": "https://console.aws.amazon.com/costmanagement/home#/cost-explorer",
            "line_items": items,
        })
    return observations


def fetch_all(client, start: str, end: str) -> list[dict]:
    pages = []
    token = None
    while True:
        args = {
            "TimePeriod": {"Start": start, "End": end},
            "Granularity": "DAILY",
            "Metrics": ["UnblendedCost"],
            "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
        }
        if token:
            args["NextPageToken"] = token
        response = client.get_cost_and_usage(**args)
        pages.extend(response.get("ResultsByTime", []))
        token = response.get("NextPageToken")
        if not token:
            return pages


def main() -> int:
    parser = argparse.ArgumentParser(description="Export AWS daily costs into BYOC FinOps JSON format.")
    parser.add_argument("--profile", default="byoc-admin", help="AWS CLI/SSO profile (default: byoc-admin)")
    parser.add_argument("--days", type=int, default=30, help="Number of completed days to export (1-400)")
    parser.add_argument("--start", help="Inclusive start date YYYY-MM-DD; overrides --days")
    parser.add_argument("--end", help="Exclusive end date YYYY-MM-DD; defaults to yesterday")
    parser.add_argument("--output", default="byoc-aws-daily-spend.json", help="Output JSON file path")
    args = parser.parse_args()

    try:
        start_day, end_day = validate_date_range(args.start, args.end, args.days)
    except ValueError as exc:
        parser.error(str(exc))

    try:
        session = boto3.Session(profile_name=args.profile)
        identity = session.client("sts").get_caller_identity()
        account_id = identity["Account"]
        if not (account_id.isdigit() and len(account_id) == 12):
            raise RuntimeError("AWS STS returned an unexpected account ID")
        ce = session.client("ce", region_name="us-east-1")
        results = fetch_all(ce, start_day.isoformat(), end_day.isoformat())
        observations = build_observations(results, account_id=account_id, source_name="AWS Cost Explorer UnblendedCost")
    except (BotoCoreError, ClientError) as exc:
        print(f"AWS Cost Explorer export failed: {exc}", file=sys.stderr)
        print("Check SSO login, Cost Explorer availability and ce:GetCostAndUsage permission.", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        return 2

    try:
        path = write_private_json(args.output, observations)
    except OSError as exc:
        print(f"Could not write the private FinOps export: {exc}", file=sys.stderr)
        return 2
    print(f"Exported {len(observations)} daily observations for AWS account {account_id}.")
    print(f"Date range: {start_day.isoformat()} through {(end_day - timedelta(days=1)).isoformat()} (inclusive)")
    print(f"Output: {path} ({private_file_permission_description()})")
    print("Review the report currency and date coverage before importing it in the BYOC FinOps console.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
