from __future__ import annotations

import json
import os
import re
from calendar import monthrange
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import UsageEvent

METER_UNITS: dict[str, str] = {
    "api_requests": "request",
    "deployments": "deployment",
    "resource_scans": "resource",
    "compute_minutes": "minute",
    "storage_gb_hours": "gb_hour",
}

# Initial product defaults, not a pricing commitment. Production operators should
# set ENTITLEMENTS_PLAN_QUOTAS_JSON after validating limits with design partners.
DEFAULT_PLAN_QUOTAS: dict[str, dict[str, Decimal | None]] = {
    "Free": {name: Decimal("0") for name in METER_UNITS},
    "Base": {
        "api_requests": Decimal("25000"), "deployments": Decimal("5"),
        "resource_scans": Decimal("5000"), "compute_minutes": Decimal("6000"),
        "storage_gb_hours": Decimal("500"),
    },
    "Professional": {
        "api_requests": Decimal("150000"), "deployments": Decimal("25"),
        "resource_scans": Decimal("50000"), "compute_minutes": Decimal("30000"),
        "storage_gb_hours": Decimal("5000"),
    },
    "Enterprise": {name: None for name in METER_UNITS},
}
LEGACY_PLAN_NAMES = {"Launch": "Base", "Growth": "Professional", "Business": "Enterprise"}

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_METADATA_KEYS = {"provider", "region", "resource_type", "environment", "operation"}
_METADATA_VALUE_RE = re.compile(r"^[A-Za-z0-9._:/ -]{1,100}$")


def parse_plan_quotas(raw: str | None = None) -> dict[str, dict[str, Decimal | None]]:
    """Load configured monthly quotas; partial JSON overrides retain safe defaults."""
    result = {plan: dict(values) for plan, values in DEFAULT_PLAN_QUOTAS.items()}
    raw = os.getenv("ENTITLEMENTS_PLAN_QUOTAS_JSON", "") if raw is None else raw
    if not raw.strip():
        return result
    try:
        configured = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("ENTITLEMENTS_PLAN_QUOTAS_JSON must be valid JSON") from exc
    if not isinstance(configured, dict):
        raise ValueError("ENTITLEMENTS_PLAN_QUOTAS_JSON must be a JSON object")
    for configured_plan, values in configured.items():
        plan = LEGACY_PLAN_NAMES.get(configured_plan, configured_plan)
        if plan not in result or not isinstance(values, dict):
            raise ValueError(f"Invalid plan quota configuration for {configured_plan!r}")
        for meter, value in values.items():
            if meter not in METER_UNITS:
                raise ValueError(f"Unknown usage meter {meter!r}")
            if value is None:
                result[plan][meter] = None
                continue
            try:
                amount = Decimal(str(value))
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(f"Quota for {plan}.{meter} must be a non-negative number or null") from exc
            if not amount.is_finite() or amount < 0 or amount > Decimal("1e18"):
                raise ValueError(f"Quota for {plan}.{meter} must be a finite non-negative number")
            result[plan][meter] = amount
    return result


def normalize_period(period: str | None) -> tuple[str, datetime, datetime]:
    if period is None:
        period = datetime.now(timezone.utc).strftime("%Y-%m")
    if not isinstance(period, str) or not _PERIOD_RE.fullmatch(period):
        raise ValueError("period must use YYYY-MM format")
    year, month = (int(part) for part in period.split("-"))
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return period, start, end


def sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, str]:
    if not metadata:
        return {}
    if not isinstance(metadata, dict) or len(metadata) > len(_METADATA_KEYS):
        raise ValueError("metadata may contain at most five approved keys")
    cleaned: dict[str, str] = {}
    for key, value in metadata.items():
        if key not in _METADATA_KEYS:
            raise ValueError(f"metadata key {key!r} is not allowed")
        if not isinstance(value, str) or len(value) > 100:
            raise ValueError(f"metadata value for {key!r} must be a string of at most 100 characters")
        if not _METADATA_VALUE_RE.fullmatch(value):
            raise ValueError(f"metadata value for {key!r} contains unsupported characters")
        cleaned[key] = value
    return cleaned


def decimal_text(value: Decimal | int | float | None) -> str | None:
    if value is None:
        return None
    number = Decimal(str(value)).normalize()
    return format(number, "f")


def build_usage_summary(
    db: Session,
    *,
    org_id: str,
    plan_name: str,
    period: str | None,
    plan_quotas: dict[str, dict[str, Decimal | None]],
) -> dict[str, Any]:
    period_name, start, end = normalize_period(period)
    rows = db.execute(
        select(UsageEvent.meter_name, func.sum(UsageEvent.quantity), func.count(UsageEvent.id))
        .where(
            UsageEvent.org_id == org_id,
            UsageEvent.occurred_at >= start,
            UsageEvent.occurred_at < end,
        )
        .group_by(UsageEvent.meter_name)
    ).all()
    totals = {name: (Decimal("0"), 0) for name in METER_UNITS}
    for meter_name, quantity, count in rows:
        if meter_name in totals:
            totals[meter_name] = (Decimal(str(quantity or 0)), int(count or 0))

    plan_name = LEGACY_PLAN_NAMES.get(plan_name, plan_name)
    quotas = plan_quotas.get(plan_name, plan_quotas["Base"])
    items: list[dict[str, Any]] = []
    for meter_name, unit in METER_UNITS.items():
        used, event_count = totals[meter_name]
        limit = quotas.get(meter_name)
        remaining = None if limit is None else max(Decimal("0"), limit - used)
        percent = None if limit is None or limit == 0 else round(float(used / limit * 100), 2)
        items.append({
            "meter_name": meter_name,
            "unit": unit,
            "used": decimal_text(used),
            "limit": decimal_text(limit),
            "remaining": decimal_text(remaining),
            "utilization_percent": percent,
            "exceeded": False if limit is None else used > limit,
            "event_count": event_count,
        })
    return {
        "org_id": org_id,
        "period": period_name,
        "plan": plan_name,
        "meters": items,
        "event_count": sum(item["event_count"] for item in items),
        "quota_policy": "configured_monthly_advisory_limits",
    }


def check_quota(summary: dict[str, Any], meter_name: str, requested: Decimal) -> dict[str, Any]:
    meter = next((item for item in summary["meters"] if item["meter_name"] == meter_name), None)
    if meter is None:
        raise ValueError("Unknown usage meter")
    used = Decimal(meter["used"])
    limit = None if meter["limit"] is None else Decimal(meter["limit"])
    projected = used + requested
    remaining = None if limit is None else max(Decimal("0"), limit - used)
    return {
        "org_id": summary["org_id"],
        "period": summary["period"],
        "meter_name": meter_name,
        "allowed": True if limit is None else projected <= limit,
        "current_usage": decimal_text(used),
        "requested_quantity": decimal_text(requested),
        "projected_usage": decimal_text(projected),
        "limit": decimal_text(limit),
        "remaining_before_request": decimal_text(remaining),
        "enforcement": "advisory_preflight_only",
    }
