from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_common.observability import ObservabilityMiddleware


def make_client(token: str = "test-metrics-token-which-is-long-enough") -> TestClient:
    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, service_name="test-service", version="1.2.3", metrics_token=token)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/v1/tenants/{tenant_id}/jobs/{job_id}")
    def job(tenant_id: str, job_id: str):
        return {"tenant_id": tenant_id, "job_id": job_id}

    @app.get("/internal/metrics")
    def legacy_metrics():
        return {"source": "application-route"}

    return TestClient(app)


def test_metrics_endpoint_requires_internal_bearer_token():
    client = make_client()
    assert client.get("/internal/prometheus-metrics").status_code == 404
    assert client.get("/internal/prometheus-metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
    response = client.get("/internal/prometheus-metrics", headers={"Authorization": "Bearer test-metrics-token-which-is-long-enough"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "byoc_service_info" in response.text


def test_legacy_internal_service_header_is_supported():
    client = make_client()
    response = client.get("/internal/prometheus-metrics", headers={"X-Internal-Service-Key": "test-metrics-token-which-is-long-enough"})
    assert response.status_code == 200


def test_request_id_is_generated_and_echoed():
    response = make_client().get("/health")
    assert response.status_code == 200
    assert response.headers.get("x-request-id")


def test_valid_incoming_request_id_is_preserved():
    response = make_client().get("/health", headers={"X-Request-ID": "incident.2026_001"})
    assert response.headers["x-request-id"] == "incident.2026_001"


def test_metrics_use_route_templates_not_tenant_or_job_identifiers():
    client = make_client()
    client.get("/v1/tenants/customer-secret-1/jobs/job-private-1")
    client.get("/v1/tenants/customer-secret-2/jobs/job-private-2")
    response = client.get("/internal/prometheus-metrics", headers={"Authorization": "Bearer test-metrics-token-which-is-long-enough"})
    assert response.status_code == 200
    assert '/v1/tenants/{tenant_id}/jobs/{job_id}' in response.text
    assert "customer-secret" not in response.text
    assert "job-private" not in response.text


def test_metrics_route_does_not_count_itself():
    client = make_client()
    client.get("/health")
    response = client.get("/internal/prometheus-metrics", headers={"Authorization": "Bearer test-metrics-token-which-is-long-enough"})
    assert 'route="/internal/prometheus-metrics"' not in response.text
    assert 'route="/health"' in response.text


def test_histogram_buckets_are_cumulative_and_include_infinity():
    client = make_client()
    client.get("/health")
    response = client.get(
        "/internal/prometheus-metrics",
        headers={"Authorization": "Bearer test-metrics-token-which-is-long-enough"},
    )
    assert response.status_code == 200
    bucket_lines = [
        line for line in response.text.splitlines()
        if line.startswith('byoc_http_request_duration_seconds_bucket{') and 'route="/health"' in line
    ]
    values = [int(line.rsplit(" ", 1)[1]) for line in bucket_lines]
    assert values
    assert values == sorted(values)
    # Normal HTTP request handling must appear in the largest finite bucket,
    # not only in +Inf. This catches non-cumulative implementations.
    assert values[-2] == 1
    assert values[-1] == 1


def test_metrics_do_not_fall_back_to_the_general_internal_service_key(monkeypatch):
    monkeypatch.delenv("BYOC_METRICS_TOKEN", raising=False)
    monkeypatch.setenv("INTERNAL_SERVICE_KEY", "separate-internal-service-secret")
    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, service_name="metrics-isolated")
    client = TestClient(app)
    response = client.get(
        "/internal/prometheus-metrics",
        headers={"X-Internal-Service-Key": "separate-internal-service-secret"},
    )
    assert response.status_code == 404


def test_metrics_hidden_when_no_token_configured(monkeypatch):
    monkeypatch.delenv("BYOC_METRICS_TOKEN", raising=False)
    monkeypatch.delenv("INTERNAL_SERVICE_KEY", raising=False)
    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, service_name="disabled", metrics_token="")
    client = TestClient(app)
    assert client.get("/internal/prometheus-metrics", headers={"Authorization": "Bearer anything"}).status_code == 404


def test_existing_application_metrics_route_is_not_intercepted():
    response = make_client().get("/internal/metrics")
    assert response.status_code == 200
    assert response.json() == {"source": "application-route"}
