from scripts.customer_acceptance_v0221 import catalog_payload_errors


def test_catalogue_acceptance_rejects_empty_payload():
    assert catalog_payload_errors({"items": []}) == ["catalogue returned no architecture entries"]


def test_catalogue_acceptance_accepts_reference_and_limited_items():
    payload = {
        "items": [
            {"id": "reference-example", "category": "build", "maturity": "reference", "capability_note": "Reference architecture only."},
            {"id": "limited-example", "category": "identify", "maturity": "limited", "capability_note": "Limited to supported read-only inventory."},
        ]
    }
    assert catalog_payload_errors(payload) == []


def test_catalogue_acceptance_rejects_old_unqualified_maturity():
    payload = {"items": [{"id": "legacy", "category": "build", "maturity": "catalog-sample", "capability_note": "A sample."}]}
    errors = catalog_payload_errors(payload)
    assert any("invalid maturity" in error for error in errors)


def test_catalogue_acceptance_rejects_missing_or_planned_capability_note():
    payload = {
        "items": [
            {"id": "missing", "category": "build", "maturity": "reference", "capability_note": " "},
            {"id": "planned", "category": "adapt", "maturity": "limited", "capability_note": "This is planned."},
        ]
    }
    errors = catalog_payload_errors(payload)
    assert len(errors) == 2
    assert all("capability note" in error for error in errors)


def test_catalogue_acceptance_rejects_duplicate_ids():
    item = {"id": "same", "category": "build", "maturity": "reference", "capability_note": "Reference only."}
    assert any("duplicate id" in error for error in catalog_payload_errors({"items": [item, item]}))


def test_free_customer_reports_paid_surface_denial_as_gated_not_success():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    class ForbiddenRunner(AcceptanceRunner):
        def request(self, url, token=None):
            return 403, {"detail": "feature requires paid plan"}, 4

    runner = ForbiddenRunner(require_paid=False)
    status, _ = runner.add_http_check(
        "paid inventory", "https://example.invalid/inventory", token="test-token", allowed={200}, gated={402, 403}
    )
    assert status == 403
    assert runner.results[-1].outcome == "GATED"


def test_paid_customer_fails_when_feature_is_still_gated():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    class ForbiddenRunner(AcceptanceRunner):
        def request(self, url, token=None):
            return 403, {"detail": "feature requires paid plan"}, 4

    runner = ForbiddenRunner(require_paid=True)
    status, _ = runner.add_http_check(
        "paid inventory", "https://example.invalid/inventory", token="test-token", allowed={200}, gated={402, 403}
    )
    assert status == 403
    assert runner.results[-1].outcome == "FAIL"


def test_catalogue_acceptance_rejects_customer_specific_data():
    payload = {
        "items": [
            {
                "id": "leak",
                "category": "build",
                "maturity": "reference",
                "capability_note": "Reference only.",
                "terraform_plan": "private plan content",
            }
        ]
    }
    assert any("customer-specific data" in error for error in catalog_payload_errors(payload))


def test_pricing_contract_helper_accepts_four_exact_plans():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    runner = AcceptanceRunner()
    runner.request = lambda url, token=None: (200, {
        "items": [
            {"name": "Free", "yearly_price_per_month_paise": 0, "monthly_price_per_month_paise": 0, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": None},
            {"name": "Base", "yearly_price_per_month_paise": 3_000_000, "monthly_price_per_month_paise": 3_900_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "razorpay"},
            {"name": "Professional", "yearly_price_per_month_paise": 20_000_000, "monthly_price_per_month_paise": 26_000_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
            {"name": "Enterprise", "yearly_price_per_month_paise": 40_000_000, "monthly_price_per_month_paise": 52_000_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
        ],
        "default_billing_period": "yearly", "monthly_uplift_percent": 30, "yearly_savings_vs_monthly_percent": 23.08,
    }, 1)
    runner.check_pricing_catalogue()
    assert runner.results[-1].outcome == "PASS"


def test_pricing_contract_helper_rejects_wrong_amounts():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    runner = AcceptanceRunner()
    runner.request = lambda url, token=None: (200, {
        "items": [
            {"name": "Free", "yearly_price_per_month_paise": 0, "monthly_price_per_month_paise": 0, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": None},
            {"name": "Base", "yearly_price_per_month_paise": 3_000_000, "monthly_price_per_month_paise": 3_250_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "razorpay"},
            {"name": "Professional", "yearly_price_per_month_paise": 20_000_000, "monthly_price_per_month_paise": 26_000_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
            {"name": "Enterprise", "yearly_price_per_month_paise": 40_000_000, "monthly_price_per_month_paise": 52_000_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
        ],
        "default_billing_period": "yearly", "monthly_uplift_percent": 30, "yearly_savings_vs_monthly_percent": 23.08,
    }, 1)
    runner.check_pricing_catalogue()
    assert runner.results[-1].outcome == "FAIL"
    assert "Base price" in runner.results[-1].detail
