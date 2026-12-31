from __future__ import annotations

import json

from app.adapters import ComposeAdapter, HelmAdapter, KubernetesAdapter


class FakeProcess:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_kubernetes_reconcile_proves_exact_image_and_available_replicas(monkeypatch):
    expected = "registry.example.test/acme/web@sha256:" + "a" * 64
    document = {
        "metadata": {"generation": 3},
        "spec": {"replicas": 2, "template": {"spec": {"containers": [{"name": "web", "image": expected}]}}},
        "status": {"observedGeneration": 3, "readyReplicas": 2, "availableReplicas": 2},
    }
    monkeypatch.setattr("app.adapters.subprocess.run", lambda *a, **k: FakeProcess(stdout=json.dumps(document)))
    summary, output = KubernetesAdapter().reconcile({
        "runtime_config": {"deployment_name": "web", "namespace": "apps"},
        "application_name": "web", "image_ref": expected,
    })
    assert summary["runtime_state"] == "healthy"
    assert summary["observed_image_ref"] == expected
    assert summary["observed_image_digest"] == "sha256:" + "a" * 64
    assert "read-only" in output


def test_kubernetes_reconcile_marks_stale_generation_or_digest_drift_degraded(monkeypatch):
    current = "registry.example.test/acme/web@sha256:" + "b" * 64
    document = {
        "metadata": {"generation": 5},
        "spec": {"replicas": 2, "template": {"spec": {"containers": [{"name": "web", "image": current}]}}},
        "status": {"observedGeneration": 4, "readyReplicas": 2, "availableReplicas": 2},
    }
    monkeypatch.setattr("app.adapters.subprocess.run", lambda *a, **k: FakeProcess(stdout=json.dumps(document)))
    summary, _ = KubernetesAdapter().reconcile({
        "runtime_config": {"deployment_name": "web", "namespace": "apps"},
        "application_name": "web", "image_ref": "registry.example.test/acme/web@sha256:" + "a" * 64,
    })
    assert summary["runtime_state"] == "degraded"
    assert summary["observed_image_digest"] == "sha256:" + "b" * 64


def test_kubernetes_not_found_is_proven_absent(monkeypatch):
    monkeypatch.setattr("app.adapters.subprocess.run", lambda *a, **k: FakeProcess(
        returncode=1, stderr="Error from server (NotFound): deployments.apps \"web\" not found"
    ))
    summary, _ = KubernetesAdapter().reconcile({
        "runtime_config": {"deployment_name": "web", "namespace": "apps"},
        "application_name": "web", "image_ref": "registry.example.test/acme/web@sha256:" + "a" * 64,
    })
    assert summary["runtime_state"] == "absent"


def test_compose_reconcile_checks_actual_container_image_and_running_state(monkeypatch):
    expected = "registry.example.test/acme/web@sha256:" + "a" * 64
    calls = iter([
        FakeProcess(stdout="container123\n"),
        FakeProcess(stdout=json.dumps([{
            "Config": {"Image": expected},
            "State": {"Status": "running"},
        }])),
    ])
    monkeypatch.setattr("app.adapters._run", lambda *a, **k: next(calls))
    summary, _ = ComposeAdapter().reconcile({
        "runtime_config": {"project_name": "acme", "service_name": "web", "host_port": 8080, "container_port": 3000},
        "image_ref": expected,
    })
    assert summary["runtime_state"] == "healthy"
    assert summary["observed_image_digest"] == "sha256:" + "a" * 64


def test_compose_reconcile_returns_absent_when_no_managed_container_exists(monkeypatch):
    monkeypatch.setattr("app.adapters._run", lambda *a, **k: FakeProcess(stdout=""))
    summary, _ = ComposeAdapter().reconcile({
        "runtime_config": {"project_name": "acme", "service_name": "web", "host_port": 8080, "container_port": 3000},
        "image_ref": "registry.example.test/acme/web@sha256:" + "a" * 64,
    })
    assert summary["runtime_state"] == "absent"


def test_helm_reconcile_checks_rendered_manifest_and_ready_live_pods(monkeypatch):
    expected_digest = "sha256:" + "a" * 64
    expected_ref = "registry.example.test/acme/web@" + expected_digest
    manifest = """
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  template:
    spec:
      containers:
      - name: web
        image: registry.example.test/acme/web@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
"""
    pods = {
        "items": [{
            "metadata": {"name": "web-abc"},
            "spec": {"containers": [{"name": "web", "image": expected_ref}]},
            "status": {
                "phase": "Running",
                "conditions": [{"type": "Ready", "status": "True"}],
                "containerStatuses": [{"name": "web", "image": expected_ref, "ready": True}],
            },
        }]
    }
    calls = iter([
        FakeProcess(stdout=json.dumps({"info": {"status": "deployed"}})),
        FakeProcess(stdout=manifest),
        FakeProcess(stdout=json.dumps(pods)),
    ])
    monkeypatch.setattr("app.adapters.subprocess.run", lambda *a, **k: next(calls))
    summary, _ = HelmAdapter().reconcile({
        "runtime_config": {"release_name": "web", "namespace": "apps"},
        "image_ref": expected_ref,
    })
    assert summary["runtime_state"] == "healthy"
    assert summary["observed_image_ref"] == expected_ref
    assert summary["ready_application_pod_count"] == 1


def test_helm_reconcile_does_not_trust_manifest_or_release_status_when_live_pod_digest_drifts(monkeypatch):
    expected_ref = "registry.example.test/acme/web@sha256:" + "a" * 64
    changed_ref = "registry.example.test/acme/web@sha256:" + "b" * 64
    manifest = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  template:
    spec:
      containers:
      - name: web
        image: {expected_ref}
"""
    pods = {"items": [{
        "spec": {"containers": [{"name": "web", "image": changed_ref}]},
        "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}],
                   "containerStatuses": [{"name": "web", "image": changed_ref, "ready": True}]},
    }]}
    calls = iter([
        FakeProcess(stdout=json.dumps({"info": {"status": "deployed"}})),
        FakeProcess(stdout=manifest),
        FakeProcess(stdout=json.dumps(pods)),
    ])
    monkeypatch.setattr("app.adapters.subprocess.run", lambda *a, **k: next(calls))
    summary, _ = HelmAdapter().reconcile({
        "runtime_config": {"release_name": "web", "namespace": "apps"},
        "image_ref": expected_ref,
    })
    assert summary["runtime_state"] == "degraded"
    assert summary["observed_image_ref"] == changed_ref
    assert summary["observed_image_digest"] == "sha256:" + "b" * 64


def test_compose_reconcile_rechecks_configured_http_health_path(monkeypatch):
    expected = "registry.example.test/acme/web@sha256:" + "a" * 64
    calls = iter([
        FakeProcess(stdout="container123\n"),
        FakeProcess(stdout=json.dumps([{
            "Config": {"Image": expected},
            "State": {"Status": "running"},
        }])),
    ])
    monkeypatch.setattr("app.adapters._run", lambda *a, **k: next(calls))
    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response())
    summary, _ = ComposeAdapter().reconcile({
        "runtime_config": {"project_name": "acme", "service_name": "web", "host_port": 8080, "container_port": 3000, "health_path": "/health"},
        "image_ref": expected,
    })
    assert summary["runtime_state"] == "healthy"
    assert summary["http_health_check"] is True
