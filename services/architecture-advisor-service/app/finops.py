from __future__ import annotations

import calendar
import csv
import hashlib
import hmac
import io
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from platform_common.auth import get_current_user
from app.db import (
    FinOpsAuditEvent,
    FinOpsBudget,
    FinOpsSignal,
    FinOpsSpendLineItem,
    FinOpsSpendObservation,
    utcnow,
)
from app.schemas import FinOpsBudgetCreate, FinOpsBudgetUpdate, FinOpsDailySpendImport, FinOpsChangeImpactRequest

RoleChecker = Callable[[str, str], str | None]


def _today(app: FastAPI) -> date:
    """Return the FinOps reporting date, with a test seam and strict validation."""
    provider = getattr(app.state, "finops_today_provider", date.today)
    current = provider()
    if isinstance(current, datetime):
        current = current.date()
    if not isinstance(current, date):
        raise RuntimeError("The FinOps reporting date provider must return a date")
    return current


def month_bounds(day: date) -> tuple[date, date, int]:
    start = day.replace(day=1)
    last_day = calendar.monthrange(day.year, day.month)[1]
    return start, start.replace(day=last_day), last_day


def _as_float(value: Decimal | int | float | None) -> float | None:
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _csv_safe_text(value: object | None) -> str:
    """Neutralize spreadsheet formula prefixes in untrusted textual CSV cells.

    Numeric spend columns are serialized separately and intentionally retain their
    sign. This helper is only for user-controlled text fields.
    """
    text_value = "" if value is None else str(value)
    significant = text_value.lstrip(" \t\r\n")
    if significant.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text_value
    return text_value


def _role(app: FastAPI, org_id: str, user: dict) -> str:
    role = app.state.role_checker(org_id, user["sub"])
    if role is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return role


def _require_finops(app: FastAPI, org_id: str, user: dict, feature: str = "finops_dashboard") -> dict:
    if not app.state.membership_checker(org_id, user["sub"]):
        raise HTTPException(status_code=404, detail="Organization not found")
    entitlement = app.state.entitlement_checker(org_id)
    if not entitlement.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if not entitlement.get("features", {}).get(feature, False):
        raise HTTPException(status_code=403, detail=f"The {feature.replace('_', ' ')} feature is not included in this workspace plan")
    return entitlement


def _require_finops_manager(app: FastAPI, org_id: str, user: dict, feature: str) -> str:
    _require_finops(app, org_id, user, feature)
    role = _role(app, org_id, user)
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Only an organization owner or admin can change FinOps policies")
    return role


def _audit(db: Session, org_id: str, actor: str, event_type: str, resource_id: str | None, details: dict) -> None:
    db.add(FinOpsAuditEvent(
        id=str(uuid.uuid4()), org_id=org_id, actor_sub=actor, event_type=event_type,
        resource_id=resource_id, details_json=details, created_at=utcnow(),
    ))


def _budget_observations(db: Session, budget: FinOpsBudget, start: date, end: date) -> list[FinOpsSpendObservation]:
    query = select(FinOpsSpendObservation).where(
        FinOpsSpendObservation.org_id == budget.org_id,
        FinOpsSpendObservation.provider == budget.provider,
        FinOpsSpendObservation.currency == budget.currency,
        FinOpsSpendObservation.observed_on >= start,
        FinOpsSpendObservation.observed_on <= end,
    )
    if budget.account_id:
        query = query.where(FinOpsSpendObservation.account_id == budget.account_id)
    if budget.region:
        query = query.where(FinOpsSpendObservation.region == budget.region)
    return db.scalars(query.order_by(FinOpsSpendObservation.observed_on)).all()


def _budget_metrics(db: Session, budget: FinOpsBudget, today: date) -> dict:
    start, _month_end, days_in_month = month_bounds(today)
    observations = _budget_observations(db, budget, start, today)
    actual = sum((Decimal(row.total_amount) for row in observations), Decimal("0"))
    used_days = len({row.observed_on for row in observations})
    forecast = None
    try:
        minimum_days = max(3, min(30, int(os.getenv("FINOPS_FORECAST_MIN_DAYS", "7"))))
    except Exception:
        minimum_days = 7
    if used_days >= minimum_days:
        forecast = (actual / Decimal(used_days) * Decimal(days_in_month)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    limit = Decimal(budget.monthly_limit)
    percent = (actual / limit * Decimal("100")) if limit else Decimal("0")
    return {
        "actual_month_to_date": _as_float(actual),
        "monthly_limit": _as_float(limit),
        "percent_used": _as_float(percent),
        "forecast_month_end": _as_float(forecast),
        "forecast_over_limit": bool(forecast is not None and forecast > limit),
        "currency": budget.currency,
        "observed_days": used_days,
        "forecast_minimum_days": minimum_days,
        "period_start": start.isoformat(),
        "period_end": today.isoformat(),
        "days_in_month": days_in_month,
    }


def _refresh_signal(signal: FinOpsSignal, *, severity: str, title: str, summary: str, details: dict) -> None:
    """Refresh evidence without losing an acknowledgement; reopen resolved alerts."""
    signal.severity = severity
    signal.title = title
    signal.summary = summary
    signal.details_json = details
    if signal.status == "resolved":
        signal.status = "open"
        signal.acknowledged_at = None
        signal.acknowledged_by_sub = None


def _create_signal(db: Session, *, org_id: str, signal_type: str, severity: str, title: str,
                   summary: str, fingerprint: str, details: dict) -> bool:
    existing = db.scalar(select(FinOpsSignal).where(
        FinOpsSignal.org_id == org_id, FinOpsSignal.fingerprint == fingerprint
    ).with_for_update())
    if existing is not None:
        _refresh_signal(existing, severity=severity, title=title, summary=summary, details=details)
        return False

    signal = FinOpsSignal(
        id=str(uuid.uuid4()), org_id=org_id, signal_type=signal_type, severity=severity,
        title=title, summary=summary, fingerprint=fingerprint, details_json=details,
        status="open", created_at=utcnow(),
    )
    try:
        # A duplicate fingerprint can be created by two simultaneous imports. Isolate
        # that unique-key race in a savepoint so it does not roll back the spend ledger.
        with db.begin_nested():
            db.add(signal)
            db.flush()
        return True
    except IntegrityError:
        existing = db.scalar(select(FinOpsSignal).where(
            FinOpsSignal.org_id == org_id, FinOpsSignal.fingerprint == fingerprint
        ).with_for_update())
        if existing is None:
            raise
        _refresh_signal(existing, severity=severity, title=title, summary=summary, details=details)
        return False


def _resolve_stale_budget_signals(
    db: Session, budget: FinOpsBudget, period_key: str, active_fingerprints: set[str], reason: str
) -> None:
    """Resolve current-period budget alerts whose triggering condition no longer holds."""
    rows = db.scalars(select(FinOpsSignal).where(
        FinOpsSignal.org_id == budget.org_id,
        FinOpsSignal.signal_type.in_(("budget_threshold", "budget_forecast")),
        FinOpsSignal.status.in_(("open", "acknowledged")),
    ).with_for_update()).all()
    resolved_at = _iso(utcnow())
    for signal in rows:
        details = signal.details_json or {}
        if details.get("budget_id") != budget.id or details.get("period") != period_key:
            continue
        if signal.fingerprint in active_fingerprints:
            continue
        signal.status = "resolved"
        signal.details_json = {
            **details,
            "resolution_reason": reason,
            "resolved_at": resolved_at,
        }


def _evaluate_budgets(db: Session, org_id: str, provider: str, account_id: str, today: date) -> None:
    budgets = db.scalars(select(FinOpsBudget).where(
        FinOpsBudget.org_id == org_id, FinOpsBudget.provider == provider
    )).all()
    period_key = f"{today.year:04d}-{today.month:02d}"
    for budget in budgets:
        if budget.account_id and budget.account_id != account_id:
            continue
        if not budget.active:
            _resolve_stale_budget_signals(db, budget, period_key, set(), "budget_inactive")
            continue

        metrics = _budget_metrics(db, budget, today)
        actual = Decimal(str(metrics["actual_month_to_date"]))
        limit = Decimal(budget.monthly_limit)
        active_fingerprints: set[str] = set()
        for threshold in budget.thresholds_pct:
            fingerprint = f"budget:{budget.id}:{period_key}:{int(threshold)}"
            required = limit * Decimal(int(threshold)) / Decimal("100")
            if actual >= required:
                active_fingerprints.add(fingerprint)
                _create_signal(
                    db, org_id=org_id, signal_type="budget_threshold",
                    severity="critical" if int(threshold) >= 100 else "warning",
                    title=f"{budget.name}: {threshold}% of monthly budget reached",
                    summary=f"Month-to-date spend is {budget.currency} {actual:.2f}, against a monthly limit of {budget.currency} {limit:.2f}.",
                    fingerprint=fingerprint,
                    details={"budget_id": budget.id, "budget_name": budget.name, "provider": provider,
                             "currency": budget.currency, "actual_month_to_date": str(actual),
                             "monthly_limit": str(limit), "threshold_pct": int(threshold),
                             "period": period_key, "account_id": budget.account_id or account_id},
                )

        if metrics["forecast_over_limit"]:
            projected = Decimal(str(metrics["forecast_month_end"]))
            fingerprint = f"forecast:{budget.id}:{period_key}"
            active_fingerprints.add(fingerprint)
            _create_signal(
                db, org_id=org_id, signal_type="budget_forecast", severity="warning",
                title=f"{budget.name}: forecast exceeds monthly budget",
                summary=f"Based on {metrics['observed_days']} observed days, month-end spend projects to {budget.currency} {projected:.2f} against a {budget.currency} {limit:.2f} budget.",
                fingerprint=fingerprint,
                details={"budget_id": budget.id, "budget_name": budget.name, "currency": budget.currency,
                         "forecast_month_end": str(projected), "monthly_limit": str(limit),
                         "observed_days": metrics["observed_days"], "period": period_key},
            )

        _resolve_stale_budget_signals(
            db, budget, period_key, active_fingerprints, "budget_conditions_no_longer_met"
        )

def _detect_daily_anomaly(db: Session, observation: FinOpsSpendObservation) -> None:
    previous = db.scalars(select(FinOpsSpendObservation).where(
        FinOpsSpendObservation.org_id == observation.org_id,
        FinOpsSpendObservation.provider == observation.provider,
        FinOpsSpendObservation.account_id == observation.account_id,
        FinOpsSpendObservation.region == observation.region,
        FinOpsSpendObservation.currency == observation.currency,
        FinOpsSpendObservation.observed_on < observation.observed_on,
    ).order_by(desc(FinOpsSpendObservation.observed_on)).limit(7)).all()
    if len(previous) < 7:
        return
    average = sum((Decimal(row.total_amount) for row in previous), Decimal("0")) / Decimal(len(previous))
    current = Decimal(observation.total_amount)
    try:
        multiplier = max(Decimal("1.5"), Decimal(os.getenv("FINOPS_ANOMALY_MULTIPLIER", "2.0")))
    except Exception:
        multiplier = Decimal("2.0")
    if average <= 0 or current <= average * multiplier:
        return
    delta = (current - average).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    _create_signal(
        db, org_id=observation.org_id, signal_type="spend_anomaly", severity="warning",
        title=f"Unusual daily spend in {observation.provider.upper()} account {observation.account_id}",
        summary=f"Spend on {observation.observed_on.isoformat()} was {current:.2f} {observation.currency}, above {multiplier}× the previous seven observed-day average of {average:.2f}. Investigate usage groups, tags and recent changes.",
        fingerprint=f"anomaly:{observation.provider}:{observation.account_id}:{observation.region}:{observation.observed_on.isoformat()}",
        details={"provider": observation.provider, "account_id": observation.account_id,
                 "region": observation.region, "currency": observation.currency,
                 "observed_on": observation.observed_on.isoformat(), "actual": str(current),
                 "trailing_average": str(average), "multiplier": str(multiplier), "delta": str(delta)},
    )


def _signal_json(signal: FinOpsSignal) -> dict:
    return {
        "id": signal.id, "type": signal.signal_type, "severity": signal.severity,
        "title": signal.title, "summary": signal.summary, "status": signal.status,
        "details": signal.details_json, "created_at": _iso(signal.created_at),
        "acknowledged_at": _iso(signal.acknowledged_at),
    }


def _budget_json(db: Session, budget: FinOpsBudget, today: date) -> dict:
    return {
        "id": budget.id, "org_id": budget.org_id, "name": budget.name,
        "provider": budget.provider, "account_id": budget.account_id, "region": budget.region,
        "currency": budget.currency, "monthly_limit": _as_float(Decimal(budget.monthly_limit)),
        "thresholds_pct": budget.thresholds_pct, "active": budget.active,
        "created_at": _iso(budget.created_at), "updated_at": _iso(budget.updated_at),
        **_budget_metrics(db, budget, today),
    }


def _build_overview(db: Session, org_id: str, today: date) -> dict:
    start, month_end, days_in_month = month_bounds(today)
    observations = db.scalars(select(FinOpsSpendObservation).where(
        FinOpsSpendObservation.org_id == org_id,
        FinOpsSpendObservation.observed_on >= start,
        FinOpsSpendObservation.observed_on <= today,
    ).order_by(FinOpsSpendObservation.observed_on)).all()
    spend_currency: dict[str, Decimal] = {}
    spend_provider_currency: dict[tuple[str, str], Decimal] = {}
    day_totals: dict[tuple[str, str, date], Decimal] = {}
    service_totals: dict[tuple[str, str, str], Decimal] = {}
    for row in observations:
        amount = Decimal(row.total_amount)
        spend_currency[row.currency] = spend_currency.get(row.currency, Decimal("0")) + amount
        spend_provider_currency[(row.provider, row.currency)] = spend_provider_currency.get((row.provider, row.currency), Decimal("0")) + amount
        day_key = (row.provider, row.currency, row.observed_on)
        day_totals[day_key] = day_totals.get(day_key, Decimal("0")) + amount
        for line in row.line_items:
            key = (row.provider, row.currency, line.service_code)
            service_totals[key] = service_totals.get(key, Decimal("0")) + Decimal(line.amount)
    totals = [{"currency": currency, "actual_month_to_date": _as_float(amount)} for currency, amount in sorted(spend_currency.items())]
    provider_totals = [{"provider": provider, "currency": currency, "actual_month_to_date": _as_float(amount)}
                       for (provider, currency), amount in sorted(spend_provider_currency.items())]
    daily = [{"provider": provider, "currency": currency, "date": day.isoformat(), "amount": _as_float(amount)}
             for (provider, currency, day), amount in sorted(day_totals.items(), key=lambda item: item[0][2])]
    service_breakdown = [{"provider": provider, "currency": currency, "service_code": service,
                          "amount": _as_float(amount)}
                         for (provider, currency, service), amount in sorted(service_totals.items(), key=lambda item: item[1], reverse=True)]
    budgets = db.scalars(select(FinOpsBudget).where(FinOpsBudget.org_id == org_id).order_by(FinOpsBudget.created_at)).all()
    budget_items = [_budget_json(db, budget, today) for budget in budgets]
    signals = db.scalars(select(FinOpsSignal).where(FinOpsSignal.org_id == org_id).order_by(desc(FinOpsSignal.created_at)).limit(100)).all()
    last_import = max((row.imported_at for row in observations), default=None)
    observed_dates = len({row.observed_on for row in observations})
    recommendations = []
    for budget in budget_items:
        if budget["active"] and budget["forecast_over_limit"]:
            recommendations.append({
                "id": f"budget-forecast:{budget['id']}", "type": "budget_guardrail", "priority": "high",
                "title": f"Review spend trajectory for {budget['name']}",
                "basis": f"Current projection is {budget['currency']} {budget['forecast_month_end']:.2f} vs budget {budget['currency']} {budget['monthly_limit']:.2f}.",
                "action": "Inspect the largest service groups and recent deployment or usage changes. Adjust workloads only after a reviewed change plan.",
                "estimated_savings": None,
            })
    for (provider, currency), total in spend_provider_currency.items():
        services = [(service, amount) for (p, c, service), amount in service_totals.items() if p == provider and c == currency]
        if total > 0 and services:
            service, amount = max(services, key=lambda item: item[1])
            share = amount / total * Decimal("100")
            if share >= 40:
                recommendations.append({
                    "id": f"concentration:{provider}:{currency}:{service}", "type": "spend_concentration", "priority": "medium",
                    "title": f"Review concentrated {service} spend",
                    "basis": f"{service} accounts for {share:.1f}% of observed {provider.upper()} spend in {currency} this month.",
                    "action": "Break this service down by usage type, resource tags and region before choosing an optimization. This signal does not assert idle capacity or guaranteed savings.",
                    "estimated_savings": None,
                })
    for signal in signals:
        if signal.signal_type == "spend_anomaly" and signal.status == "open":
            recommendations.append({
                "id": f"signal:{signal.id}", "type": "spend_anomaly", "priority": "medium",
                "title": signal.title, "basis": signal.summary,
                "action": "Review provider cost dimensions, tags and recent infrastructure changes. No automatic resource mutation is performed.",
                "estimated_savings": None,
            })
    return {
        "org_id": org_id,
        "period": {"start": start.isoformat(), "observed_through": today.isoformat(), "month_end": month_end.isoformat(), "days_in_month": days_in_month},
        "actual_spend_by_currency": totals,
        "actual_spend_by_provider": provider_totals,
        "daily_trend": daily,
        "service_breakdown": service_breakdown,
        "budgets": budget_items,
        "signals": [_signal_json(signal) for signal in signals],
        "recommendations": recommendations,
        "data_coverage": {
            "observed_days": observed_dates, "observation_count": len(observations),
            "last_imported_at": _iso(last_import),
            "forecast_minimum_days": max(3, min(30, int(os.getenv("FINOPS_FORECAST_MIN_DAYS", "7")))),
            "message": "Spend visibility is based only on imported, source-labelled daily observations. Missing days are not assumed to be zero; forecasts are withheld from each budget until seven days have been observed.",
        },
    }


def register_finops_routes(app: FastAPI) -> None:
    @app.post("/v1/internal/finops/change-impact")
    def internal_finops_change_impact(
        payload: FinOpsChangeImpactRequest,
        x_internal_service_key: str = Header(default="", alias="X-Internal-Service-Key"),
    ) -> dict:
        expected_key = getattr(app.state, "_finops_internal_service_key", "") or os.getenv("INTERNAL_SERVICE_KEY", "")
        if not expected_key or len(expected_key) < 16 or not hmac.compare_digest(expected_key, x_internal_service_key):
            raise HTTPException(status_code=401, detail="Valid internal service authentication is required")
        today = _today(app)
        with app.state.session_factory() as db:
            candidates = db.scalars(select(FinOpsBudget).where(
                FinOpsBudget.org_id == payload.org_id,
                FinOpsBudget.provider == payload.provider,
                FinOpsBudget.currency == payload.currency,
                FinOpsBudget.active.is_(True),
            ).order_by(FinOpsBudget.created_at, FinOpsBudget.id)).all()
            budgets = [row for row in candidates if
                       (row.account_id is None or row.account_id == payload.account_id) and
                       (row.region is None or row.region == payload.region)]
            if not budgets:
                return {
                    "status": "no_budget_configured", "org_id": payload.org_id,
                    "provider": payload.provider, "currency": payload.currency,
                    "as_of": today.isoformat(), "budgets": [],
                    "message": "No active budget matches this organization, provider, account, region and currency. The change can proceed only under the organization's no-budget policy.",
                    "estimate_source": "customer_declared",
                }
            results = []
            over_budget = False
            for budget in budgets:
                metrics = _budget_metrics(db, budget, today)
                actual = Decimal(str(metrics["actual_month_to_date"] or 0))
                forecast_value = metrics.get("forecast_month_end")
                baseline = Decimal(str(forecast_value)) if forecast_value is not None else actual
                projected = (baseline + payload.monthly_cost_delta).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                limit = Decimal(str(budget.monthly_limit))
                is_over = projected > limit
                over_budget = over_budget or is_over
                results.append({
                    "budget_id": budget.id, "name": budget.name,
                    "monthly_limit": _as_float(limit), "actual_month_to_date": metrics["actual_month_to_date"],
                    "forecast_month_end": metrics["forecast_month_end"],
                    "forecast_available": forecast_value is not None,
                    "projected_month_end_with_change": _as_float(projected),
                    "monthly_cost_delta": _as_float(payload.monthly_cost_delta),
                    "currency": budget.currency, "period_start": metrics["period_start"],
                    "period_end": metrics["period_end"], "status": "over_budget" if is_over else "within_budget",
                })
            return {
                "status": "over_budget" if over_budget else "within_budget",
                "org_id": payload.org_id, "provider": payload.provider,
                "account_id": payload.account_id, "region": payload.region,
                "currency": payload.currency, "as_of": today.isoformat(),
                "budgets": results,
                "message": "At least one matching budget would be exceeded by the declared monthly cost delta." if over_budget else "The declared monthly cost delta remains within all matching active budgets.",
                "estimate_source": "customer_declared",
                "disclaimer": "This is a planning estimate using imported spend observations; it is not a cloud-provider quote or guaranteed bill.",
            }

    @app.get("/v1/finops/overview")
    def finops_overview(org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_dashboard")
        with app.state.session_factory() as db:
            return _build_overview(db, org_id, _today(app))

    @app.get("/v1/finops/budgets")
    def list_budgets(org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_budgets")
        with app.state.session_factory() as db:
            rows = db.scalars(select(FinOpsBudget).where(FinOpsBudget.org_id == org_id).order_by(FinOpsBudget.created_at)).all()
            return {"items": [_budget_json(db, row, _today(app)) for row in rows], "count": len(rows)}

    @app.post("/v1/finops/budgets", status_code=201)
    def create_budget(payload: FinOpsBudgetCreate, user: dict = Depends(get_current_user)) -> dict:
        _require_finops_manager(app, payload.org_id, user, "finops_budgets")
        now = utcnow()
        row = FinOpsBudget(
            id=str(uuid.uuid4()), org_id=payload.org_id, name=payload.name.strip(), provider=payload.provider,
            account_id=payload.account_id, region=payload.region, currency=payload.currency,
            monthly_limit=payload.monthly_limit, thresholds_pct=payload.thresholds_pct, active=True,
            created_by_sub=user["sub"], created_at=now, updated_at=now,
        )
        with app.state.session_factory() as db:
            db.add(row)
            db.flush()
            today = _today(app)
            start, _month_end, _days = month_bounds(today)
            accounts = [row.account_id] if row.account_id else db.scalars(select(FinOpsSpendObservation.account_id).where(
                FinOpsSpendObservation.org_id == row.org_id, FinOpsSpendObservation.provider == row.provider,
                FinOpsSpendObservation.observed_on >= start,
            ).distinct()).all()
            for account in accounts:
                _evaluate_budgets(db, row.org_id, row.provider, account, today)
            _audit(db, payload.org_id, user["sub"], "budget.created", row.id,
                   {"provider": row.provider, "currency": row.currency, "monthly_limit": str(row.monthly_limit)})
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="A budget with this name already exists in the workspace") from exc
            db.refresh(row)
            return _budget_json(db, row, _today(app))

    @app.patch("/v1/finops/budgets/{budget_id}")
    def update_budget(budget_id: str, payload: FinOpsBudgetUpdate,
                      org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops_manager(app, org_id, user, "finops_budgets")
        changes = payload.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="Provide at least one budget field to update")
        with app.state.session_factory() as db:
            row = db.scalar(select(FinOpsBudget).where(FinOpsBudget.id == budget_id, FinOpsBudget.org_id == org_id).with_for_update())
            if row is None:
                raise HTTPException(status_code=404, detail="Budget not found")
            if "name" in changes and changes["name"] is not None:
                row.name = changes["name"].strip()
            if "monthly_limit" in changes and changes["monthly_limit"] is not None:
                row.monthly_limit = changes["monthly_limit"]
            if "thresholds_pct" in changes and changes["thresholds_pct"] is not None:
                row.thresholds_pct = changes["thresholds_pct"]
            if "active" in changes and changes["active"] is not None:
                row.active = changes["active"]
            row.updated_at = utcnow()
            db.flush()
            today = _today(app)
            start, _month_end, _days = month_bounds(today)
            accounts = [row.account_id] if row.account_id else db.scalars(select(FinOpsSpendObservation.account_id).where(
                FinOpsSpendObservation.org_id == row.org_id, FinOpsSpendObservation.provider == row.provider,
                FinOpsSpendObservation.observed_on >= start,
            ).distinct()).all()
            for account in accounts:
                _evaluate_budgets(db, row.org_id, row.provider, account, today)
            _audit(db, org_id, user["sub"], "budget.updated", row.id, {"changed_fields": sorted(changes)})
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="The budget name is already used in this workspace") from exc
            db.refresh(row)
            return _budget_json(db, row, _today(app))

    @app.post("/v1/finops/spend/daily", status_code=201)
    def import_daily_spend(payload: FinOpsDailySpendImport, user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, payload.org_id, user, "finops_actual_spend")
        role = _role(app, payload.org_id, user)
        if role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="Your organization role cannot import cost observations")
        max_age_days = max(30, min(800, int(os.getenv("FINOPS_MAX_IMPORT_AGE_DAYS", "400"))))
        if payload.observed_on < _today(app) - timedelta(days=max_age_days):
            raise HTTPException(status_code=422, detail=f"Spend observations older than {max_age_days} days are outside the accepted retention window")
        payload_data = payload.model_dump(mode="json")
        canonical = json.dumps(payload_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        checksum = hashlib.sha256(canonical).hexdigest()
        with app.state.session_factory() as db:
            row = db.scalar(select(FinOpsSpendObservation).where(
                FinOpsSpendObservation.org_id == payload.org_id,
                FinOpsSpendObservation.provider == payload.provider,
                FinOpsSpendObservation.account_id == payload.account_id,
                FinOpsSpendObservation.region == payload.region,
                FinOpsSpendObservation.observed_on == payload.observed_on,
            ).with_for_update())
            if row is not None and row.checksum_sha256 == checksum:
                return {"id": row.id, "status": "already_imported", "checksum_sha256": checksum,
                        "observation_date": row.observed_on.isoformat(), "total_amount": _as_float(row.total_amount)}
            now = utcnow()
            replaced = row is not None
            if row is None:
                row = FinOpsSpendObservation(
                    id=str(uuid.uuid4()), org_id=payload.org_id, provider=payload.provider,
                    account_id=payload.account_id, region=payload.region, observed_on=payload.observed_on,
                    currency=payload.currency, total_amount=payload.total_amount, source_name=payload.source_name,
                    source_reference=payload.source_reference, checksum_sha256=checksum,
                    imported_by_sub=user["sub"], imported_at=now,
                )
                db.add(row)
            else:
                if row.currency != payload.currency:
                    raise HTTPException(status_code=409, detail="A daily observation cannot change currency; correct the source export before re-importing")
                row.total_amount = payload.total_amount
                row.source_name = payload.source_name
                row.source_reference = payload.source_reference
                row.checksum_sha256 = checksum
                row.imported_by_sub = user["sub"]
                row.imported_at = now
                row.line_items.clear()
                # Flush orphan deletions before inserting replacement rows with the same
                # (observation_id, service_code) natural key.
                db.flush()
            row.line_items = [FinOpsSpendLineItem(
                id=str(uuid.uuid4()), service_code=item.service_code, amount=item.amount,
                usage_quantity=item.usage_quantity, usage_unit=item.usage_unit, tags_json=item.tags,
            ) for item in payload.line_items]
            _audit(db, payload.org_id, user["sub"], "spend.daily_imported" if not replaced else "spend.daily_replaced",
                   row.id, {"provider": payload.provider, "account_id": payload.account_id,
                           "region": payload.region, "observed_on": payload.observed_on.isoformat(),
                           "currency": payload.currency, "total_amount": str(payload.total_amount),
                           "checksum_sha256": checksum})
            try:
                db.flush()
                _evaluate_budgets(db, payload.org_id, payload.provider, payload.account_id, _today(app))
                _detect_daily_anomaly(db, row)
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="A concurrent spend import conflicted. Reload the daily observation and retry.") from exc
            return {"id": row.id, "status": "replaced" if replaced else "imported",
                    "checksum_sha256": checksum, "observation_date": row.observed_on.isoformat(),
                    "total_amount": _as_float(row.total_amount), "line_item_count": len(row.line_items)}

    @app.get("/v1/finops/spend")
    def list_spend(org_id: str = Query(min_length=3, max_length=128),
                   start_date: date | None = None, end_date: date | None = None,
                   provider: str | None = Query(default=None, pattern="^(aws|azure|gcp)$"),
                   user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_actual_spend")
        today = _today(app)
        start = start_date or (today.replace(day=1) - timedelta(days=365))
        end = end_date or today
        if start > end or (end - start).days > 400:
            raise HTTPException(status_code=422, detail="Spend query range must be ordered and no longer than 400 days")
        with app.state.session_factory() as db:
            query = select(FinOpsSpendObservation).where(
                FinOpsSpendObservation.org_id == org_id,
                FinOpsSpendObservation.observed_on >= start,
                FinOpsSpendObservation.observed_on <= end,
            )
            if provider:
                query = query.where(FinOpsSpendObservation.provider == provider)
            rows = db.scalars(query.order_by(desc(FinOpsSpendObservation.observed_on)).limit(5000)).all()
            return {"items": [{
                "id": row.id, "provider": row.provider, "account_id": row.account_id,
                "region": row.region, "observed_on": row.observed_on.isoformat(),
                "currency": row.currency, "total_amount": _as_float(row.total_amount),
                "source_name": row.source_name, "source_reference": row.source_reference,
                "checksum_sha256": row.checksum_sha256, "imported_at": _iso(row.imported_at),
                "line_items": [{"service_code": line.service_code, "amount": _as_float(line.amount),
                                "usage_quantity": _as_float(line.usage_quantity), "usage_unit": line.usage_unit,
                                "tags": line.tags_json} for line in row.line_items],
            } for row in rows], "count": len(rows), "start_date": start.isoformat(), "end_date": end.isoformat()}

    @app.get("/v1/finops/allocations")
    def finops_cost_allocations(
        org_id: str = Query(min_length=3, max_length=128),
        start_date: date | None = None,
        end_date: date | None = None,
        provider: str | None = Query(default=None, pattern="^(aws|azure|gcp)$"),
        group_by: str = Query(default="service", pattern="^(service|account|region|tag)$"),
        tag_key: str | None = Query(default=None, min_length=1, max_length=64),
        user: dict = Depends(get_current_user),
    ) -> JSONResponse:
        """Return tenant-scoped, read-only showback from reconciled spend line items.

        Amounts remain separated by provider and currency. Tag allocation is based
        only on provider-supplied line-item tags; missing values are reported as
        `(untagged)` rather than inferred or redistributed.
        """
        _require_finops(app, org_id, user, "finops_actual_spend")
        if group_by == "tag":
            if not tag_key:
                raise HTTPException(status_code=422, detail="tag_key is required when group_by=tag")
            if tag_key != tag_key.strip() or any(ord(char) < 32 or ord(char) == 127 for char in tag_key):
                raise HTTPException(status_code=422, detail="tag_key must be a printable tag name without surrounding whitespace")
        elif tag_key is not None:
            raise HTTPException(status_code=422, detail="tag_key can only be provided when group_by=tag")

        today = _today(app)
        start = start_date or today.replace(day=1)
        end = end_date or today
        if start > end or (end - start).days > 400:
            raise HTTPException(status_code=422, detail="Allocation report range must be ordered and no longer than 400 days")

        try:
            max_line_items = max(1, min(100000, int(os.getenv("FINOPS_ALLOCATION_MAX_LINE_ITEMS", "50000"))))
        except (TypeError, ValueError):
            max_line_items = 50000

        with app.state.session_factory() as db:
            filters = [
                FinOpsSpendObservation.org_id == org_id,
                FinOpsSpendObservation.observed_on >= start,
                FinOpsSpendObservation.observed_on <= end,
            ]
            if provider:
                filters.append(FinOpsSpendObservation.provider == provider)

            statement = select(
                FinOpsSpendObservation.id.label("observation_id"),
                FinOpsSpendObservation.provider.label("provider"),
                FinOpsSpendObservation.account_id.label("account_id"),
                FinOpsSpendObservation.region.label("region"),
                FinOpsSpendObservation.currency.label("currency"),
                FinOpsSpendObservation.observed_on.label("observed_on"),
                FinOpsSpendObservation.total_amount.label("observation_total"),
                FinOpsSpendLineItem.service_code.label("service_code"),
                FinOpsSpendLineItem.amount.label("line_amount"),
                FinOpsSpendLineItem.tags_json.label("tags"),
            ).join(
                FinOpsSpendLineItem,
                FinOpsSpendLineItem.observation_id == FinOpsSpendObservation.id,
            ).where(*filters).order_by(
                FinOpsSpendObservation.observed_on,
                FinOpsSpendObservation.provider,
                FinOpsSpendObservation.account_id,
                FinOpsSpendLineItem.service_code,
            ).limit(max_line_items + 1)
            records = db.execute(statement).all()
            if len(records) > max_line_items:
                raise HTTPException(
                    status_code=413,
                    detail=f"Allocation report exceeds the {max_line_items} line-item limit; narrow the date range or provider filter",
                )
            line_item_count = len(records)
            observation_count = len({record.observation_id for record in records})

            groups: dict[tuple[str, str, str], Decimal] = {}
            observation_totals: dict[str, tuple[str, Decimal]] = {}
            observed_dates: set[date] = set()
            for record in records:
                observation_totals.setdefault(
                    record.observation_id,
                    (record.currency, Decimal(record.observation_total)),
                )
                observed_dates.add(record.observed_on)
                if group_by == "service":
                    dimension_value = record.service_code
                elif group_by == "account":
                    dimension_value = record.account_id
                elif group_by == "region":
                    dimension_value = record.region
                else:
                    tag_value = (record.tags or {}).get(tag_key)
                    dimension_value = tag_value if isinstance(tag_value, str) and tag_value.strip() else "(untagged)"
                    # Legacy observations may predate the v0.42 tag-size validator.
                    # Keep their report labels bounded without merging distinct values.
                    if len(dimension_value) > 256:
                        suffix = hashlib.sha256(dimension_value.encode("utf-8")).hexdigest()[:12]
                        dimension_value = f"{dimension_value[:240]}…#{suffix}"

                group_key = (record.provider, record.currency, dimension_value)
                groups[group_key] = groups.get(group_key, Decimal("0")) + Decimal(record.line_amount)

            actual_by_currency: dict[str, Decimal] = {}
            for currency_code, amount in observation_totals.values():
                actual_by_currency[currency_code] = actual_by_currency.get(currency_code, Decimal("0")) + amount

            allocated_by_currency: dict[str, Decimal] = {}
            for (_provider, currency_code, _dimension), amount in groups.items():
                allocated_by_currency[currency_code] = allocated_by_currency.get(currency_code, Decimal("0")) + amount

            all_currencies = sorted(set(actual_by_currency) | set(allocated_by_currency))
            currency_reconciliation = [{
                "currency": currency_code,
                "actual_spend": _as_float(actual_by_currency.get(currency_code, Decimal("0"))),
                "line_item_allocated": _as_float(allocated_by_currency.get(currency_code, Decimal("0"))),
                "reconciliation_delta": _as_float(
                    actual_by_currency.get(currency_code, Decimal("0")) - allocated_by_currency.get(currency_code, Decimal("0"))
                ),
            } for currency_code in all_currencies]

            group_items = [{
                "provider": group_provider,
                "currency": currency_code,
                "dimension_value": dimension_value,
                "amount": _as_float(amount),
            } for (group_provider, currency_code, dimension_value), amount in sorted(
                groups.items(), key=lambda item: (-item[1], item[0][0], item[0][1], item[0][2])
            )]

            response_body = {
                "org_id": org_id,
                "group_by": group_by,
                "tag_key": tag_key if group_by == "tag" else None,
                "provider_filter": provider,
                "period": {"start": start.isoformat(), "end": end.isoformat()},
                "observation_count": observation_count,
                "line_item_count": line_item_count,
                "observed_days": len(observed_dates),
                "groups": group_items,
                "currency_reconciliation": currency_reconciliation,
                "methodology": (
                    "Actual imported line-item amounts only. Results are grouped independently by provider and currency. "
                    "Tag reports use the requested source tag; missing or blank values are shown as (untagged). "
                    "No currency conversion, estimated allocation, or resource mutation is performed."
                ),
            }
            _audit(db, org_id, user["sub"], "spend.allocation_reported", None, {
                "group_by": group_by,
                "tag_key": tag_key if group_by == "tag" else None,
                "provider": provider,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "observation_count": observation_count,
                "line_item_count": line_item_count,
                "group_count": len(group_items),
                "currency_count": len(currency_reconciliation),
            })
            db.commit()
            return JSONResponse(
                content=response_body,
                headers={
                    "Cache-Control": "no-store, max-age=0",
                    "Pragma": "no-cache",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    @app.get("/v1/finops/spend/export.csv")
    def export_spend_csv(
        org_id: str = Query(min_length=3, max_length=128),
        start_date: date | None = None,
        end_date: date | None = None,
        provider: str | None = Query(default=None, pattern="^(aws|azure|gcp)$"),
        user: dict = Depends(get_current_user),
    ) -> Response:
        """Export tenant-scoped daily spend with explicit bounds and an audit event."""
        _require_finops(app, org_id, user, "finops_actual_spend")
        today = _today(app)
        start = start_date or (today.replace(day=1) - timedelta(days=365))
        end = end_date or today
        if start > end or (end - start).days > 400:
            raise HTTPException(status_code=422, detail="Spend export range must be ordered and no longer than 400 days")

        try:
            max_observations = max(1, min(5000, int(os.getenv("FINOPS_EXPORT_MAX_OBSERVATIONS", "5000"))))
        except (TypeError, ValueError):
            max_observations = 5000
        try:
            max_line_items = max(1, min(100000, int(os.getenv("FINOPS_EXPORT_MAX_LINE_ITEMS", "50000"))))
        except (TypeError, ValueError):
            max_line_items = 50000

        with app.state.session_factory() as db:
            filters = [
                FinOpsSpendObservation.org_id == org_id,
                FinOpsSpendObservation.observed_on >= start,
                FinOpsSpendObservation.observed_on <= end,
            ]
            if provider:
                filters.append(FinOpsSpendObservation.provider == provider)

            # Check row/line limits with COUNT queries before loading child objects. This
            # prevents a wide export from materializing millions of ORM line items.
            observation_count = db.scalar(
                select(func.count()).select_from(FinOpsSpendObservation).where(*filters)
            ) or 0
            if observation_count > max_observations:
                raise HTTPException(
                    status_code=413,
                    detail=f"Export exceeds the {max_observations} daily-observation limit; narrow the date range or provider filter",
                )
            line_item_count = db.scalar(
                select(func.count()).select_from(FinOpsSpendLineItem).join(
                    FinOpsSpendObservation,
                    FinOpsSpendObservation.id == FinOpsSpendLineItem.observation_id,
                ).where(*filters)
            ) or 0
            if line_item_count > max_line_items:
                raise HTTPException(
                    status_code=413,
                    detail=f"Export exceeds the {max_line_items} line-item limit; narrow the date range or provider filter",
                )

            rows = db.scalars(select(FinOpsSpendObservation).options(
                selectinload(FinOpsSpendObservation.line_items)
            ).where(*filters).order_by(
                FinOpsSpendObservation.observed_on,
                FinOpsSpendObservation.provider,
                FinOpsSpendObservation.account_id,
                FinOpsSpendObservation.region,
            )).all()

            output = io.StringIO(newline="")
            writer = csv.writer(output, lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL)
            writer.writerow((
                "org_id", "provider", "account_id", "region", "observed_on", "currency",
                "total_amount", "line_items_json", "source_name", "source_reference",
                "checksum_sha256", "imported_by_sub", "imported_at",
            ))
            for row in rows:
                line_items = [{
                    "service_code": line.service_code,
                    "amount": str(line.amount),
                    "usage_quantity": str(line.usage_quantity) if line.usage_quantity is not None else None,
                    "usage_unit": line.usage_unit,
                    "tags": line.tags_json or {},
                } for line in row.line_items]
                writer.writerow((
                    _csv_safe_text(row.org_id),
                    _csv_safe_text(row.provider),
                    _csv_safe_text(row.account_id),
                    _csv_safe_text(row.region),
                    row.observed_on.isoformat(),
                    _csv_safe_text(row.currency),
                    str(row.total_amount),
                    json.dumps(line_items, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
                    _csv_safe_text(row.source_name),
                    _csv_safe_text(row.source_reference),
                    row.checksum_sha256,
                    _csv_safe_text(row.imported_by_sub),
                    _iso(row.imported_at) or "",
                ))

            _audit(db, org_id, user["sub"], "spend.exported", None, {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "provider": provider,
                "observation_count": observation_count,
                "line_item_count": line_item_count,
                "format": "csv",
            })
            db.commit()

            filename = f"byoc-finops-spend-{start.isoformat()}-to-{end.isoformat()}.csv"
            return Response(
                content="\ufeff" + output.getvalue(),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Cache-Control": "no-store, max-age=0",
                    "Pragma": "no-cache",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    @app.get("/v1/finops/signals")
    def list_signals(org_id: str = Query(min_length=3, max_length=128),
                     status: str | None = Query(default=None, pattern="^(open|acknowledged|resolved)$"),
                     user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_dashboard")
        with app.state.session_factory() as db:
            query = select(FinOpsSignal).where(FinOpsSignal.org_id == org_id)
            if status:
                query = query.where(FinOpsSignal.status == status)
            rows = db.scalars(query.order_by(desc(FinOpsSignal.created_at)).limit(200)).all()
            return {"items": [_signal_json(row) for row in rows], "count": len(rows)}

    @app.post("/v1/finops/signals/{signal_id}/acknowledge")
    def acknowledge_signal(signal_id: str, org_id: str = Query(min_length=3, max_length=128),
                           user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_dashboard")
        role = _role(app, org_id, user)
        if role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="Your organization role cannot acknowledge FinOps signals")
        with app.state.session_factory() as db:
            signal = db.scalar(select(FinOpsSignal).where(FinOpsSignal.id == signal_id, FinOpsSignal.org_id == org_id).with_for_update())
            if signal is None:
                raise HTTPException(status_code=404, detail="FinOps signal not found")
            if signal.status == "resolved":
                raise HTTPException(status_code=409, detail="A resolved FinOps signal cannot be acknowledged")
            if signal.status != "acknowledged":
                signal.status = "acknowledged"
                signal.acknowledged_at = utcnow()
                signal.acknowledged_by_sub = user["sub"]
                _audit(db, org_id, user["sub"], "signal.acknowledged", signal.id, {"signal_type": signal.signal_type})
                db.commit()
            return _signal_json(signal)

    @app.get("/v1/finops/audit")
    def finops_audit(org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_dashboard")
        with app.state.session_factory() as db:
            rows = db.scalars(select(FinOpsAuditEvent).where(FinOpsAuditEvent.org_id == org_id)
                              .order_by(desc(FinOpsAuditEvent.created_at)).limit(200)).all()
            return {"items": [{"id": row.id, "actor_sub": row.actor_sub, "event_type": row.event_type,
                               "resource_id": row.resource_id, "details": row.details_json,
                               "created_at": _iso(row.created_at)} for row in rows], "count": len(rows)}
