# BYOC production observability — v0.36

## Scope and deployment model

This release adds low-cardinality HTTP metrics and structured request logs to the nine API services, authenticated Prometheus scraping, readiness probes, SLO alerts, an Alertmanager HTTPS webhook and a provisioned Grafana overview dashboard. `docker-compose.observability.yml` is an optional Compose deployment for local and staging environments. It is not a Kubernetes Operator, managed Prometheus integration or a substitute for a production HA monitoring service.

For a production Kubernetes control plane, scrape each service Pod directly (not only a load-balanced ClusterIP) using the authenticated `/internal/prometheus-metrics` endpoint and mount the same independently managed metrics token through the cluster secret manager. Keep the metrics and readiness paths on the private cluster network. Do not expose Prometheus, Alertmanager or Grafana directly to the public internet.

## Secret configuration

Set these values in the host `.env` file or an external secret manager. Use independent, randomly generated values; never reuse `INTERNAL_SERVICE_KEY` as the metrics token.

- `BYOC_METRICS_TOKEN`: at least 32 characters, dedicated to metrics scraping.
- `GRAFANA_ADMIN_PASSWORD`: at least 24 characters, different from the metrics token.
- `BYOC_ALERT_WEBHOOK_URL`: HTTPS Alertmanager webhook destination. Treat query parameters as credentials.
- `BYOC_RUNBOOK_BASE_URL`: HTTPS base URL for operator runbooks.

The generator reads the project `.env` as data (it does not execute it), validates all inputs and YAML, then writes `secrets/metrics_token.txt`, `secrets/grafana_admin_password.txt`, `secrets/alertmanager.yml` and `secrets/alerts.yml` atomically with owner-only file permissions. `secrets/` is ignored by Git. Do not copy these files into unencrypted backups or artifacts.

```bash
source .venv/bin/activate
python scripts/prepare_observability_v036.py
python scripts/validate_observability_config_v036.py
make up-observability-v036
```

The Compose overlay binds Prometheus and Grafana to `127.0.0.1` by default. Change `OBSERVABILITY_BIND_ADDRESS` only when a firewall, TLS-terminating reverse proxy and strong access control are in place. Anonymous Grafana access and public sign-up are disabled. The webhook URL and admin password are file-mounted, not printed into logs.

## Metrics and privacy

The HTTP middleware exposes:

- `byoc_http_requests_total{service,method,route,status}`
- `byoc_http_request_duration_seconds` histogram
- `byoc_http_requests_in_flight{service}`
- `byoc_service_info{service,version}`

Only registered route templates are used as metric labels. Raw URLs, query strings, request/response bodies, authorization headers, tenant IDs, user IDs and client IP addresses are not included in metrics or request logs. `/internal/prometheus-metrics` is hidden when no token is configured and returns 404 for an invalid token. Prometheus must use the dedicated bearer token file.

The counters are process-local. Run one Uvicorn worker per container/pod and scale horizontally with one scrape target per replica. Do not put several Uvicorn worker processes behind one scrape endpoint; process-local counters would be under-reported. If adopting multiple workers per pod, use a multiprocess-safe metrics backend before changing this rule.

## Availability objectives and alerts

The recording and alert rules target a 99.9% successful-request SLO (5xx-based, excluding client 4xx responses). Alerts cover missing authenticated metrics scrapes, failed readiness probes, 5xx rate above 5%, p95 latency above two seconds, and multi-window SLO burn above 14.4x. Alert thresholds are starting operational defaults; review them against real traffic and agreed customer-facing SLOs before publishing contractual availability commitments.

Prometheus retention defaults to 15 days / 15 GB in the optional Compose stack. It is monitoring data, not the platform's audit store. Back it up only if required by your operational policy; do not use it as a source of truth for deployment or billing state.

## Rotation and incident handling

1. Generate a new metrics token and update the Prometheus token file and all nine API service environments in a coordinated rollout.
2. Verify that all nine scrape targets return `up=1`; only then revoke the old token.
3. Rotate the Grafana administrator password through the secret manager and restart Grafana.
4. Rotate or revoke the alert webhook in its provider if the URL is exposed; regenerate `alertmanager.yml` and restart Alertmanager.
5. Preserve request IDs and deployment/audit event IDs when investigating an alert. Never attach raw secrets, customer state files or unredacted request bodies to an incident ticket.

Use `docs/operations/incident-response-v036.md` for severity classification, incident ownership, containment and customer communication. Review alert delivery with a real test alert before enabling production paging.
