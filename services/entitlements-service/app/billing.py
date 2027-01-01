from __future__ import annotations

import re
from calendar import monthrange
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from zoneinfo import ZoneInfo

GST_RATE = Decimal("0.18")
MONTHLY_UPLIFT = Decimal("0.30")
CURRENCY = "INR"
PRICING_CATALOG_VERSION = "2027-01-01"

# Public commercial catalogue: these are BYOC platform fees, exclusive of GST.
# Annual billing charges twelve times the displayed annual per-month rate.
PLAN_CATALOG: dict[str, dict[str, Any]] = {
    "Free": {
        "annual_monthly_paise": 0,
        "monthly_paise": 0,
        "description": "Explore BYOC, the public architecture catalogue and dashboard previews.",
        "recommended_payment_method": None,
        "best_value": False,
    },
    "Base": {
        "annual_monthly_paise": 3_500_000,
        "monthly_paise": 4_550_000,
        "description": "For teams starting production delivery on their own cloud infrastructure.",
        "recommended_payment_method": "razorpay",
        "best_value": False,
    },
    "Professional": {
        "annual_monthly_paise": 9_500_000,
        "monthly_paise": 12_350_000,
        "description": "For teams operating production infrastructure with delivery, cost and governance controls.",
        "recommended_payment_method": "bank_transfer",
        "best_value": True,
    },
    "Enterprise": {
        "annual_monthly_paise": 17_500_000,
        "monthly_paise": 22_750_000,
        "description": "For organizations requiring broad multi-cloud operations, governance and enterprise support.",
        "recommended_payment_method": "bank_transfer",
        "best_value": False,
    },
}

LEGACY_PLAN_MAP = {
    "Launch": "Base",
    "Growth": "Professional",
    "Business": "Enterprise",
    "Free": "Free",
    "Base": "Base",
    "Professional": "Professional",
    "Enterprise": "Enterprise",
}

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
STATE_CODE_RE = re.compile(r"^[0-9]{2}$")


def canonical_plan(plan_name: str | None) -> str:
    return LEGACY_PLAN_MAP.get(plan_name or "Free", "Free")


def money_rupees(paise: int) -> str:
    return f"{Decimal(paise) / Decimal(100):.2f}"


def pricing_summary(plan_name: str, billing_period: str) -> dict[str, Any]:
    if plan_name not in PLAN_CATALOG:
        raise ValueError("Unsupported pricing plan")
    if billing_period not in {"yearly", "monthly"}:
        raise ValueError("billing_period must be yearly or monthly")
    plan = PLAN_CATALOG[plan_name]
    monthly_rate = plan["annual_monthly_paise"] if billing_period == "yearly" else plan["monthly_paise"]
    months = 12 if billing_period == "yearly" else 1
    taxable = monthly_rate * months
    gst = int((Decimal(taxable) * GST_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return {
        "pricing_catalog_version": PRICING_CATALOG_VERSION,
        "plan_name": plan_name,
        "billing_period": billing_period,
        "currency": CURRENCY,
        "monthly_rate_paise": monthly_rate,
        "months": months,
        "taxable_amount_paise": taxable,
        "gst_rate_percent": 18,
        "gst_amount_paise": gst,
        "total_amount_paise": taxable + gst,
        "recommended_payment_method": plan["recommended_payment_method"],
    }


def tax_breakdown(*, taxable_paise: int, seller_state_code: str, buyer_state_code: str) -> dict[str, int]:
    gst = int((Decimal(taxable_paise) * GST_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if seller_state_code == buyer_state_code:
        cgst = gst // 2
        sgst = gst - cgst
        return {"cgst_paise": cgst, "sgst_paise": sgst, "igst_paise": 0, "gst_amount_paise": gst}
    return {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": gst, "gst_amount_paise": gst}


def add_months(value: datetime, months: int) -> datetime:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def financial_year(value: datetime) -> str:
    # Indian GST invoice numbering follows the India financial year, not UTC.
    local = value.astimezone(ZoneInfo("Asia/Kolkata"))
    start_year = local.year if local.month >= 4 else local.year - 1
    end_year = start_year + 1
    return f"{start_year}-{str(end_year)[-2:]}"


def valid_gstin(value: str | None) -> bool:
    return value is None or bool(GSTIN_RE.fullmatch(value.strip().upper()))


def build_invoice_snapshot(
    *,
    invoice_number: str,
    order: Any,
    seller: dict[str, str],
    buyer: dict[str, Any],
    tax: dict[str, int],
    issued_at: datetime,
) -> dict[str, Any]:
    same_state = bool(seller.get("state_code") and seller.get("state_code") == buyer.get("state_code"))
    return {
        "invoice_number": invoice_number,
        "document_type": "advance_receipt_voucher",
        "document_title": "Payment Receipt / Advance Receipt Voucher",
        "issued_at": issued_at.isoformat(),
        "currency": "INR",
        "seller": seller,
        "buyer": buyer,
        "place_of_supply": {
            "state": buyer.get("state"),
            "state_code": buyer.get("state_code"),
        },
        "supply_type": "intra_state" if same_state else "inter_state",
        "reverse_charge": False,
        "description": f"BYOC Platform {order.plan_name} subscription ({order.billing_period}, {order.period_months} month(s))",
        "sac": seller["service_accounting_code"],
        "quantity": 1,
        "unit": "subscription term",
        "taxable_amount_paise": int(order.taxable_amount_paise),
        "gst_rate_percent": 18,
        **tax,
        "total_amount_paise": int(order.total_amount_paise),
        "payment_method": order.payment_method,
        "payment_reference": order.razorpay_payment_id or order.bank_transfer_utr or order.id,
        "total_value_of_supply_paise": int(order.taxable_amount_paise),
        "amount_in_words_note": "Amount is denominated in Indian Rupees (INR).",
    }


def plans_payload(quotas: dict[str, dict[str, Any]], *, razorpay_ready: bool, bank_transfer_ready: bool) -> dict[str, Any]:
    items = []
    for name, spec in PLAN_CATALOG.items():
        annual = int(spec["annual_monthly_paise"])
        monthly = int(spec["monthly_paise"])
        annual_taxable = annual * 12
        annual_gst = int((Decimal(annual_taxable) * GST_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        monthly_gst = int((Decimal(monthly) * GST_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        payment_methods = [] if name == "Free" else [
            method for method, ready in (("razorpay", razorpay_ready), ("bank_transfer", bank_transfer_ready)) if ready
        ]
        items.append({
            "name": name,
            "description": spec["description"],
            "quota_period": "calendar_month_utc",
            "quotas": {key: None if value is None else str(value) for key, value in quotas.get(name, {}).items()},
            "yearly_price_per_month_paise": annual,
            "monthly_price_per_month_paise": monthly,
            "yearly_annual_total_paise": annual_taxable,
            "yearly_gst_amount_paise": annual_gst,
            "yearly_annual_total_with_gst_paise": annual_taxable + annual_gst,
            "monthly_gst_amount_paise": monthly_gst,
            "monthly_total_with_gst_paise": monthly + monthly_gst,
            "gst_rate_percent": 18,
            "payment_methods": payment_methods,
            "recommended_payment_method": spec["recommended_payment_method"],
            "best_value": spec["best_value"],
            "checkout_available": True if name == "Free" else len(payment_methods) > 0,
            "auto_renew": False,
        })
    return {
        "pricing_catalog_version": PRICING_CATALOG_VERSION,
        "items": items,
        "currency": CURRENCY,
        "gst_rate_percent": 18,
        "monthly_uplift_percent": 30,
        # With monthly at 1.30x the annual monthly equivalent, annual is 1 - 1/1.30 = 23.0769% cheaper.
        "yearly_savings_vs_monthly_percent": 23.08,
        "default_billing_period": "yearly",
        "billing_terms": {
            "yearly": "12 months prepaid at the displayed annual per-month rate",
            "monthly": "1 month prepaid at a 30% higher rate",
            "auto_renew": False,
        },
        "payment_processing": "enabled" if (razorpay_ready or bank_transfer_ready) else "not_configured",
    }

