#!/usr/bin/env python3
"""Read-only BYOC staging/customer acceptance probe (v0.25.0).

This tool never creates, updates, deletes, provisions, deploys, or charges anything.
It checks service health, public routes, API contracts, and (when supplied) one
customer's read-only authenticated views. Tokens are read only from the environment
and are never printed or written to the JSON report.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

USER_AGENT = "BYOC-Customer-Acceptance/0.25.0"

SERVICE_DEFAULTS: dict[str, str] = {
    "catalog": "http://127.0.0.1:8001",
    "advisor": "http://127.0.0.1:8002",
    "entitlements": "http://127.0.0.1:8003",
    "organizations": "http://127.0.0.1:8004",
    "github": "http://127.0.0.1:8005",
    "pipelines": "http://127.0.0.1:8006",
    "deployments": "http://127.0.0.1:8007",
    "infrastructure": "http://127.0.0.1:8008",
    "provisioning": "http://127.0.0.1:8009",
}

SERVICE_ENV: dict[str, str] = {
    "catalog": "BYOC_CATALOG_URL",
    "advisor": "BYOC_ADVISOR_URL",
    "entitlements": "BYOC_ENTITLEMENTS_URL",
    "organizations": "BYOC_ORGANIZATIONS_URL",
    "github": "BYOC_GITHUB_URL",
    "pipelines": "BYOC_PIPELINES_URL",
    "deployments": "BYOC_DEPLOYMENTS_URL",
    "infrastructure": "BYOC_INFRASTRUCTURE_URL",
    "provisioning": "BYOC_PROVISIONING_URL",
}

# Method + path pairs are deliberately read-only. This confirms that the routes
# documented by the product capability matrix are actually published by each API.
EXPECTED_ROUTES: dict[str, tuple[tuple[str, str], ...]] = {
    "catalog": (("GET", "/v1/catalog"), ("GET", "/v1/catalog/{item_id}")),
    "advisor": (
        ("POST", "/v1/recommendations"),
        ("POST", "/v1/architectures/customize"),
        ("GET", "/v1/architectures"),
        ("POST", "/v1/cost-estimates"),
    ),
    "entitlements": (
        ("GET", "/v1/plans"),
        ("GET", "/v1/organizations/{org_id}/usage"),
        ("GET", "/v1/organizations/{org_id}/billing"),
        ("POST", "/v1/organizations/{org_id}/billing/checkout"),
        ("POST", "/v1/organizations/{org_id}/billing/razorpay/verify"),
        ("POST", "/v1/webhooks/razorpay"),
        ("POST", "/v1/organizations/{org_id}/billing/orders/{order_id}/bank-transfer"),
        ("POST", "/v1/organizations/{org_id}/billing/orders/{order_id}/cancel"),
        ("GET", "/v1/organizations/{org_id}/billing/invoices"),
    ),
    "organizations": (
        ("GET", "/v1/me"),
        ("GET", "/v1/organizations"),
        ("GET", "/v1/me/workspace"),
        ("GET", "/v1/organizations/{org_id}/membership"),
        ("GET", "/v1/organizations/{org_id}/projects"),
    ),
    "github": (
        ("GET", "/v1/organizations/{org_id}/github/installations"),
        ("GET", "/v1/organizations/{org_id}/github/repositories"),
    ),
    "pipelines": (
        ("GET", "/v1/organizations/{org_id}/pipelines/configs"),
        ("GET", "/v1/organizations/{org_id}/pipeline-runs"),
    ),
    "deployments": (
        ("GET", "/v1/organizations/{org_id}/deployment-targets"),
        ("GET", "/v1/organizations/{org_id}/deployments"),
        ("GET", "/v1/organizations/{org_id}/previews"),
    ),
    "infrastructure": (
        ("GET", "/v1/organizations/{org_id}/infrastructure/connections"),
        ("GET", "/v1/organizations/{org_id}/infrastructure/agents"),
        ("GET", "/v1/organizations/{org_id}/infrastructure/inventory"),
        ("GET", "/v1/organizations/{org_id}/infrastructure/adoption/capabilities"),
    ),
    "provisioning": (
        ("GET", "/v1/templates"),
        ("GET", "/v1/organizations/{org_id}/provisioning/targets"),
        ("GET", "/v1/organizations/{org_id}/provisioning/stacks"),
        ("GET", "/v1/organizations/{org_id}/governance/policies"),
        ("GET", "/v1/organizations/{org_id}/governance/compliance/posture"),
        ("GET", "/v1/organizations/{org_id}/provisioning/audit/integrity"),
    ),
}

# Customer-specific checks split into core account/workspace views and optional
# feature surfaces. A Free plan may correctly receive 402/403 on paid surfaces.
FEATURE_CUSTOMER_GETS: tuple[tuple[str, str], ...] = (
    ("advisor", "/v1/architectures?org_id={org_id}"),
    ("github", "/v1/organizations/{org_id}/github/installations"),
    ("github", "/v1/organizations/{org_id}/github/repositories"),
    ("pipelines", "/v1/organizations/{org_id}/pipelines/configs"),
    ("pipelines", "/v1/organizations/{org_id}/pipeline-runs"),
    ("deployments", "/v1/organizations/{org_id}/deployment-targets"),
    ("deployments", "/v1/organizations/{org_id}/deployments"),
    ("infrastructure", "/v1/organizations/{org_id}/infrastructure/connections"),
    ("infrastructure", "/v1/organizations/{org_id}/infrastructure/inventory"),
    ("infrastructure", "/v1/organizations/{org_id}/infrastructure/adoption/capabilities"),
    ("provisioning", "/v1/organizations/{org_id}/provisioning/targets"),
    ("provisioning", "/v1/organizations/{org_id}/provisioning/stacks"),
    ("provisioning", "/v1/organizations/{org_id}/governance/policies"),
    ("provisioning", "/v1/organizations/{org_id}/governance/compliance/posture"),
    ("provisioning", "/v1/organizations/{org_id}/provisioning/audit/integrity"),
)

# Browser CORS probes use real read-only routes. Authorization is included on
# authenticated APIs to exercise the preflight path used by the dashboard.
CORS_PROBES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "catalog": ("/v1/catalog", "GET", ("content-type",)),
    "advisor": ("/v1/recommendations", "POST", ("authorization", "content-type")),
    "entitlements": (
        "/v1/organizations/org_cors_probe/billing/checkout",
        "POST",
        ("authorization", "content-type"),
    ),
    "organizations": ("/v1/organizations", "POST", ("authorization", "content-type")),
    "github": (
        "/v1/organizations/org_cors_probe/github/install-url",
        "POST",
        ("authorization", "content-type"),
    ),
    "pipelines": (
        "/v1/organizations/org_cors_probe/registries",
        "POST",
        ("authorization", "content-type"),
    ),
    "deployments": (
        "/v1/organizations/org_cors_probe/deployment-targets",
        "POST",
        ("authorization", "content-type"),
    ),
    "infrastructure": (
        "/v1/organizations/org_cors_probe/infrastructure/connections",
        "POST",
        ("authorization", "content-type"),
    ),
    "provisioning": (
        "/v1/organizations/org_cors_probe/provisioning/targets",
        "POST",
        ("authorization", "content-type"),
    ),
}


def cors_preflight_errors(
    status: int,
    headers: dict[str, str],
    *,
    browser_origin: str,
    requested_method: str,
    requested_headers: tuple[str, ...],
) -> list[str]:
    """Return contract violations for an exact-origin browser CORS preflight."""
    normalized = {key.lower(): value.strip() for key, value in headers.items()}
    errors: list[str] = []
    if status not in {200, 204}:
        errors.append(f"preflight returned HTTP {status}")
    allowed_origin = normalized.get("access-control-allow-origin")
    if allowed_origin != browser_origin:
        errors.append("Access-Control-Allow-Origin does not exactly match the dashboard origin")
    allowed_methods = {
        method.strip().upper()
        for method in normalized.get("access-control-allow-methods", "").split(",")
        if method.strip()
    }
    if requested_method.upper() not in allowed_methods:
        errors.append(f"Access-Control-Allow-Methods does not include {requested_method.upper()}")
    allowed_headers = {
        header.strip().lower()
        for header in normalized.get("access-control-allow-headers", "").split(",")
        if header.strip()
    }
    missing_headers = sorted(set(requested_headers) - allowed_headers)
    if missing_headers:
        errors.append("Access-Control-Allow-Headers is missing: " + ", ".join(missing_headers))
    return errors


def workspace_payload_errors(
    me_payload: Any,
    organizations_payload: Any,
    preference_payload: Any,
    membership_payload: Any,
    projects_payload: Any,
    expected_organization_id: str,
) -> list[str]:
    """Verify that a signed-in subject still owns the selected workspace membership."""
    errors: list[str] = []
    subject = me_payload.get("subject") if isinstance(me_payload, dict) else None
    if not isinstance(subject, str) or not subject.strip():
        errors.append("authenticated profile did not return an OIDC subject")

    org_items = organizations_payload.get("items") if isinstance(organizations_payload, dict) else None
    if not isinstance(org_items, list):
        errors.append("organization list must contain an items array")
    elif not any(
        isinstance(item, dict) and item.get("id") == expected_organization_id
        for item in org_items
    ):
        errors.append("requested workspace is not a membership of the authenticated account")

    listed_default = (
        organizations_payload.get("default_organization_id")
        if isinstance(organizations_payload, dict)
        else None
    )
    if listed_default != expected_organization_id:
        errors.append("organization list did not restore the expected preferred workspace")

    preferred = (
        preference_payload.get("default_organization_id")
        if isinstance(preference_payload, dict)
        else None
    )
    if preferred != expected_organization_id:
        errors.append("workspace preference endpoint did not restore the expected workspace")

    if not isinstance(membership_payload, dict):
        errors.append("workspace membership response must be an object")
    else:
        if membership_payload.get("organization_id") != expected_organization_id:
            errors.append("workspace membership belongs to a different organization")
        if subject and membership_payload.get("subject") != subject:
            errors.append("workspace membership subject does not match the authenticated account")
        role = membership_payload.get("role")
        if not isinstance(role, str) or not role.strip():
            errors.append("workspace membership did not return a role")

    if not isinstance(projects_payload, dict) or not isinstance(projects_payload.get("items"), list):
        errors.append("workspace projects response must contain an items array")
    return errors


@dataclass
class CheckResult:
    name: str
    target: str
    outcome: str
    status_code: int | None = None
    detail: str = ""
    elapsed_ms: int | None = None


class AcceptanceRunner:
    def __init__(
        self,
        *,
        timeout: float = 8.0,
        require_paid: bool = False,
        browser_origin: str | None = None,
    ) -> None:
        self.timeout = timeout
        self.require_paid = require_paid
        self.results: list[CheckResult] = []
        self.service_urls = {
            name: os.getenv(SERVICE_ENV[name], default).rstrip("/")
            for name, default in SERVICE_DEFAULTS.items()
        }
        self.dashboard_url = os.getenv("BYOC_DASHBOARD_URL", "http://localhost:3000").rstrip("/")
        configured_origin = browser_origin or os.getenv("BYOC_BROWSER_ORIGIN", "").strip()
        if not configured_origin:
            parsed = urlsplit(self.dashboard_url)
            configured_origin = f"{parsed.scheme}://{parsed.netloc}"
        parsed_origin = urlsplit(configured_origin)
        if (
            parsed_origin.scheme not in {"http", "https"}
            or not parsed_origin.netloc
            or parsed_origin.path not in {"", "/"}
            or parsed_origin.query
            or parsed_origin.fragment
        ):
            raise ValueError("Browser origin must be an exact HTTP(S) origin without a path, query or fragment")
        self.browser_origin = f"{parsed_origin.scheme}://{parsed_origin.netloc}"

    def request(self, url: str, token: str | None = None) -> tuple[int, Any, int]:
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(url, headers=headers, method="GET")
        started = time.monotonic()
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(2_000_000)
                status = int(response.status)
                content_type = response.headers.get("Content-Type", "")
        except HTTPError as exc:
            raw = exc.read(32_000)
            status = int(exc.code)
            content_type = exc.headers.get("Content-Type", "")
        except (URLError, TimeoutError, OSError) as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            raise ConnectionError(type(exc).__name__) from None
        elapsed = int((time.monotonic() - started) * 1000)
        body: Any = None
        if "json" in content_type.lower():
            try:
                body = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                body = None
        else:
            body = raw.decode("utf-8", errors="replace")
        return status, body, elapsed

    def preflight(
        self,
        url: str,
        *,
        origin: str,
        requested_method: str,
        requested_headers: tuple[str, ...],
    ) -> tuple[int, dict[str, str], int]:
        headers = {
            "Origin": origin,
            "Access-Control-Request-Method": requested_method.upper(),
            "User-Agent": USER_AGENT,
        }
        if requested_headers:
            headers["Access-Control-Request-Headers"] = ", ".join(requested_headers)
        request = Request(url, headers=headers, method="OPTIONS")
        started = time.monotonic()
        try:
            with urlopen(request, timeout=self.timeout) as response:
                status = int(response.status)
                response_headers = {key.lower(): value for key, value in response.headers.items()}
        except HTTPError as exc:
            status = int(exc.code)
            response_headers = {key.lower(): value for key, value in exc.headers.items()}
        except (URLError, TimeoutError, OSError) as exc:
            raise ConnectionError(type(exc).__name__) from None
        elapsed = int((time.monotonic() - started) * 1000)
        return status, response_headers, elapsed

    def check_cors_preflight(self) -> None:
        for service, (path, requested_method, requested_headers) in CORS_PROBES.items():
            url = f"{self.service_urls[service]}{path}"
            try:
                status, headers, elapsed = self.preflight(
                    url,
                    origin=self.browser_origin,
                    requested_method=requested_method,
                    requested_headers=requested_headers,
                )
            except ConnectionError as exc:
                self.results.append(
                    CheckResult(f"{service} browser CORS", url, "FAIL", detail=f"Preflight connection failed ({exc})")
                )
                continue
            errors = cors_preflight_errors(
                status,
                headers,
                browser_origin=self.browser_origin,
                requested_method=requested_method,
                requested_headers=requested_headers,
            )
            if errors:
                self.results.append(
                    CheckResult(f"{service} browser CORS", url, "FAIL", status, "; ".join(errors), elapsed)
                )
            else:
                self.results.append(
                    CheckResult(
                        f"{service} browser CORS",
                        url,
                        "PASS",
                        status,
                        f"Exact origin {self.browser_origin}; {requested_method} and required request headers allowed",
                        elapsed,
                    )
                )

    def add_http_check(
        self,
        name: str,
        url: str,
        *,
        token: str | None = None,
        allowed: set[int] | None = None,
        gated: set[int] | None = None,
    ) -> tuple[int | None, Any]:
        try:
            status, body, elapsed = self.request(url, token)
        except ConnectionError as exc:
            self.results.append(CheckResult(name, url, "FAIL", detail=f"Connection failed ({exc})"))
            return None, None

        allowed = allowed or {200}
        gated = gated or set()
        if status in allowed:
            outcome = "PASS"
            detail = "HTTP response accepted"
        elif status in gated and not self.require_paid:
            outcome = "GATED"
            detail = "Paid feature correctly returned an access-denied response for a non-paid acceptance run"
        else:
            outcome = "FAIL"
            detail = f"Unexpected HTTP status {status}"
        self.results.append(CheckResult(name, url, outcome, status, detail, elapsed))
        return status, body

    def check_pricing_catalogue(self) -> None:
        base_url = self.service_urls["entitlements"]
        status, payload = self.add_http_check("public four-plan INR pricing catalogue", f"{base_url}/v1/plans")
        if status != 200 or not isinstance(payload, dict):
            return
        items = payload.get("items")
        expected = {
            "Free": (0, 0),
            "Base": (3_500_000, 4_550_000),
            "Professional": (9_500_000, 12_350_000),
            "Enterprise": (17_500_000, 22_750_000),
        }
        errors: list[str] = []
        if payload.get("pricing_catalog_version") != "2027-01-01":
            errors.append("pricing catalogue version must match the effective 2027-01-01 price schedule")
        if not isinstance(items, list) or [item.get("name") for item in items if isinstance(item, dict)] != list(expected):
            errors.append("pricing catalogue must contain exactly Free, Base, Professional and Enterprise in order")
        else:
            for item in items:
                name = item["name"]
                if (item.get("yearly_price_per_month_paise"), item.get("monthly_price_per_month_paise")) != expected[name]:
                    errors.append(f"{name} price does not match the published INR contract")
                if item.get("gst_rate_percent") != 18:
                    errors.append(f"{name} GST rate must be 18 percent")
                if name == "Free" and item.get("payment_methods") != []:
                    errors.append("Free plan must not require or expose a payment method")
                if name != "Free" and item.get("recommended_payment_method") != {"Base": "razorpay", "Professional": "bank_transfer", "Enterprise": "bank_transfer"}[name]:
                    errors.append(f"{name} recommended payment method does not match pricing policy")
        if payload.get("default_billing_period") != "yearly" or payload.get("monthly_uplift_percent") != 30 or payload.get("yearly_savings_vs_monthly_percent") != 23.08:
            errors.append("billing toggle defaults or yearly savings calculation are invalid")
        if errors:
            self.results.append(CheckResult("four-plan pricing contract", f"{base_url}/v1/plans", "FAIL", status, "; ".join(errors)))
        else:
            self.results.append(CheckResult("four-plan pricing contract", f"{base_url}/v1/plans", "PASS", status, "Four INR plans, 18% GST, yearly default and monthly uplift verified"))

    def check_dashboard(self) -> None:
        for route in ("/", "/pricing", "/capabilities"):
            self.add_http_check(f"public dashboard {route}", f"{self.dashboard_url}{route}")

    def check_service_health_and_contracts(self, check_openapi: bool = True) -> None:
        for service, base_url in self.service_urls.items():
            status, _ = self.add_http_check(f"{service} health", f"{base_url}/health")
            if status is None or status >= 400:
                continue
            if not check_openapi:
                continue
            status, schema = self.add_http_check(f"{service} OpenAPI", f"{base_url}/openapi.json")
            if status != 200 or not isinstance(schema, dict):
                self.results.append(
                    CheckResult(
                        f"{service} route contract",
                        f"{base_url}/openapi.json",
                        "FAIL",
                        detail="OpenAPI document is unavailable or invalid; route contract was not verified",
                    )
                )
                continue
            paths = schema.get("paths", {})
            missing = [
                f"{method} {path}"
                for method, path in EXPECTED_ROUTES.get(service, ())
                if path not in paths or method.lower() not in paths.get(path, {})
            ]
            if missing:
                self.results.append(
                    CheckResult(
                        f"{service} route contract",
                        f"{base_url}/openapi.json",
                        "FAIL",
                        detail="Missing documented routes: " + ", ".join(missing),
                    )
                )
            else:
                self.results.append(
                    CheckResult(
                        f"{service} route contract",
                        f"{base_url}/openapi.json",
                        "PASS",
                        detail=f"{sum(1 for _ in EXPECTED_ROUTES.get(service, ())) } read-only/public route contracts present",
                    )
                )

    def check_catalog_payload(self) -> None:
        base_url = self.service_urls["catalog"]
        status, payload = self.add_http_check("public architecture catalogue", f"{base_url}/v1/catalog")
        if status != 200:
            return
        errors = catalog_payload_errors(payload)
        if errors:
            self.results.append(
                CheckResult("catalogue maturity contract", f"{base_url}/v1/catalog", "FAIL", status, "; ".join(errors))
            )
        else:
            self.results.append(
                CheckResult("catalogue maturity contract", f"{base_url}/v1/catalog", "PASS", status, "All catalogue entries have explicit reference/limited maturity and capability notes")
            )

    def check_customer(self, token: str, organization_id: str) -> None:
        core_payloads: dict[str, Any] = {}
        workspace_paths = {
            "profile": ("organizations", "/v1/me"),
            "organizations": ("organizations", "/v1/organizations"),
            "preference": ("organizations", "/v1/me/workspace"),
            "membership": ("organizations", f"/v1/organizations/{organization_id}/membership"),
            "projects": ("organizations", f"/v1/organizations/{organization_id}/projects"),
        }
        for check_name, (service, path) in workspace_paths.items():
            url = f"{self.service_urls[service]}{path}"
            status, payload = self.add_http_check(
                f"customer workspace {check_name}", url, token=token
            )
            if status == 200:
                core_payloads[check_name] = payload

        required_workspace_payloads = {"profile", "organizations", "preference", "membership", "projects"}
        if required_workspace_payloads.issubset(core_payloads):
            errors = workspace_payload_errors(
                core_payloads["profile"],
                core_payloads["organizations"],
                core_payloads["preference"],
                core_payloads["membership"],
                core_payloads["projects"],
                organization_id,
            )
            self.results.append(
                CheckResult(
                    "customer workspace restoration contract",
                    f"{self.service_urls['organizations']}/v1/me/workspace",
                    "FAIL" if errors else "PASS",
                    200,
                    "; ".join(errors) if errors else "OIDC subject, membership, selected workspace and projects are consistent",
                )
            )

        for service, path in (
            ("entitlements", f"/v1/organizations/{organization_id}/usage"),
            ("entitlements", f"/v1/organizations/{organization_id}/billing"),
        ):
            self.add_http_check(
                f"customer core {service} {path}",
                f"{self.service_urls[service]}{path}",
                token=token,
            )

        # In a Free-plan run, 402/403 are valid outcomes for premium read surfaces.
        # With --require-paid, every listed surface must be available to the paid member.
        for service, path_template in FEATURE_CUSTOMER_GETS:
            path = path_template.replace("{org_id}", organization_id)
            url = f"{self.service_urls[service]}{path}"
            self.add_http_check(
                f"customer feature {service} {path}",
                url,
                token=token,
                allowed={200},
                gated={402, 403},
            )

        billing_url = f"{self.service_urls['entitlements']}/v1/organizations/{organization_id}/billing"
        try:
            status, payload, elapsed = self.request(billing_url, token)
        except ConnectionError as exc:
            self.results.append(CheckResult("customer subscription state", billing_url, "FAIL", detail=f"Connection failed ({exc})"))
            return
        if status != 200 or not isinstance(payload, dict):
            self.results.append(CheckResult("customer subscription state", billing_url, "FAIL", status, "Billing status could not be read", elapsed))
            return
        plan = str(payload.get("plan_name") or "Free")
        subscription_status = str(payload.get("subscription_status") or "unknown").lower()
        if self.require_paid and (plan.lower() == "free" or subscription_status not in {"active", "trialing"}):
            self.results.append(
                CheckResult(
                    "customer subscription state",
                    billing_url,
                    "FAIL",
                    status,
                    "Paid acceptance requires a non-Free plan with active or trialing subscription status",
                    elapsed,
                )
            )
        else:
            self.results.append(
                CheckResult(
                    "customer subscription state",
                    billing_url,
                    "PASS",
                    status,
                    f"Plan={plan}; subscription_status={subscription_status}",
                    elapsed,
                )
            )

    def summary(self, requested_mode: str) -> dict[str, Any]:
        counts = {key: sum(1 for result in self.results if result.outcome == key) for key in ("PASS", "GATED", "FAIL")}
        mode_label = "preflight" if requested_mode == "preflight" else ("paid-customer" if self.require_paid else "customer")
        return {
            "release": "0.25.0",
            "mode": mode_label,
            "counts": counts,
            "passed": counts["FAIL"] == 0,
            "checks": [asdict(result) for result in self.results],
        }


def catalog_payload_errors(payload: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return ["catalogue response must contain an items array"]
    items = payload["items"]
    if not items:
        errors.append("catalogue returned no architecture entries")
    seen: set[str] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"catalogue item {index} is not an object")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in seen:
            errors.append(f"catalogue item {index} has a missing or duplicate id")
        else:
            seen.add(item_id)
        if item.get("category") not in {"build", "identify", "adapt"}:
            errors.append(f"{item_id or index} has an invalid category")
        if item.get("maturity") not in {"reference", "limited"}:
            errors.append(f"{item_id or index} has an invalid maturity label")
        if "terraform_plan" in item or "customer_id" in item:
            errors.append(f"{item_id or index} exposes customer-specific data")
        note = item.get("capability_note")
        if not isinstance(note, str) or not note.strip() or "planned" in note.lower():
            errors.append(f"{item_id or index} has a missing or misleading capability note")
    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("preflight", "customer"), default="preflight")
    parser.add_argument("--require-paid", action="store_true", help="Require premium read surfaces and active paid status")
    parser.add_argument("--timeout", type=float, default=8.0)
    parser.add_argument("--browser-origin", help="Exact browser origin allowed by the APIs (defaults to BYOC_DASHBOARD_URL origin)")
    parser.add_argument("--skip-dashboard", action="store_true")
    parser.add_argument("--skip-openapi", action="store_true", help="Skip OpenAPI route contract checks when docs are disabled by policy")
    parser.add_argument("--json-report", help="Write a redacted JSON report to this path")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.timeout <= 0:
        print("ERROR: --timeout must be greater than zero", file=sys.stderr)
        return 2

    runner = AcceptanceRunner(
        timeout=args.timeout,
        require_paid=args.require_paid,
        browser_origin=args.browser_origin,
    )
    runner.check_cors_preflight()
    runner.check_service_health_and_contracts(check_openapi=not args.skip_openapi)
    runner.check_catalog_payload()
    runner.check_pricing_catalogue()
    if not args.skip_dashboard:
        runner.check_dashboard()

    if args.mode == "customer":
        token = os.getenv("BYOC_ACCEPTANCE_TOKEN", "").strip()
        organization_id = os.getenv("BYOC_ACCEPTANCE_ORG_ID", "").strip()
        if not token or not organization_id:
            print(
                "ERROR: customer mode requires BYOC_ACCEPTANCE_TOKEN and BYOC_ACCEPTANCE_ORG_ID environment variables. "
                "The token is never printed or saved.",
                file=sys.stderr,
            )
            return 2
        runner.check_customer(token, organization_id)

    summary = runner.summary(args.mode)
    for check in runner.results:
        code = f" [{check.status_code}]" if check.status_code is not None else ""
        elapsed = f" ({check.elapsed_ms} ms)" if check.elapsed_ms is not None else ""
        print(f"{check.outcome:6} {check.name}{code}{elapsed} — {check.detail}")
    counts = summary["counts"]
    print(f"\nSummary: {counts['PASS']} passed, {counts['GATED']} correctly gated, {counts['FAIL']} failed")

    if args.json_report:
        with open(args.json_report, "w", encoding="utf-8") as stream:
            json.dump(summary, stream, indent=2)
            stream.write("\n")
        print(f"Redacted report written to {args.json_report}")

    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
