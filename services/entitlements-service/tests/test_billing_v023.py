from __future__ import annotations

import hashlib
import hmac
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import PLAN_CATALOG, financial_year, plans_payload, pricing_summary, tax_breakdown
from app.db import BillingInvoice, BillingOrder, BillingPaymentAudit
from app.main import create_app
from platform_common.auth import get_current_user


RAZORPAY_KEY_SECRET = "test_razorpay_key_secret_123456789"
RAZORPAY_WEBHOOK_SECRET = "test_razorpay_webhook_secret_123456"
BILLING_ADMIN_KEY = "test-billing-admin-key-0123456789"


def configure_payment_environment(monkeypatch, *, admin_key: str = BILLING_ADMIN_KEY) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_byoc123456")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", RAZORPAY_KEY_SECRET)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", RAZORPAY_WEBHOOK_SECRET)
    monkeypatch.setenv("RAZORPAY_API_BASE", "https://api.razorpay.example.test/v1")
    monkeypatch.setenv("BILLING_ADMIN_KEY", admin_key)
    monkeypatch.setenv("BILLING_SITE_URL", "http://localhost:3000")
    monkeypatch.setenv("BILLING_BANK_ACCOUNT_NAME", "BYOC Platform Private Limited")
    monkeypatch.setenv("BILLING_BANK_ACCOUNT_NUMBER", "123456789012")
    monkeypatch.setenv("BILLING_BANK_IFSC", "HDFC0001234")
    monkeypatch.setenv("BILLING_BANK_NAME", "HDFC Bank")
    monkeypatch.setenv("BILLING_BANK_BRANCH", "Bengaluru Main Branch")
    monkeypatch.setenv("BILLING_SELLER_LEGAL_NAME", "BYOC Platform Private Limited")
    monkeypatch.setenv("BILLING_SELLER_ADDRESS", "1 Test Road, Bengaluru, Karnataka 560001")
    monkeypatch.setenv("BILLING_SELLER_STATE_CODE", "29")
    monkeypatch.setenv("BILLING_SELLER_GSTIN", "29ABCDE1234F1Z5")
    monkeypatch.setenv("BILLING_SERVICE_ACCOUNTING_CODE", "998314")
    monkeypatch.setenv("BILLING_SELLER_SIGNATORY", "Test Authorised Signatory")


def make_billing_app(tmp_path, *, role: str = "owner"):
    def membership_checker(org_id: str, token: str):
        return {"organization_id": org_id, "subject": "billing-user", "role": role}

    app = create_app(
        f"sqlite:///{tmp_path / 'billing-v023.db'}",
        demo_org_id="",
        internal_key="test-internal-key",
        membership_checker=membership_checker,
        plan_quotas={
            "Free": {"api_requests": 100, "deployments": 1},
            "Base": {"api_requests": 1000, "deployments": 10},
            "Professional": {"api_requests": 10000, "deployments": 100},
            "Enterprise": {"api_requests": None, "deployments": None},
        },
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "billing-user"}
    return app


def buyer_address(*, state_code: str = "29", gstin: str | None = None) -> dict:
    return {
        "legal_name": "Customer Technologies Private Limited",
        "address_line1": "100 Customer Street",
        "address_line2": "Floor 4",
        "city": "Bengaluru" if state_code == "29" else "Mumbai",
        "state": "Karnataka" if state_code == "29" else "Maharashtra",
        "state_code": state_code,
        "postal_code": "560001" if state_code == "29" else "400001",
        "country": "India",
        "gstin": gstin,
    }


def checkout_payload(*, plan: str = "Base", period: str = "yearly", method: str = "razorpay", state_code: str = "29") -> dict:
    return {
        "plan_name": plan,
        "billing_period": period,
        "payment_method": method,
        "billing_address": buyer_address(state_code=state_code),
    }


def checkout_headers(key: str = "billing-checkout-key-0001") -> dict:
    return {"Authorization": "Bearer test-access-token", "Idempotency-Key": key}


def fake_razorpay_order(monkeypatch, *, order_id: str, expected_amount: int, counter: list | None = None):
    def fake_post(url, *, auth, json, timeout):
        assert url.endswith("/orders")
        assert auth == ("rzp_test_byoc123456", RAZORPAY_KEY_SECRET)
        assert json["amount"] == expected_amount
        assert json["currency"] == "INR"
        if counter is not None:
            counter.append(json)
        return SimpleNamespace(
            status_code=200,
            json=lambda: {"id": order_id, "amount": expected_amount, "currency": "INR", "status": "created"},
        )
    monkeypatch.setattr("app.main.httpx.post", fake_post)


def test_four_plan_prices_and_gst_amounts_are_exact():
    assert list(PLAN_CATALOG) == ["Free", "Base", "Professional", "Enterprise"]
    base_yearly = pricing_summary("Base", "yearly")
    assert base_yearly["monthly_rate_paise"] == 3_500_000
    assert base_yearly["taxable_amount_paise"] == 42_000_000
    assert base_yearly["gst_amount_paise"] == 7_560_000
    assert base_yearly["total_amount_paise"] == 49_560_000

    base_monthly = pricing_summary("Base", "monthly")
    assert base_monthly["monthly_rate_paise"] == 4_550_000
    assert base_monthly["taxable_amount_paise"] == 4_550_000
    assert base_monthly["gst_amount_paise"] == 819_000
    assert base_monthly["total_amount_paise"] == 5_369_000

    professional = pricing_summary("Professional", "yearly")
    assert professional["total_amount_paise"] == 134_520_000
    assert pricing_summary("Professional", "monthly")["total_amount_paise"] == 14_573_000
    enterprise = pricing_summary("Enterprise", "yearly")
    assert enterprise["total_amount_paise"] == 247_800_000
    assert pricing_summary("Enterprise", "monthly")["total_amount_paise"] == 26_845_000
    assert pricing_summary("Free", "yearly")["total_amount_paise"] == 0


def test_public_plan_catalog_has_both_methods_and_correct_recommendations():
    result = plans_payload({}, razorpay_ready=True, bank_transfer_ready=True)
    assert [item["name"] for item in result["items"]] == ["Free", "Base", "Professional", "Enterprise"]
    assert result["pricing_catalog_version"] == "2027-01-01"
    assert result["default_billing_period"] == "yearly"
    assert result["monthly_uplift_percent"] == 30
    assert result["yearly_savings_vs_monthly_percent"] == 23.08
    assert result["items"][0]["payment_methods"] == []
    assert result["items"][1]["payment_methods"] == ["razorpay", "bank_transfer"]
    assert result["items"][1]["recommended_payment_method"] == "razorpay"
    assert result["items"][2]["payment_methods"] == ["razorpay", "bank_transfer"]
    assert result["items"][2]["recommended_payment_method"] == "bank_transfer"
    assert result["items"][2]["best_value"] is True
    assert result["items"][3]["payment_methods"] == ["razorpay", "bank_transfer"]
    assert result["items"][3]["recommended_payment_method"] == "bank_transfer"
    expected_prices = {
        "Base": (3_500_000, 4_550_000, 42_000_000, 7_560_000, 49_560_000, 819_000, 5_369_000),
        "Professional": (9_500_000, 12_350_000, 114_000_000, 20_520_000, 134_520_000, 2_223_000, 14_573_000),
        "Enterprise": (17_500_000, 22_750_000, 210_000_000, 37_800_000, 247_800_000, 4_095_000, 26_845_000),
    }
    for item in result["items"][1:]:
        assert (
            item["yearly_price_per_month_paise"], item["monthly_price_per_month_paise"],
            item["yearly_annual_total_paise"], item["yearly_gst_amount_paise"],
            item["yearly_annual_total_with_gst_paise"], item["monthly_gst_amount_paise"],
            item["monthly_total_with_gst_paise"],
        ) == expected_prices[item["name"]]


def test_gst_is_split_for_same_state_and_igst_for_interstate():
    intra = tax_breakdown(taxable_paise=3_000_000, seller_state_code="29", buyer_state_code="29")
    assert intra == {"cgst_paise": 270_000, "sgst_paise": 270_000, "igst_paise": 0, "gst_amount_paise": 540_000}
    inter = tax_breakdown(taxable_paise=3_000_000, seller_state_code="29", buyer_state_code="27")
    assert inter == {"cgst_paise": 0, "sgst_paise": 0, "igst_paise": 540_000, "gst_amount_paise": 540_000}


def test_financial_year_uses_india_local_date_boundary():
    from datetime import datetime, timezone
    # 31 March 18:29 UTC is still March 31 in India; 18:31 UTC is April 1.
    assert financial_year(datetime(2026, 3, 31, 18, 29, tzinfo=timezone.utc)) == "2025-26"
    assert financial_year(datetime(2026, 3, 31, 18, 31, tzinfo=timezone.utc)) == "2026-27"


def test_razorpay_order_is_server_priced_and_checkout_signature_activates_once(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    order_gateway_id = "order_test_12345678"
    expected_total = 49_560_000
    fake_razorpay_order(monkeypatch, order_id=order_gateway_id, expected_amount=expected_total)

    def fake_get(url, *, auth, timeout):
        assert url.endswith("/payments/pay_test_12345678")
        assert auth == ("rzp_test_byoc123456", RAZORPAY_KEY_SECRET)
        return SimpleNamespace(status_code=200, json=lambda: {
            "id": "pay_test_12345678", "order_id": order_gateway_id, "amount": expected_total,
            "currency": "INR", "status": "captured", "captured": True,
        })
    monkeypatch.setattr("app.main.httpx.get", fake_get)

    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(plan="Base", period="yearly", method="razorpay"),
            headers=checkout_headers(),
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["razorpay"]["amount"] == expected_total
        assert body["summary"]["taxable_amount_paise"] == 42_000_000
        assert body["summary"]["gst_amount_paise"] == 7_560_000
        assert body["summary"]["total_amount_paise"] == 49_560_000

        payment_id = "pay_test_12345678"
        signature = hmac.new(
            RAZORPAY_KEY_SECRET.encode(), f"{order_gateway_id}|{payment_id}".encode(), hashlib.sha256
        ).hexdigest()
        verified = client.post(
            "/v1/organizations/org_billing/billing/razorpay/verify",
            json={"razorpay_order_id": order_gateway_id, "razorpay_payment_id": payment_id, "razorpay_signature": signature},
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "paid"
        assert verified.json()["invoice_number"].startswith("BYOC/")

        entitlement = client.get("/v1/entitlements/org_billing", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert entitlement.status_code == 200
        assert entitlement.json()["plan"] == "Base"
        assert entitlement.json()["status"] == "paid"
        assert entitlement.json()["features"]["architecture_advisor"] is True

        billing = client.get("/v1/organizations/org_billing/billing", headers={"Authorization": "Bearer test-access-token"})
        assert billing.status_code == 200
        assert billing.json()["auto_renew"] is False
        assert len(billing.json()["invoices"]) == 1
        assert len(billing.json()["orders"]) == 1

        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count(BillingInvoice.id))) == 1
            invoice = db.scalar(select(BillingInvoice))
            assert invoice.invoice_data["document_type"] == "advance_receipt_voucher"
            assert invoice.invoice_data["document_title"] == "Payment Receipt / Advance Receipt Voucher"
            invoice_id = invoice.id
        receipt = client.get(
            f"/v1/organizations/org_billing/billing/invoices/{invoice_id}/print",
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert receipt.status_code == 200
        assert "Payment Receipt / Advance Receipt Voucher" in receipt.text
        assert "Tax Invoice" not in receipt.text


def test_razorpay_order_idempotency_returns_existing_gateway_order(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    calls: list[dict] = []
    fake_razorpay_order(monkeypatch, order_id="order_test_idempotent", expected_amount=5_369_000, counter=calls)
    payload = checkout_payload(plan="Base", period="monthly", method="razorpay")
    with TestClient(app) as client:
        first = client.post("/v1/organizations/org_billing/billing/checkout", json=payload, headers=checkout_headers("idem-repeat-0001"))
        second = client.post("/v1/organizations/org_billing/billing/checkout", json=payload, headers=checkout_headers("idem-repeat-0001"))
        assert first.status_code == 201
        assert second.status_code == 201
        assert first.json()["order_id"] == second.json()["order_id"]
        assert len(calls) == 1
        conflicting = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(plan="Professional", period="monthly", method="razorpay"),
            headers=checkout_headers("idem-repeat-0001"),
        )
        assert conflicting.status_code == 409
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count(BillingOrder.id))) == 1
            locked = db.scalar(select(BillingPaymentAudit).where(
                BillingPaymentAudit.action == "checkout_price_locked"
            ))
            assert locked is not None
            assert locked.details["pricing_catalog_version"] == "2027-01-01"
            assert locked.details["monthly_rate_paise"] == 4_550_000
            assert locked.details["taxable_amount_paise"] == 4_550_000
            assert locked.details["gst_amount_paise"] == 819_000
            assert locked.details["total_amount_paise"] == 5_369_000


def test_idempotent_checkout_reuses_locked_price_after_catalogue_update(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    fake_razorpay_order(monkeypatch, order_id="order_test_locked_price", expected_amount=5_369_000)
    payload = checkout_payload(plan="Base", period="monthly", method="razorpay")
    headers = checkout_headers("idem-price-lock-0001")
    with TestClient(app) as client:
        first = client.post("/v1/organizations/org_billing/billing/checkout", json=payload, headers=headers)
        assert first.status_code == 201, first.text
        from app.billing import PLAN_CATALOG
        original_monthly = PLAN_CATALOG["Base"]["monthly_paise"]
        PLAN_CATALOG["Base"]["monthly_paise"] = 9_999_999
        try:
            replay = client.post("/v1/organizations/org_billing/billing/checkout", json=payload, headers=headers)
            assert replay.status_code == 201, replay.text
            assert replay.json()["order_id"] == first.json()["order_id"]
            assert replay.json()["razorpay"]["amount"] == 5_369_000
        finally:
            PLAN_CATALOG["Base"]["monthly_paise"] = original_monthly


def test_razorpay_webhook_verifies_raw_body_deduplicates_and_activates(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    gateway_order_id = "order_test_webhook123"
    amount = pricing_summary("Professional", "monthly")["total_amount_paise"]
    fake_razorpay_order(monkeypatch, order_id=gateway_order_id, expected_amount=amount)

    with TestClient(app) as client:
        created = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(plan="Professional", period="monthly", method="razorpay"),
            headers=checkout_headers("idem-webhook-0001"),
        )
        assert created.status_code == 201, created.text
        event = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {
                "id": "pay_test_webhook123", "order_id": gateway_order_id, "amount": amount,
                "currency": "INR", "status": "captured", "captured": True,
            }}}
        }
        raw = json.dumps(event, separators=(",", ":")).encode()
        signature = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
        headers = {"X-Razorpay-Signature": signature, "x-razorpay-event-id": "evt_test_webhook_0001"}
        first = client.post("/v1/webhooks/razorpay", content=raw, headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["status"] == "processed"
        duplicate = client.post("/v1/webhooks/razorpay", content=raw, headers=headers)
        assert duplicate.status_code == 200
        assert duplicate.json()["status"] == "already_processed"
        altered = raw + b" "
        altered_signature = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), altered, hashlib.sha256).hexdigest()
        collision = client.post("/v1/webhooks/razorpay", content=altered, headers={**headers, "X-Razorpay-Signature": altered_signature})
        assert collision.status_code == 409

        entitlement = client.get("/v1/entitlements/org_billing", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert entitlement.status_code == 200
        assert entitlement.json()["plan"] == "Professional"
        assert entitlement.json()["status"] == "paid"
        with Session(app.state.engine) as db:
            assert db.scalar(select(func.count(BillingInvoice.id))) == 1


def test_razorpay_webhook_rejects_forged_signature(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/v1/webhooks/razorpay", content=b'{"event":"payment.captured"}',
            headers={"X-Razorpay-Signature": "invalid", "x-razorpay-event-id": "evt_bad_signature"},
        )
        assert response.status_code == 400


def test_bank_transfer_utr_does_not_activate_until_admin_reconciles_exact_credit(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        free = client.post(
            "/v1/internal/trials", headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_bank", "plan_name": "Free"},
        )
        assert free.status_code == 201
        expected_total = pricing_summary("Professional", "yearly")["total_amount_paise"]
        created = client.post(
            "/v1/organizations/org_bank/billing/checkout",
            json=checkout_payload(plan="Professional", period="yearly", method="bank_transfer"),
            headers=checkout_headers("idem-bank-order-0001"),
        )
        assert created.status_code == 201, created.text
        order_id = created.json()["order_id"]
        assert created.json()["bank_transfer"]["amount_paise"] == expected_total
        assert created.json()["bank_transfer"]["reference"].startswith("BYOC-")

        submitted = client.post(
            f"/v1/organizations/org_bank/billing/orders/{order_id}/bank-transfer",
            json={"utr": "UTR1234567890", "transfer_date": "2026-12-14T10:30:00+05:30"},
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["status"] == "pending_verification"
        entitlement = client.get("/v1/entitlements/org_bank", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert entitlement.status_code == 200
        assert entitlement.json()["plan"] == "Free"
        assert entitlement.json()["features"]["architecture_advisor"] is False

        pending = client.get("/v1/internal/billing/bank-transfers/pending", headers={"X-Billing-Admin-Key": BILLING_ADMIN_KEY})
        assert pending.status_code == 200
        assert len(pending.json()["items"]) == 1

        wrong_amount = client.post(
            f"/v1/internal/billing/bank-transfers/{order_id}/confirm",
            json={"utr": "UTR1234567890", "amount_received_paise": expected_total - 100},
            headers={"X-Billing-Admin-Key": BILLING_ADMIN_KEY},
        )
        assert wrong_amount.status_code == 409
        confirmed = client.post(
            f"/v1/internal/billing/bank-transfers/{order_id}/confirm",
            json={"utr": "UTR1234567890", "amount_received_paise": expected_total, "notes": "Matched bank statement credit"},
            headers={"X-Billing-Admin-Key": BILLING_ADMIN_KEY},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["status"] == "paid"
        assert confirmed.json()["invoice_number"].startswith("BYOC/")
        entitlement = client.get("/v1/entitlements/org_bank", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert entitlement.json()["plan"] == "Professional"
        assert entitlement.json()["status"] == "paid"


def test_bank_transfer_requires_admin_reconciliation_secret(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch, admin_key="")
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        plans = client.get("/v1/plans").json()
        base = next(item for item in plans["items"] if item["name"] == "Base")
        assert base["payment_methods"] == ["razorpay"]
        response = client.get("/v1/internal/billing/bank-transfers/pending", headers={"X-Billing-Admin-Key": ""})
        assert response.status_code == 403


def test_billing_checkout_requires_owner_or_admin(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path, role="member")
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(), headers=checkout_headers("idem-member-denied-01"),
        )
        assert response.status_code == 403


def test_gstin_state_code_must_match_billing_state(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    payload = checkout_payload()
    payload["billing_address"]["gstin"] = "27ABCDE1234F1Z5"
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=payload, headers=checkout_headers("idem-gstin-state-01"),
        )
        assert response.status_code == 422
        assert "state code" in response.json()["detail"].lower()


def test_bad_idempotency_key_is_rejected(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        response = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(), headers={"Authorization": "Bearer test-access-token", "Idempotency-Key": "bad"},
        )
        assert response.status_code == 422


def test_each_paid_plan_exposes_both_payment_methods_when_both_are_configured():
    payload = plans_payload({}, razorpay_ready=True, bank_transfer_ready=True)
    for plan in payload["items"]:
        if plan["name"] == "Free":
            assert plan["payment_methods"] == []
            assert plan["recommended_payment_method"] is None
        else:
            assert plan["payment_methods"] == ["razorpay", "bank_transfer"]
            assert plan["checkout_available"] is True
    assert payload["items"][1]["recommended_payment_method"] == "razorpay"
    assert payload["items"][2]["recommended_payment_method"] == "bank_transfer"
    assert payload["items"][2]["best_value"] is True
    assert payload["items"][3]["recommended_payment_method"] == "bank_transfer"


def test_razorpay_verify_does_not_activate_an_authorized_but_uncaptured_payment(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    gateway_order_id = "order_test_authorized"
    amount = pricing_summary("Base", "monthly")["total_amount_paise"]
    fake_razorpay_order(monkeypatch, order_id=gateway_order_id, expected_amount=amount)

    def fake_get(url, *, auth, timeout):
        return SimpleNamespace(status_code=200, json=lambda: {
            "id": "pay_test_authorized", "order_id": gateway_order_id, "amount": amount,
            "currency": "INR", "status": "authorized", "captured": False,
        })
    monkeypatch.setattr("app.main.httpx.get", fake_get)

    with TestClient(app) as client:
        seeded = client.post(
            "/v1/internal/trials", headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_billing", "plan_name": "Free"},
        )
        assert seeded.status_code == 201
        created = client.post(
            "/v1/organizations/org_billing/billing/checkout",
            json=checkout_payload(plan="Base", period="monthly", method="razorpay"),
            headers=checkout_headers("idem-authorized-0001"),
        )
        assert created.status_code == 201
        payment_id = "pay_test_authorized"
        signature = hmac.new(
            RAZORPAY_KEY_SECRET.encode(), f"{gateway_order_id}|{payment_id}".encode(), hashlib.sha256
        ).hexdigest()
        response = client.post(
            "/v1/organizations/org_billing/billing/razorpay/verify",
            json={"razorpay_order_id": gateway_order_id, "razorpay_payment_id": payment_id, "razorpay_signature": signature},
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert response.status_code == 409
        entitlement = client.get("/v1/entitlements/org_billing", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert entitlement.status_code == 200
        assert entitlement.json()["status"] != "paid"


def test_bank_transfer_rejects_future_transfer_date(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        free = client.post(
            "/v1/internal/trials", headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_bank_future", "plan_name": "Free"},
        )
        assert free.status_code == 201
        created = client.post(
            "/v1/organizations/org_bank_future/billing/checkout",
            json=checkout_payload(plan="Base", period="monthly", method="bank_transfer"),
            headers=checkout_headers("idem-bank-future-0001"),
        )
        assert created.status_code == 201
        future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        submitted = client.post(
            f"/v1/organizations/org_bank_future/billing/orders/{created.json()['order_id']}/bank-transfer",
            json={"utr": "UTR1234567891", "transfer_date": future},
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert submitted.status_code == 422


def test_razorpay_event_id_maximum_fits_database_key(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    event_id = "evt_" + "a" * 146  # 150 provider characters + the razorpay: prefix = 159 chars.
    event = {"event": "payment.failed", "payload": {"payment": {"entity": {"id": "pay_not_linked", "order_id": "order_not_linked"}}}}
    raw = json.dumps(event, separators=(",", ":")).encode()
    signature = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    with TestClient(app) as client:
        response = client.post(
            "/v1/webhooks/razorpay", content=raw,
            headers={"X-Razorpay-Signature": signature, "x-razorpay-event-id": event_id},
        )
        assert response.status_code == 200, response.text


def test_bank_transfer_checkout_deduplicates_open_orders_and_allows_safe_cancel(tmp_path, monkeypatch):
    from app.db import BillingPaymentAudit

    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    payload = checkout_payload(plan="Base", period="monthly", method="bank_transfer")
    with TestClient(app) as client:
        seeded = client.post(
            "/v1/internal/trials", headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_bank_cancel", "plan_name": "Free"},
        )
        assert seeded.status_code == 201

        first = client.post(
            "/v1/organizations/org_bank_cancel/billing/checkout",
            json=payload, headers=checkout_headers("idem-bank-open-0001"),
        )
        assert first.status_code == 201, first.text
        order_id = first.json()["order_id"]

        retry_with_new_key = client.post(
            "/v1/organizations/org_bank_cancel/billing/checkout",
            json=payload, headers=checkout_headers("idem-bank-open-0002"),
        )
        assert retry_with_new_key.status_code == 201
        assert retry_with_new_key.json()["order_id"] == order_id

        conflicting_checkout = client.post(
            "/v1/organizations/org_bank_cancel/billing/checkout",
            json=checkout_payload(plan="Professional", period="yearly", method="bank_transfer"),
            headers=checkout_headers("idem-bank-open-0003"),
        )
        assert conflicting_checkout.status_code == 409

        cancelled = client.post(
            f"/v1/organizations/org_bank_cancel/billing/orders/{order_id}/cancel",
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"

        replacement = client.post(
            "/v1/organizations/org_bank_cancel/billing/checkout",
            json=checkout_payload(plan="Professional", period="yearly", method="bank_transfer"),
            headers=checkout_headers("idem-bank-replacement-0001"),
        )
        assert replacement.status_code == 201, replacement.text
        with Session(app.state.engine) as db:
            actions = db.scalars(select(BillingPaymentAudit.action)).all()
            assert "bank_transfer_cancelled_before_submission" in actions


def test_bank_transfer_cannot_be_cancelled_after_utr_submission(tmp_path, monkeypatch):
    configure_payment_environment(monkeypatch)
    app = make_billing_app(tmp_path)
    with TestClient(app) as client:
        seeded = client.post(
            "/v1/internal/trials", headers={"X-Internal-Service-Key": "test-internal-key"},
            json={"org_id": "org_bank_submitted", "plan_name": "Free"},
        )
        assert seeded.status_code == 201
        created = client.post(
            "/v1/organizations/org_bank_submitted/billing/checkout",
            json=checkout_payload(plan="Base", period="monthly", method="bank_transfer"),
            headers=checkout_headers("idem-bank-submitted-0001"),
        )
        assert created.status_code == 201
        order_id = created.json()["order_id"]
        submitted = client.post(
            f"/v1/organizations/org_bank_submitted/billing/orders/{order_id}/bank-transfer",
            json={"utr": "UTR1234567892", "transfer_date": "2026-12-14T10:30:00+05:30"},
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert submitted.status_code == 200
        cancelled = client.post(
            f"/v1/organizations/org_bank_submitted/billing/orders/{order_id}/cancel",
            headers={"Authorization": "Bearer test-access-token"},
        )
        assert cancelled.status_code == 409
