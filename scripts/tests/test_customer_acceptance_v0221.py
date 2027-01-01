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
            {"name": "Base", "yearly_price_per_month_paise": 3_500_000, "monthly_price_per_month_paise": 4_550_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "razorpay"},
            {"name": "Professional", "yearly_price_per_month_paise": 9_500_000, "monthly_price_per_month_paise": 12_350_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
            {"name": "Enterprise", "yearly_price_per_month_paise": 17_500_000, "monthly_price_per_month_paise": 22_750_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
        ],
        "pricing_catalog_version": "2027-01-01", "default_billing_period": "yearly", "monthly_uplift_percent": 30, "yearly_savings_vs_monthly_percent": 23.08,
    }, 1)
    runner.check_pricing_catalogue()
    assert runner.results[-1].outcome == "PASS"


def test_pricing_contract_helper_rejects_wrong_amounts():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    runner = AcceptanceRunner()
    runner.request = lambda url, token=None: (200, {
        "items": [
            {"name": "Free", "yearly_price_per_month_paise": 0, "monthly_price_per_month_paise": 0, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": None},
            {"name": "Base", "yearly_price_per_month_paise": 3_500_000, "monthly_price_per_month_paise": 4_500_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "razorpay"},
            {"name": "Professional", "yearly_price_per_month_paise": 9_500_000, "monthly_price_per_month_paise": 12_350_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
            {"name": "Enterprise", "yearly_price_per_month_paise": 17_500_000, "monthly_price_per_month_paise": 22_750_000, "gst_rate_percent": 18, "payment_methods": [], "recommended_payment_method": "bank_transfer"},
        ],
        "pricing_catalog_version": "2027-01-01", "default_billing_period": "yearly", "monthly_uplift_percent": 30, "yearly_savings_vs_monthly_percent": 23.08,
    }, 1)
    runner.check_pricing_catalogue()
    assert runner.results[-1].outcome == "FAIL"
    assert "Base price" in runner.results[-1].detail



def test_cors_preflight_accepts_exact_origin_method_and_authorization_header():
    from scripts.customer_acceptance_v0221 import cors_preflight_errors

    headers = {
        "Access-Control-Allow-Origin": "http://localhost:3000",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Accept, Authorization, Content-Type",
    }
    assert cors_preflight_errors(
        200,
        headers,
        browser_origin="http://localhost:3000",
        requested_method="GET",
        requested_headers=("authorization",),
    ) == []


def test_cors_preflight_rejects_wrong_origin_and_missing_headers():
    from scripts.customer_acceptance_v0221 import cors_preflight_errors

    errors = cors_preflight_errors(
        200,
        {
            "Access-Control-Allow-Origin": "http://localhost:3000",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
        },
        browser_origin="http://127.0.0.1:3000",
        requested_method="GET",
        requested_headers=("authorization",),
    )
    assert any("does not exactly match" in error for error in errors)
    assert any("authorization" in error for error in errors)


def test_cors_preflight_rejects_missing_requested_method_and_bad_status():
    from scripts.customer_acceptance_v0221 import cors_preflight_errors

    errors = cors_preflight_errors(
        400,
        {
            "Access-Control-Allow-Origin": "http://localhost:3000",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
        },
        browser_origin="http://localhost:3000",
        requested_method="GET",
        requested_headers=(),
    )
    assert any("HTTP 400" in error for error in errors)
    assert any("does not include GET" in error for error in errors)


def test_workspace_contract_accepts_matching_oidc_membership_and_preference():
    from scripts.customer_acceptance_v0221 import workspace_payload_errors

    assert workspace_payload_errors(
        {"subject": "oidc-subject-123"},
        {
            "items": [{"id": "org_existing", "role": "owner"}],
            "default_organization_id": "org_existing",
        },
        {"default_organization_id": "org_existing"},
        {"organization_id": "org_existing", "subject": "oidc-subject-123", "role": "owner"},
        {"items": [{"id": "project-1", "name": "API"}]},
        "org_existing",
    ) == []


def test_workspace_contract_rejects_missing_membership_or_wrong_preferred_workspace():
    from scripts.customer_acceptance_v0221 import workspace_payload_errors

    errors = workspace_payload_errors(
        {"subject": "oidc-subject-123"},
        {"items": [], "default_organization_id": None},
        {"default_organization_id": "org_other"},
        {"organization_id": "org_existing", "subject": "different-subject", "role": "owner"},
        {"items": []},
        "org_existing",
    )
    assert any("not a membership" in error for error in errors)
    assert any("preferred workspace" in error for error in errors)
    assert any("does not match" in error for error in errors)


def test_acceptance_runner_uses_canonical_localhost_dashboard_origin(monkeypatch):
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    monkeypatch.delenv("BYOC_DASHBOARD_URL", raising=False)
    monkeypatch.delenv("BYOC_BROWSER_ORIGIN", raising=False)
    runner = AcceptanceRunner()
    assert runner.dashboard_url == "http://localhost:3000"
    assert runner.browser_origin == "http://localhost:3000"


def test_acceptance_runner_rejects_browser_origin_with_path():
    import pytest
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    with pytest.raises(ValueError, match=r"exact HTTP\(S\) origin"):
        AcceptanceRunner(browser_origin="http://localhost:3000/pricing")


def test_preflight_checks_all_nine_browser_facing_service_origins():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner, CORS_PROBES

    class AllowedPreflightRunner(AcceptanceRunner):
        def __init__(self):
            super().__init__(browser_origin="http://localhost:3000")
            self.probed = []

        def preflight(self, url, *, origin, requested_method, requested_headers):
            self.probed.append((url, requested_method, requested_headers))
            return 200, {
                "access-control-allow-origin": origin,
                "access-control-allow-methods": "GET, POST, OPTIONS",
                "access-control-allow-headers": ", ".join(requested_headers),
            }, 1

    runner = AllowedPreflightRunner()
    runner.check_cors_preflight()

    assert len(runner.probed) == len(CORS_PROBES) == 9
    assert all(result.outcome == "PASS" for result in runner.results)
    organizations_probe = next(item for item in runner.probed if item[0].endswith("/v1/organizations"))
    assert organizations_probe[1:] == ("POST", ("authorization", "content-type"))


def test_preflight_marks_an_api_as_failed_when_browser_origin_is_not_allowed():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    class WrongOriginRunner(AcceptanceRunner):
        def preflight(self, url, *, origin, requested_method, requested_headers):
            return 200, {
                "access-control-allow-origin": "http://127.0.0.1:3000",
                "access-control-allow-methods": "GET, OPTIONS",
                "access-control-allow-headers": ", ".join(requested_headers),
            }, 1

    runner = WrongOriginRunner(browser_origin="http://localhost:3000")
    runner.check_cors_preflight()
    assert len(runner.results) == 9
    assert all(result.outcome == "FAIL" for result in runner.results)


def test_customer_acceptance_checks_workspace_restore_without_mutating_data():
    from scripts.customer_acceptance_v0221 import AcceptanceRunner

    class ReadOnlyCustomerRunner(AcceptanceRunner):
        def request(self, url, token=None):
            assert token == "do-not-log-this-token"
            if url.endswith("/v1/me"):
                payload = {"subject": "sub-customer-1"}
            elif url.endswith("/v1/organizations"):
                payload = {"items": [{"id": "org_existing"}], "default_organization_id": "org_existing"}
            elif url.endswith("/v1/me/workspace"):
                payload = {"default_organization_id": "org_existing"}
            elif url.endswith("/membership"):
                payload = {"organization_id": "org_existing", "subject": "sub-customer-1", "role": "owner"}
            elif url.endswith("/projects"):
                payload = {"items": []}
            elif url.endswith("/billing"):
                payload = {"plan_name": "Free", "subscription_status": "free"}
            elif url.endswith("/usage"):
                payload = {"items": []}
            else:
                return 403, {"detail": "paid feature is gated"}, 1
            return 200, payload, 1

    runner = ReadOnlyCustomerRunner()
    runner.check_customer("do-not-log-this-token", "org_existing")

    workspace_result = next(
        result for result in runner.results
        if result.name == "customer workspace restoration contract"
    )
    assert workspace_result.outcome == "PASS"
    report = str(runner.summary("customer"))
    assert "do-not-log-this-token" not in report
