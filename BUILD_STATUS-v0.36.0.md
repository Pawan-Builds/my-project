# BYOC v0.36.0 build status

## Implemented

- Shared request observability middleware added to all nine API services.
- Authenticated, dedicated `/internal/prometheus-metrics` endpoint using `BYOC_METRICS_TOKEN`; no fallback to `INTERNAL_SERVICE_KEY`.
- JSON request log messages and bounded request IDs; route-template metrics avoid tenant, user and raw URL labels.
- Database-aware readiness for stateful APIs; static readiness for the catalogue API.
- Optional Prometheus, Blackbox Exporter, Alertmanager and Grafana Compose profile with local-only host bindings by default.
- Five recording/alert rules for metrics availability, readiness, high 5xx rates, p95 latency and SLO burn.
- Atomic, owner-only observability secret generation and operations/incident-response runbooks.

## Validation in this authoring environment

- `packages/platform-common/tests`: **16 passed**.
- `scripts/tests`: **146 passed** (includes observability secret preparation and configuration regressions).
- All backend service suites were run individually as part of the combined v0.36/v0.37 regression: **353 passed**, plus one existing PostgreSQL-only integration test skipped because `BYOC_PROVISIONING_TEST_DATABASE_URL` was not configured.
- Ruff (`ruff check services packages scripts`): passed.
- Python compileall: passed.
- `scripts/validate_observability_config_v036.py`: passed for nine metrics targets, nine readiness targets, five alert rules, HTTPS webhook template, Grafana provisioning and optional Compose profile.
- Compose and GitHub workflow YAML parsed successfully; `git diff --check` passed.

## Not validated in this authoring environment

- Docker Compose CLI validation, container image builds and runtime behavior: Docker CLI/daemon unavailable here.
- Live Prometheus scrapes from each deployed replica, alert delivery to the operator's real HTTPS webhook, Grafana login and production HA monitoring topology.
- Production secret-manager integration and rotation exercise.

The monitoring stack is optional for local/staging Compose. A production deployment should use private per-replica scrape targets, an external secret manager, access-controlled monitoring endpoints and tested alert delivery. This status is not a production certification.
