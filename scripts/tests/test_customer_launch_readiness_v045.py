from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def source(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_launch_readiness_uses_real_tenant_scoped_api_routes() -> None:
    dashboard = source("web/dashboard/app/console/onboarding/page.tsx")
    contracts = [
        ("services/entitlements-service/app/main.py", "/v1/organizations/{org_id}/usage", "/v1/organizations/${org}/usage"),
        ("services/provisioning-service/app/main.py", "/v1/organizations/{org_id}/provisioning/targets", "/v1/organizations/${org}/provisioning/targets"),
        ("services/provisioning-service/app/main.py", "/v1/organizations/{org_id}/provisioning/stacks", "/v1/organizations/${org}/provisioning/stacks"),
        ("services/github-integration-service/app/main.py", "/v1/organizations/{org_id}/github/installations", "/v1/organizations/${org}/github/installations"),
        ("services/github-integration-service/app/main.py", "/v1/organizations/{org_id}/github/repositories", "/v1/organizations/${org}/github/repositories"),
        ("services/pipeline-service/app/main.py", "/v1/organizations/{org_id}/pipelines/configs", "/v1/organizations/${org}/pipelines/configs"),
        ("services/pipeline-service/app/main.py", "/v1/organizations/{org_id}/pipeline-runs", "/v1/organizations/${org}/pipeline-runs?limit=10"),
        ("services/infrastructure-service/app/main.py", "/v1/organizations/{org_id}/infrastructure/inventory", "/v1/organizations/${org}/infrastructure/inventory?limit=100"),
        ("services/architecture-advisor-service/app/finops.py", "/v1/finops/overview", "/v1/finops/overview?org_id=${org}"),
        ("services/architecture-advisor-service/app/finops.py", "/v1/finops/budgets", "/v1/finops/budgets?org_id=${org}"),
        ("services/provisioning-service/app/main.py", "/v1/organizations/{org_id}/governance/compliance/posture", "/v1/organizations/${org}/governance/compliance/posture"),
        ("services/provisioning-service/app/main.py", "/v1/organizations/{org_id}/provisioning/audit/integrity", "/v1/organizations/${org}/provisioning/audit/integrity?limit=10000"),
    ]
    service_sources = {relative: source(relative) for relative, _, _ in contracts}
    for relative, route, dashboard_path in contracts:
        assert route in service_sources[relative], f"Missing service API contract in {relative}: {route}"
        assert dashboard_path in dashboard, f"Dashboard does not consume API route: {route}"


def test_launch_readiness_is_authenticated_fresh_and_read_only() -> None:
    dashboard = source("web/dashboard/app/console/onboarding/page.tsx")
    assert "getAccessToken" in dashboard
    assert "Authorization: `Bearer ${accessToken}`" in dashboard
    assert "forceRefresh: true" in dashboard
    assert 'cache: "no-store"' in dashboard
    assert "read_only_live_api_checks" in dashboard
    assert "not a certification" in dashboard
    assert 'method: "POST"' not in dashboard
    assert 'method: "PUT"' not in dashboard
    assert 'method: "PATCH"' not in dashboard
    assert 'method: "DELETE"' not in dashboard


def test_launch_readiness_is_registered_in_console_navigation() -> None:
    navigation = source("web/dashboard/lib/console-navigation.ts")
    assert 'href: "/console/onboarding"' in navigation
    assert 'label: "Launch readiness"' in navigation
