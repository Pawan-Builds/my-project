#!/usr/bin/env python3
"""Operator helper for reviewing and reconciling NEFT/RTGS BYOC orders.

The script never treats a submitted UTR or a customer screenshot as proof of payment.
An operator must inspect the actual credited bank statement and explicitly confirm.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def rupees_to_paise(value: str) -> int:
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Amount must be a valid INR number") from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
        raise ValueError("Amount must be positive and have at most two decimal places")
    return int((amount * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def request_json(base_url: str, admin_key: str, path: str, *, method: str = "GET", payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}{path}",
        data=body,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Billing-Admin-Key": admin_key,
        },
    )
    try:
        with urlopen(request, timeout=15) as response:
            raw = response.read(1024 * 1024)
            if len(raw) >= 1024 * 1024:
                raise RuntimeError("Billing API response exceeded 1 MB")
            result = json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as exc:
        details = exc.read(4096).decode("utf-8", "replace")
        raise RuntimeError(f"Billing API returned HTTP {exc.code}: {details}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach the entitlements service: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Billing API returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Billing API returned an unexpected response")
    return result


def print_pending(items: list[dict]) -> None:
    if not items:
        print("No NEFT/RTGS transfers are awaiting reconciliation.")
        return
    print(f"{len(items)} transfer(s) awaiting bank-credit verification:\n")
    for item in items:
        print(f"Order:       {item.get('id')}")
        print(f"Workspace:   {item.get('org_id')}")
        print(f"Plan:        {item.get('plan_name')} ({item.get('billing_period')})")
        print(f"Reference:   {item.get('bank_transfer_reference')}")
        print(f"UTR:         {item.get('utr') or 'not submitted'}")
        print(f"Expected:    ₹{Decimal(item.get('total_amount_paise', 0)) / Decimal(100):,.2f} (including GST)")
        print(f"Status:      {item.get('status')}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review and reconcile BYOC NEFT/RTGS payments")
    parser.add_argument("--api", default=os.getenv("BILLING_ENTITLEMENTS_API", "http://localhost:8003"))
    parser.add_argument("--confirm", metavar="ORDER_ID", help="reconcile a transfer after checking the actual bank credit")
    parser.add_argument("--utr", help="submitted UTR to reconcile")
    parser.add_argument("--amount", help="actual credited amount in INR, including GST")
    parser.add_argument("--notes", default="", help="operator reconciliation notes")
    parser.add_argument("--confirm-bank-credit", action="store_true", help="required confirmation that the actual bank credit was checked")
    args = parser.parse_args(argv)

    admin_key = os.getenv("BILLING_ADMIN_KEY", "").strip()
    if len(admin_key) < 32:
        print("ERROR: set BILLING_ADMIN_KEY to the billing reconciliation secret (at least 32 characters).", file=sys.stderr)
        return 2

    try:
        if not args.confirm:
            result = request_json(args.api, admin_key, "/v1/internal/billing/bank-transfers/pending")
            print_pending(result.get("items", []))
            return 0

        if not args.utr or not args.amount or not args.confirm_bank_credit:
            parser.error("--confirm requires --utr, --amount and --confirm-bank-credit")
        amount_paise = rupees_to_paise(args.amount)
        confirmation = input("Type BANK CREDIT VERIFIED to confirm the actual credited bank statement entry: ").strip()
        if confirmation != "BANK CREDIT VERIFIED":
            print("Cancelled; no payment state was changed.")
            return 1
        result = request_json(
            args.api,
            admin_key,
            f"/v1/internal/billing/bank-transfers/{args.confirm}/confirm",
            method="POST",
            payload={"utr": args.utr.strip().upper(), "amount_received_paise": amount_paise, "notes": args.notes[:500]},
        )
        print(json.dumps(result, indent=2))
        print("Paid entitlement is active only if the service returned status=paid.")
        return 0 if result.get("status") == "paid" else 1
    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
