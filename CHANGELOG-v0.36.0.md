# v0.36.0 — Production operations and observability

- Added `platform_common.observability.ObservabilityMiddleware` and applied it to all nine API services.
- Added low-cardinality Prometheus counters/histograms, JSON request logs and validated `X-Request-ID` propagation.
- Exposed metrics at authenticated `/internal/prometheus-metrics` using a separate `BYOC_METRICS_TOKEN`. The deployment-service's pre-existing `/internal/metrics` queue endpoint is preserved.
- Added readiness checks, Prometheus service metrics and Blackbox readiness targets, SLO/availability recording and alert rules, HTTPS Alertmanager webhook templating, and a Grafana provisioned dashboard.
- Added optional Compose monitoring services and owner-only secret preparation.
- Added operations and incident-response runbooks.
