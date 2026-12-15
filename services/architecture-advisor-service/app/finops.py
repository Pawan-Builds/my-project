from __future__ import annotations

import hashlib
import json
import os
import calendar
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from platform_common.auth import get_current_user
from app.db import (
    FinOpsAuditEvent,
    FinOpsBudget,
    FinOpsSignal,
    FinOpsSpendLineItem,
    FinOpsSpendObservation,
    utcnow,
)
from app.schemas import FinOpsBudgetCreate, FinOpsBudgetUpdate, FinOpsDailySpendImport

RoleChecker = Callable[[str, str], str | None]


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


def _create_signal(db: Session, *, org_id: str, signal_type: str, severity: str, title: str,
                   summary: str, fingerprint: str, details: dict) -> bool:
    exists = db.scalar(select(FinOpsSignal.id).where(
        FinOpsSignal.org_id == org_id, FinOpsSignal.fingerprint == fingerprint
    ))
    if exists:
        return False
    db.add(FinOpsSignal(
        id=str(uuid.uuid4()), org_id=org_id, signal_type=signal_type, severity=severity,
        title=title, summary=summary, fingerprint=fingerprint, details_json=details,
        status="open", created_at=utcnow(),
    ))
    return True


def _evaluate_budgets(db: Session, org_id: str, provider: str, account_id: str, today: date) -> None:
    budgets = db.scalars(select(FinOpsBudget).where(
        FinOpsBudget.org_id == org_id, FinOpsBudget.provider == provider, FinOpsBudget.active.is_(True)
    )).all()
    start, _end, _days = month_bounds(today)
    period_key = f"{today.year:04d}-{today.month:02d}"
    for budget in budgets:
        if budget.account_id and budget.account_id != account_id:
            continue
        metrics = _budget_metrics(db, budget, today)
        actual = Decimal(str(metrics["actual_month_to_date"]))
        limit = Decimal(budget.monthly_limit)
        for threshold in budget.thresholds_pct:
            required = limit * Decimal(int(threshold)) / Decimal("100")
            if actual >= required:
                _create_signal(
                    db, org_id=org_id, signal_type="budget_threshold",
                    severity="critical" if int(threshold) >= 100 else "warning",
                    title=f"{budget.name}: {threshold}% of monthly budget reached",
                    summary=f"Month-to-date spend is {budget.currency} {actual:.2f}, against a monthly limit of {budget.currency} {limit:.2f}.",
                    fingerprint=f"budget:{budget.id}:{period_key}:{int(threshold)}",
                    details={"budget_id": budget.id, "budget_name": budget.name, "provider": provider,
                             "currency": budget.currency, "actual_month_to_date": str(actual),
                             "monthly_limit": str(limit), "threshold_pct": int(threshold),
                             "period": period_key, "account_id": budget.account_id or account_id},
                )
        if metrics["forecast_over_limit"]:
            projected = Decimal(str(metrics["forecast_month_end"]))
            _create_signal(
                db, org_id=org_id, signal_type="budget_forecast", severity="warning",
                title=f"{budget.name}: forecast exceeds monthly budget",
                summary=f"Based on {metrics['observed_days']} observed days, month-end spend projects to {budget.currency} {projected:.2f} against a {budget.currency} {limit:.2f} budget.",
                fingerprint=f"forecast:{budget.id}:{period_key}",
                details={"budget_id": budget.id, "budget_name": budget.name, "currency": budget.currency,
                         "forecast_month_end": str(projected), "monthly_limit": str(limit),
                         "observed_days": metrics["observed_days"], "period": period_key},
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
    service_currency_totals: dict[tuple[str, str, str], Decimal] = {}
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
    @app.get("/v1/finops/overview")
    def finops_overview(org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_dashboard")
        with app.state.session_factory() as db:
            return _build_overview(db, org_id, date.today())

    @app.get("/v1/finops/budgets")
    def list_budgets(org_id: str = Query(min_length=3, max_length=128), user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, org_id, user, "finops_budgets")
        with app.state.session_factory() as db:
            rows = db.scalars(select(FinOpsBudget).where(FinOpsBudget.org_id == org_id).order_by(FinOpsBudget.created_at)).all()
            return {"items": [_budget_json(db, row, date.today()) for row in rows], "count": len(rows)}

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
            start, _month_end, _days = month_bounds(date.today())
            accounts = [row.account_id] if row.account_id else db.scalars(select(FinOpsSpendObservation.account_id).where(
                FinOpsSpendObservation.org_id == row.org_id, FinOpsSpendObservation.provider == row.provider,
                FinOpsSpendObservation.observed_on >= start,
            ).distinct()).all()
            for account in accounts:
                _evaluate_budgets(db, row.org_id, row.provider, account, date.today())
            _audit(db, payload.org_id, user["sub"], "budget.created", row.id,
                   {"provider": row.provider, "currency": row.currency, "monthly_limit": str(row.monthly_limit)})
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="A budget with this name already exists in the workspace") from exc
            db.refresh(row)
            return _budget_json(db, row, date.today())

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
            start, _month_end, _days = month_bounds(date.today())
            accounts = [row.account_id] if row.account_id else db.scalars(select(FinOpsSpendObservation.account_id).where(
                FinOpsSpendObservation.org_id == row.org_id, FinOpsSpendObservation.provider == row.provider,
                FinOpsSpendObservation.observed_on >= start,
            ).distinct()).all()
            for account in accounts:
                _evaluate_budgets(db, row.org_id, row.provider, account, date.today())
            _audit(db, org_id, user["sub"], "budget.updated", row.id, {"changed_fields": sorted(changes)})
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail="The budget name is already used in this workspace") from exc
            db.refresh(row)
            return _budget_json(db, row, date.today())

    @app.post("/v1/finops/spend/daily", status_code=201)
    def import_daily_spend(payload: FinOpsDailySpendImport, user: dict = Depends(get_current_user)) -> dict:
        _require_finops(app, payload.org_id, user, "finops_actual_spend")
        role = _role(app, payload.org_id, user)
        if role not in {"owner", "admin", "developer"}:
            raise HTTPException(status_code=403, detail="Your organization role cannot import cost observations")
        max_age_days = max(30, min(800, int(os.getenv("FINOPS_MAX_IMPORT_AGE_DAYS", "400"))))
        if payload.observed_on < date.today() - timedelta(days=max_age_days):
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
                _evaluate_budgets(db, payload.org_id, payload.provider, payload.account_id, date.today())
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
        start = start_date or (date.today().replace(day=1) - timedelta(days=365))
        end = end_date or date.today()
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

    @app.get("/v1/finops/signals")
    def list_signals(org_id: str = Query(min_length=3, max_length=128),
                     status: str | None = Query(default=None, pattern="^(open|acknowledged)$"),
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
