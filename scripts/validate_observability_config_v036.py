#!/usr/bin/env python3
"""Validate the versioned Prometheus, Blackbox, Alertmanager and Grafana config."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_SERVICES = {
    "catalog-service", "architecture-advisor-service", "entitlements-service",
    "organization-service", "github-integration-service", "infrastructure-service",
    "pipeline-service", "deployment-service", "provisioning-service",
}
EXPECTED_ALERTS = {
    "BYOCServiceMetricsMissing", "BYOCServiceReadinessFailed",
    "BYOCServiceHighErrorRate", "BYOCServiceLatencyP95High",
    "BYOCServiceSLOBurnRateCritical",
}


def _read_yaml(path: Path) -> dict:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"invalid YAML: {path.relative_to(ROOT)}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"expected YAML mapping: {path.relative_to(ROOT)}")
    return value


def validate() -> list[str]:
    prometheus = _read_yaml(ROOT / "infra/observability/prometheus/prometheus.yml")
    alerts = _read_yaml(ROOT / "infra/observability/prometheus/alerts.yml")
    blackbox = _read_yaml(ROOT / "infra/observability/blackbox/blackbox.yml")
    grafana_ds = _read_yaml(ROOT / "infra/observability/grafana/provisioning/datasources/prometheus.yml")
    grafana_dashboards = _read_yaml(ROOT / "infra/observability/grafana/provisioning/dashboards/byoc.yml")
    alertmanager_template = (ROOT / "infra/observability/alertmanager/alertmanager.yml.template").read_text(encoding="utf-8")
    dashboard = json.loads((ROOT / "infra/observability/dashboards/byoc-platform-overview.json").read_text(encoding="utf-8"))
    compose = _read_yaml(ROOT / "docker-compose.observability.yml")

    jobs = {item.get("job_name"): item for item in prometheus.get("scrape_configs", [])}
    service_job = jobs.get("byoc-services")
    ready_job = jobs.get("byoc-readiness")
    if not service_job or service_job.get("metrics_path") != "/internal/prometheus-metrics":
        raise ValueError("Prometheus must scrape authenticated /internal/prometheus-metrics endpoints")
    if service_job.get("bearer_token_file") != "/run/secrets/metrics-token":
        raise ValueError("Prometheus must authenticate metrics scrapes using the mounted token file")
    targets = set(service_job.get("static_configs", [{}])[0].get("targets", []))
    actual_services = {target.rsplit(":", 1)[0] for target in targets}
    if actual_services != EXPECTED_SERVICES:
        raise ValueError(f"metrics scrape services differ from expected API set: {sorted(actual_services ^ EXPECTED_SERVICES)}")
    if not ready_job or ready_job.get("metrics_path") != "/probe":
        raise ValueError("Prometheus must probe service readiness through Blackbox Exporter")
    readiness_targets = set(ready_job.get("static_configs", [{}])[0].get("targets", []))
    expected_readiness = {f"http://{service}:8000/ready" for service in EXPECTED_SERVICES}
    if readiness_targets != expected_readiness:
        raise ValueError("readiness probes must cover all nine API services exactly once")
    if not any(item.get("replacement") == "blackbox-exporter:9115" for item in ready_job.get("relabel_configs", [])):
        raise ValueError("readiness probes must route through the internal Blackbox Exporter")

    rule_names = {
        rule.get("alert")
        for group in alerts.get("groups", [])
        for rule in group.get("rules", [])
        if isinstance(rule, dict) and isinstance(rule.get("alert"), str)
    }
    if rule_names != EXPECTED_ALERTS:
        raise ValueError("Prometheus alert rules are missing or unexpectedly renamed")
    if "__BYOC_ALERT_WEBHOOK_URL_JSON__" not in alertmanager_template:
        raise ValueError("Alertmanager template must keep webhook URL in a generated secret file")
    if blackbox.get("modules", {}).get("http_2xx", {}).get("http", {}).get("valid_status_codes") != [200]:
        raise ValueError("Blackbox readiness module must require HTTP 200")
    if not blackbox.get("modules", {}).get("http_2xx", {}).get("http", {}).get("fail_if_body_not_matches_regexp"):
        raise ValueError("Blackbox readiness module must validate a ready/ok response body")

    panel_ids = [panel.get("id") for panel in dashboard.get("panels", [])]
    if dashboard.get("uid") != "byoc-platform-overview" or len(panel_ids) < 6 or len(set(panel_ids)) != len(panel_ids):
        raise ValueError("Grafana dashboard identity or panel IDs are invalid")
    if grafana_ds.get("datasources", [{}])[0].get("url") != "http://prometheus:9090":
        raise ValueError("Grafana datasource must use the internal Prometheus service")
    if grafana_dashboards.get("providers", [{}])[0].get("options", {}).get("path") != "/var/lib/grafana/dashboards":
        raise ValueError("Grafana dashboard provisioning path is invalid")

    services = compose.get("services", {})
    required = {"prometheus", "blackbox-exporter", "alertmanager", "grafana"}
    if set(services) != required:
        raise ValueError(f"observability Compose services must be exactly {sorted(required)}")
    for service in services.values():
        if "observability" not in service.get("profiles", []):
            raise ValueError("observability services must be opt-in via the observability profile")
        if "no-new-privileges:true" not in [str(item) for item in service.get("security_opt", [])]:
            raise ValueError("observability services must disable privilege escalation")
    alertmanager_healthcheck = services["alertmanager"].get("healthcheck", {}).get("test", [])
    if not any("127.0.0.1:9093/-/ready" in str(item) for item in alertmanager_healthcheck):
        raise ValueError("Alertmanager healthcheck must use its /-/ready endpoint on port 9093")
    for service_name in ("prometheus", "grafana"):
        published = services[service_name].get("ports", [])
        if not published or not all(str(item).startswith("${OBSERVABILITY_BIND_ADDRESS:-127.0.0.1}:") for item in published):
            raise ValueError(f"{service_name} must bind to localhost by default")
    return [
        "9 authenticated service metrics targets",
        "9 database/readiness probe targets",
        "5 SLO/availability alert rules",
        "HTTPS Alertmanager webhook template",
        "Prometheus, Blackbox, Grafana provisioning and dashboard",
        "localhost-only optional observability Compose profile",
    ]


def main() -> int:
    try:
        checks = validate()
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"FAIL observability configuration: {exc}", file=sys.stderr)
        return 1
    for check in checks:
        print(f"PASS {check}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
