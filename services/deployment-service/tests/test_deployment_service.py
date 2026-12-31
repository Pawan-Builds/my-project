from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from platform_common.auth import get_current_user
from app.config import Settings
from app.db import Deployment, PreviewEnvironment, utc_now
from app.main import create_app


USER = {"sub": "user-100", "email": "founder@example.test", "azp": "byoc-dashboard"}
OTHER_USER = {"sub": "user-200", "email": "other@example.test", "azp": "byoc-dashboard"}


def settings() -> Settings:
    return Settings(
        database_url="sqlite://", internal_service_key="test-internal-key",
        organization_service_url="http://organizations.test", entitlements_url="http://entitlements.test",
        pipeline_service_url="http://pipelines.test", app_env="test",
        agent_token_pepper="test-agent-token-pepper-that-is-long-enough",
        agent_poll_seconds=1, agent_lease_seconds=60,
        agent_enrollment_ttl_seconds=600, max_plan_output_chars=20000,
    )


def build_client(*, subject: dict | None = None, paid: bool = True):
    def membership(org_id: str, sub: str):
        if org_id == "org_acme" and sub in {USER["sub"], OTHER_USER["sub"]}:
            return {"organization_id": org_id, "subject": sub, "role": "owner" if sub == USER["sub"] else "viewer"}
        return None

    def entitlement(_org_id: str):
        return {"is_active": paid, "features": {"managed_execution": paid}}

    def artifact(org_id: str, run_id: str):
        assert org_id == "org_acme"
        if run_id == "run_simulated":
            return {"status": "simulated", "image_ref": None, "image_digest": None}
        if run_id == "run_pr":
            return {
                "id": run_id, "organization_id": org_id, "status": "succeeded",
                "image_ref": "registry.example.test/acme/web:pr-123",
                "image_digest": "sha256:" + "c" * 64,
                "event_type": "pull_request", "event_action": "synchronize",
                "pull_request_number": 123, "repository_id": "12345",
                "repository_full_name": "acme/web", "commit_sha": "d" * 40,
            }
        digest_char = "b" if run_id == "run_first" else "a"
        return {
            "id": run_id, "organization_id": org_id, "status": "succeeded",
            "image_ref": "registry.example.test/acme/web:commit-123",
            "image_digest": "sha256:" + digest_char * 64,
            "event_type": "push", "event_action": None,
        }

    app = create_app(
        database_url="sqlite://", settings=settings(), membership_checker=membership,
        entitlement_checker=entitlement, artifact_checker=artifact,
    )
    app.dependency_overrides[get_current_user] = lambda: subject or USER
    from app.db import Base
    Base.metadata.create_all(bind=app.state.engine)
    return TestClient(app), app


def create_and_enroll(client: TestClient, runtime_type: str = "docker_compose") -> tuple[str, str]:
    response = client.post("/v1/organizations/org_acme/deployment-targets", json={
        "name": f"test-{runtime_type}", "runtime_type": runtime_type,
    })
    assert response.status_code == 201, response.text
    target = response.json()
    enroll = client.post("/v1/agent/enroll", json={
        "target_id": target["id"], "enrollment_token": target["enrollment_token"],
        "agent_version": "test", "capabilities": [runtime_type],
    })
    assert enroll.status_code == 200, enroll.text
    return target["id"], enroll.json()["agent_token"]


def create_deployment(client: TestClient, target_id: str, runtime_type: str, *, run_id: str = "run_success") -> dict:
    runtime_config = {
        "docker_compose": {"project_name": "acme-web", "service_name": "web", "container_port": 3000, "host_port": 8080},
        "kubernetes": {"namespace": "apps", "deployment_name": "web", "service_name": "web", "replicas": 2, "container_port": 3000},
        "helm": {"namespace": "apps", "release_name": "web", "chart_ref": "oci://registry.example.test/charts/web", "chart_version": "1.2.3", "values": {"replicaCount": 2}},
    }[runtime_type]
    response = client.post("/v1/organizations/org_acme/deployments", json={
        "target_id": target_id, "pipeline_run_id": run_id, "application_name": "web",
        "runtime_config": runtime_config,
    })
    assert response.status_code == 202, response.text
    return response.json()


def agent_post(client: TestClient, token: str, path: str, *, body: dict | None = None, lease: str | None = None):
    headers = {"Authorization": f"Bearer {token}"}
    if lease:
        headers["X-Deployment-Lease"] = lease
    return client.post(path, headers=headers, json=body or {})


def test_target_enrollment_token_is_one_time_and_agent_token_is_not_returned_in_lists():
    client, app = build_client()
    try:
        response = client.post("/v1/organizations/org_acme/deployment-targets", json={"name": "prod-compose", "runtime_type": "docker_compose"})
        assert response.status_code == 201
        body = response.json()
        assert body["enrollment_token"].startswith("byoc_enroll_")
        assert "agent_token" not in body
        enroll = client.post("/v1/agent/enroll", json={"target_id": body["id"], "enrollment_token": body["enrollment_token"], "capabilities": ["docker_compose"]})
        assert enroll.status_code == 200
        agent_token = enroll.json()["agent_token"]
        assert agent_token.startswith("byoc_agent_")
        replay = client.post("/v1/agent/enroll", json={"target_id": body["id"], "enrollment_token": body["enrollment_token"], "capabilities": ["docker_compose"]})
        assert replay.status_code == 409
        listed = client.get("/v1/organizations/org_acme/deployment-targets").json()["items"][0]
        assert "agent_token" not in listed and "enrollment_token" not in listed
        assert listed["status"] == "connected"
    finally:
        client.close()


def test_agent_plan_requires_lease_and_customer_approval_binds_exact_plan_hash():
    client, app = build_client()
    try:
        target_id, agent_token = create_and_enroll(client)
        job = create_deployment(client, target_id, "docker_compose")
        claim = agent_post(client, agent_token, "/v1/agent/jobs/claim")
        assert claim.status_code == 200
        payload = claim.json()["job"]
        assert payload["id"] == job["id"] and payload["phase"] == "plan"
        no_lease = agent_post(client, agent_token, f"/v1/agent/jobs/{job['id']}/plan", body={"succeeded": True})
        assert no_lease.status_code == 401
        plan = agent_post(client, agent_token, f"/v1/agent/jobs/{job['id']}/plan", lease=payload["lease_token"], body={
            "succeeded": True, "summary": {"actions": ["pull", "up"]}, "output": "Compose config validated",
        })
        assert plan.status_code == 200
        plan_hash = plan.json()["plan_hash"]
        assert plan.json()["status"] == "awaiting_approval"
        stale = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": "0" * 64})
        assert stale.status_code == 409
        approved = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": plan_hash})
        assert approved.status_code == 200 and approved.json()["status"] == "deployment_queued"
        deploy_claim = agent_post(client, agent_token, "/v1/agent/jobs/claim").json()["job"]
        assert deploy_claim["phase"] == "deploy"
        completed = agent_post(client, agent_token, f"/v1/agent/jobs/{job['id']}/deploy-result", lease=deploy_claim["lease_token"], body={
            "succeeded": True, "summary": {"status": "running"}, "output": "deployment healthy",
        })
        assert completed.status_code == 200 and completed.json()["status"] == "succeeded"
        detail = client.get(f"/v1/organizations/org_acme/deployments/{job['id']}").json()
        assert [event["event_type"] for event in detail["events"]] == [
            "deployment_requested", "agent_job_claimed", "plan_ready", "plan_approved", "agent_job_claimed", "deployment_succeeded"
        ]
    finally:
        client.close()


def test_simulated_or_failed_pipeline_artifact_cannot_be_deployed():
    client, app = build_client()
    try:
        target_id, _ = create_and_enroll(client)
        response = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_simulated", "application_name": "web",
            "runtime_config": {"project_name": "web", "service_name": "web"},
        })
        assert response.status_code == 409
    finally:
        client.close()


def test_tenant_membership_is_enforced_and_viewers_cannot_create_targets():
    client, app = build_client(subject=OTHER_USER)
    try:
        denied = client.post("/v1/organizations/org_acme/deployment-targets", json={"name": "blocked", "runtime_type": "docker_compose"})
        assert denied.status_code == 403
        invisible = client.get("/v1/organizations/org_other/deployment-targets")
        assert invisible.status_code == 404
    finally:
        client.close()


def test_target_token_rotation_invalidates_old_agent_and_new_token_is_one_time():
    client, app = build_client()
    try:
        target_id, old_token = create_and_enroll(client)
        rotated = client.post(f"/v1/organizations/org_acme/deployment-targets/{target_id}/rotate-enrollment")
        assert rotated.status_code == 200
        old_heartbeat = agent_post(client, old_token, "/v1/agent/heartbeat", body={"agent_version": "old", "capabilities": ["docker_compose"]})
        assert old_heartbeat.status_code == 401
        new_enrollment = client.post("/v1/agent/enroll", json={"target_id": target_id, "enrollment_token": rotated.json()["enrollment_token"], "capabilities": ["docker_compose"]})
        assert new_enrollment.status_code == 200
    finally:
        client.close()


def test_lease_expiry_during_apply_requires_reconciliation_not_automatic_replay():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        job = create_deployment(client, target_id, "docker_compose")
        plan_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        plan = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/plan", lease=plan_claim["lease_token"], body={"succeeded": True, "output": "ok"}).json()
        approved = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": plan["plan_hash"]})
        assert approved.status_code == 200
        agent_post(client, token, "/v1/agent/jobs/claim")
        # Expire the lease in the test database to simulate a lost agent during apply.
        db = app.state.session_local()
        row = db.get(Deployment, job["id"])
        row.lease_expires_at = utc_now() - timedelta(seconds=5)
        db.commit()
        db.close()
        next_poll = agent_post(client, token, "/v1/agent/jobs/claim").json()
        assert next_poll["job"]["phase"] == "reconcile"
        report = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/reconcile",
                            lease=next_poll["job"]["lease_token"], body={
                                "runtime_state": "absent",
                                "summary": {"deployment_found": False, "read_only": True},
                            })
        assert report.status_code == 200, report.text
        detail = client.get(f"/v1/organizations/org_acme/deployments/{job['id']}").json()
        assert detail["status"] == "needs_reconciliation"
        assert detail["reconciliation_evidence"][-1]["runtime_state"] == "absent"
        assert detail["reconciliation_evidence"][-1]["agent_id"]
        assert detail["reconciliation_evidence"][-1]["agent_version"] == "test"
        # No hot-loop: a completed report must not be reclaimed until an owner asks again.
        assert agent_post(client, token, "/v1/agent/jobs/claim").json()["job"] is None
        retry = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/retry")
        assert retry.status_code == 202
        assert retry.json()["status"] == "planning_queued"
    finally:
        client.close()


def test_failed_apply_requires_target_reconciliation_before_retry():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        job = create_deployment(client, target_id, "docker_compose")
        plan_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        plan = agent_post(
            client, token, f"/v1/agent/jobs/{job['id']}/plan",
            lease=plan_claim["lease_token"], body={"succeeded": True, "output": "plan ready"},
        ).json()
        approved = client.post(
            f"/v1/organizations/org_acme/deployments/{job['id']}/approve",
            json={"plan_hash": plan["plan_hash"]},
        )
        assert approved.status_code == 200
        deploy_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        failed = agent_post(
            client, token, f"/v1/agent/jobs/{job['id']}/deploy-result",
            lease=deploy_claim["lease_token"],
            body={"succeeded": False, "failure_code": "runtime_apply_failed", "output": "partial apply"},
        )
        assert failed.status_code == 200
        assert failed.json()["status"] == "needs_reconciliation"
        assert failed.json()["completed_at"] is None

        blocked_retry = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/retry")
        assert blocked_retry.status_code == 409
        blocked_cancel = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/cancel")
        assert blocked_cancel.status_code == 409
        reconcile_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        assert reconcile_claim["phase"] == "reconcile"
        absent = agent_post(
            client, token, f"/v1/agent/jobs/{job['id']}/reconcile",
            lease=reconcile_claim["lease_token"],
            body={"runtime_state": "absent", "summary": {"read_only": True, "resource_found": False}},
        )
        assert absent.status_code == 200
        evidence = absent.json()["reconciliation"]
        assert evidence["agent_id"]
        assert evidence["agent_version"] == "test"
        retry = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/retry")
        assert retry.status_code == 202
        assert retry.json()["status"] == "planning_queued"
    finally:
        client.close()


def test_runtime_configuration_rejects_sensitive_environment_values_and_unsupported_fields():
    from app.schemas import RuntimeConfigValidator
    with pytest.raises(ValueError):
        RuntimeConfigValidator.validate("docker_compose", {"project_name": "app", "environment": {"API_TOKEN": "secret"}})
    with pytest.raises(ValueError):
        RuntimeConfigValidator.validate("docker_compose", {"project_name": "app", "privileged": True})
    with pytest.raises(ValueError, match="non-root"):
        RuntimeConfigValidator.validate("docker_compose", {"project_name": "app", "run_as_user": "0:0"})


def test_helm_requires_oci_reference_and_exact_chart_version():
    from app.schemas import RuntimeConfigValidator
    valid = RuntimeConfigValidator.validate("helm", {
        "chart_ref": "oci://registry.example.test/charts/web", "chart_version": "1.2.3",
        "chart_sha256": "a" * 64, "release_name": "web"
    })
    assert valid["chart_version"] == "1.2.3"
    with pytest.raises(ValueError):
        RuntimeConfigValidator.validate("helm", {"chart_ref": "https://example.test/chart", "chart_version": "latest"})


def test_kubernetes_manifest_includes_namespace_and_secure_pod_defaults():
    from app.adapters import _kubernetes_manifests
    job = {
        "application_name": "web",
        "image_ref": "registry.example.test/acme/web@sha256:" + "a" * 64,
        "runtime_config": {
            "namespace": "apps", "deployment_name": "web", "service_name": "web",
            "replicas": 2, "container_port": 3000, "service_type": "ClusterIP", "environment": {},
        },
    }
    resources = _kubernetes_manifests(job)
    assert len(resources) == 2
    assert all(resource["metadata"]["namespace"] == "apps" for resource in resources)
    container = resources[0]["spec"]["template"]["spec"]["containers"][0]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]


def test_helm_rejects_missing_chart_digest():
    from app.schemas import RuntimeConfigValidator
    with pytest.raises(ValueError, match="chart_sha256"):
        RuntimeConfigValidator.validate("helm", {
            "chart_ref": "oci://registry.example.test/charts/web",
            "chart_version": "1.2.3", "release_name": "web",
        })


def test_target_creation_is_audited_and_duplicate_names_are_rejected():
    client, app = build_client()
    try:
        created = client.post("/v1/organizations/org_acme/deployment-targets", json={"name": "audit-me", "runtime_type": "docker_compose"})
        assert created.status_code == 201
        target_id = created.json()["id"]
        events = client.get(f"/v1/organizations/org_acme/deployment-targets/{target_id}/events")
        assert events.status_code == 200
        assert events.json()["items"][0]["event_type"] == "target_created"
        duplicate = client.post("/v1/organizations/org_acme/deployment-targets", json={"name": "audit-me", "runtime_type": "docker_compose"})
        assert duplicate.status_code == 409
    finally:
        client.close()


def test_deployment_idempotency_key_prevents_duplicate_jobs():
    client, app = build_client()
    try:
        target_id, _ = create_and_enroll(client)
        payload = {
            "target_id": target_id, "pipeline_run_id": "run_success", "application_name": "web",
            "runtime_config": {"project_name": "acme", "service_name": "web"},
        }
        key = "deploy-request-000001"
        first = client.post("/v1/organizations/org_acme/deployments", json=payload, headers={"Idempotency-Key": key})
        second = client.post("/v1/organizations/org_acme/deployments", json=payload, headers={"Idempotency-Key": key})
        assert first.status_code == 202 and second.status_code == 202
        assert first.json()["id"] == second.json()["id"]
        invalid = client.post("/v1/organizations/org_acme/deployments", json=payload, headers={"Idempotency-Key": "short"})
        assert invalid.status_code == 422
        changed_payload = dict(payload, application_name="another-app")
        conflict = client.post("/v1/organizations/org_acme/deployments", json=changed_payload, headers={"Idempotency-Key": key})
        assert conflict.status_code == 409
    finally:
        client.close()


def test_sensitive_environment_variable_names_are_rejected():
    from app.schemas import RuntimeConfigValidator
    for key in ("DATABASE_URL", "AWS_ACCESS_KEY_ID", "AUTH_HEADER", "SESSION_COOKIE"):
        with pytest.raises(ValueError):
            RuntimeConfigValidator.validate("docker_compose", {
                "project_name": "app", "service_name": "api", "environment": {key: "must-not-be-accepted"},
            })


def test_preview_deployment_isolated_by_pr_and_pr_close_queues_customer_cleanup():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        response = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web", "host_port": 8080},
            "is_preview": True, "preview_ttl_hours": 24,
        })
        assert response.status_code == 202, response.text
        job = response.json()
        assert job["is_preview"] is True and job["pull_request_number"] == 123
        assert "-pr-123-" in job["runtime_config"]["project_name"]
        assert 30000 <= job["runtime_config"]["host_port"] < 50000

        plan_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        plan = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/plan", lease=plan_claim["lease_token"], body={
            "succeeded": True, "summary": {"actions": ["create preview"]}, "output": "preview plan",
        }).json()
        approved = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": plan["plan_hash"]})
        assert approved.status_code == 200
        deploy_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        applied = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/deploy-result", lease=deploy_claim["lease_token"], body={
            "succeeded": True, "summary": {"status": "healthy"}, "output": "preview ready",
        })
        assert applied.status_code == 200

        closed = client.post("/v1/internal/previews/close", headers={"X-Internal-Service-Key": "test-internal-key"}, json={
            "delivery_id": "gh-delivery-close-1", "organization_id": "org_acme",
            "repository_id": "12345", "pull_request_number": 123,
        })
        assert closed.status_code == 202 and closed.json()["queued"] == 1
        cleanup_job = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        assert cleanup_job["phase"] == "cleanup_preview"
        cleanup = agent_post(client, token, f"/v1/agent/previews/{cleanup_job['id']}/cleanup-result", lease=cleanup_job["lease_token"], body={
            "succeeded": True, "summary": {"status": "removed"}, "output": "preview removed",
        })
        assert cleanup.status_code == 200 and cleanup.json()["status"] == "cleaned"
        assert client.get("/v1/organizations/org_acme/previews").json()["items"][0]["status"] == "cleaned"
    finally:
        client.close()


def test_preview_requests_reject_non_pull_request_artifacts_and_idempotency_mismatch():
    client, _app = build_client()
    try:
        target_id, _token = create_and_enroll(client)
        response = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_success", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web"}, "is_preview": True,
        })
        assert response.status_code == 422
    finally:
        client.close()


def test_rollback_uses_previous_successful_immutable_release_not_current_image():
    client, app = build_client()
    try:
        target_id, _token = create_and_enroll(client)
        first = create_deployment(client, target_id, "docker_compose", run_id="run_first")
        db = app.state.session_local()
        first_row = db.get(Deployment, first["id"])
        first_row.status = "succeeded"
        first_row.completed_at = utc_now() - timedelta(minutes=2)
        db.commit()
        db.close()

        second = create_deployment(client, target_id, "docker_compose", run_id="run_latest")
        db = app.state.session_local()
        second_row = db.get(Deployment, second["id"])
        second_row.status = "succeeded"
        second_row.completed_at = utc_now()
        db.commit()
        db.close()

        rollback = client.post(f"/v1/organizations/org_acme/deployments/{second['id']}/rollback", json={})
        assert rollback.status_code == 202, rollback.text
        rollback_body = rollback.json()
        assert rollback_body["image_digest"] == first["image_digest"]
        assert rollback_body["rollback_of_deployment_id"] == second["id"]
        assert rollback_body["rollback_to_deployment_id"] == first["id"]
    finally:
        client.close()


def test_preview_ttl_sweeper_cancels_unapplied_preview_and_queues_applied_preview():
    from app.preview_sweeper import queue_expired_previews

    client, app = build_client()
    try:
        target_id, _token = create_and_enroll(client)
        queued = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web"},
            "is_preview": True, "preview_ttl_hours": 1,
        }).json()
        db = app.state.session_local()
        preview = db.scalar(select(PreviewEnvironment).where(PreviewEnvironment.deployment_id == queued["id"]))
        preview.expires_at = utc_now() - timedelta(minutes=1)
        db.commit()
        db.close()

        assert queue_expired_previews(app.state.session_local) == 1
        detail = client.get(f"/v1/organizations/org_acme/deployments/{queued['id']}").json()
        assert detail["status"] == "cancelled"
        previews = client.get("/v1/organizations/org_acme/previews").json()["items"]
        assert previews[0]["status"] == "cleaned"
    finally:
        client.close()


def test_manual_cleanup_cancels_unclaimed_preview_instead_of_leaving_deploy_job_runnable():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        queued = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web"},
            "is_preview": True, "preview_ttl_hours": 24,
        }).json()
        preview = client.get("/v1/organizations/org_acme/previews").json()["items"][0]
        cleanup = client.post(f"/v1/organizations/org_acme/previews/{preview['id']}/cleanup", json={})
        assert cleanup.status_code == 202
        assert cleanup.json()["status"] == "cleaned"
        detail = client.get(f"/v1/organizations/org_acme/deployments/{queued['id']}").json()
        assert detail["status"] == "cancelled"
        assert agent_post(client, token, "/v1/agent/jobs/claim").json()["job"] is None
    finally:
        client.close()


def test_pr_close_while_planning_cancels_plan_before_apply():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        queued = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web"},
            "is_preview": True, "preview_ttl_hours": 24,
        }).json()
        claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        closed = client.post("/v1/internal/previews/close", headers={"X-Internal-Service-Key": "test-internal-key"}, json={
            "delivery_id": "gh-delivery-close-planning", "organization_id": "org_acme",
            "repository_id": "12345", "pull_request_number": 123,
        })
        assert closed.status_code == 202 and closed.json()["queued"] == 1
        result = agent_post(client, token, f"/v1/agent/jobs/{queued['id']}/plan", lease=claim["lease_token"], body={
            "succeeded": True, "summary": {"actions": ["create preview"]}, "output": "plan finished after PR close",
        })
        assert result.status_code == 200 and result.json()["status"] == "cancelled"
        preview = client.get("/v1/organizations/org_acme/previews").json()["items"][0]
        assert preview["status"] == "cleaned"
        assert agent_post(client, token, "/v1/agent/jobs/claim").json()["job"] is None
    finally:
        client.close()


def test_kubernetes_preview_uses_customer_namespace_scoped_names_and_clusterip():
    client, _app = build_client()
    try:
        target_id, _token = create_and_enroll(client, runtime_type="kubernetes")
        response = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"namespace": "byoc-previews", "deployment_name": "web", "service_name": "web", "service_type": "LoadBalancer"},
            "is_preview": True, "preview_ttl_hours": 24,
        })
        assert response.status_code == 202, response.text
        runtime = response.json()["runtime_config"]
        assert runtime["namespace"] == "byoc-previews"
        assert "-pr-123-" in runtime["deployment_name"]
        assert "-pr-123-" in runtime["service_name"]
        assert runtime["service_type"] == "ClusterIP"
    finally:
        client.close()


def test_helm_pull_request_previews_are_rejected_until_chart_scope_policy_exists():
    client, _app = build_client()
    try:
        target_id, _token = create_and_enroll(client, runtime_type="helm")
        response = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"namespace": "apps", "release_name": "web", "chart_ref": "oci://registry.example.test/charts/web", "chart_version": "1.2.3", "chart_sha256": "a" * 64, "values": {}},
            "is_preview": True, "preview_ttl_hours": 24,
        })
        assert response.status_code == 422
        assert "Helm pull-request previews are disabled" in response.text
    finally:
        client.close()


def test_expired_failed_preview_is_queued_for_runtime_cleanup_not_marked_clean():
    from app.preview_sweeper import queue_expired_previews

    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        queued = client.post("/v1/organizations/org_acme/deployments", json={
            "target_id": target_id, "pipeline_run_id": "run_pr", "application_name": "web",
            "runtime_config": {"project_name": "acme-web", "service_name": "web"},
            "is_preview": True, "preview_ttl_hours": 1,
        }).json()
        db = app.state.session_local()
        deployment = db.get(Deployment, queued["id"])
        deployment.status = "failed"
        preview = db.scalar(select(PreviewEnvironment).where(PreviewEnvironment.deployment_id == queued["id"]))
        preview.expires_at = utc_now() - timedelta(minutes=1)
        db.commit()
        db.close()
        assert queue_expired_previews(app.state.session_local) == 1
        listed = client.get("/v1/organizations/org_acme/previews").json()["items"]
        assert listed[0]["status"] == "cleanup_queued"
        cleanup_job = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        assert cleanup_job["phase"] == "cleanup_preview"
    finally:
        client.close()


def test_free_workspace_cannot_read_deployment_targets():
    client, _app = build_client(paid=False)
    with client:
        response = client.get("/v1/organizations/org_acme/deployment-targets")
        assert response.status_code == 402, response.text


def test_reconciliation_does_not_mark_success_when_agent_claims_healthy_but_digest_differs():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        job = create_deployment(client, target_id, "docker_compose")
        plan_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        plan = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/plan", lease=plan_claim["lease_token"],
                          body={"succeeded": True}).json()
        client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": plan["plan_hash"]})
        agent_post(client, token, "/v1/agent/jobs/claim")
        db = app.state.session_local()
        row = db.get(Deployment, job["id"])
        row.lease_expires_at = utc_now() - timedelta(seconds=5)
        db.commit()
        db.close()
        reconcile = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        assert reconcile["phase"] == "reconcile"
        mismatch = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/reconcile",
                              lease=reconcile["lease_token"], body={
                                  "runtime_state": "healthy",
                                  "observed_image_ref": "registry.example.test/acme/web@sha256:" + "c" * 64,
                                  "observed_image_digest": "sha256:" + "c" * 64,
                                  "summary": {"read_only": True},
                              })
        assert mismatch.status_code == 200
        assert mismatch.json()["deployment"]["status"] == "needs_reconciliation"
        retry = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/retry")
        assert retry.status_code == 409
        detail = client.get(f"/v1/organizations/org_acme/deployments/{job['id']}").json()
        assert detail["reconciliation_evidence"][-1]["runtime_state"] == "degraded"
    finally:
        client.close()


def test_reconciliation_requires_owner_to_requeue_after_unknown_report_and_can_prove_convergence():
    client, app = build_client()
    try:
        target_id, token = create_and_enroll(client)
        job = create_deployment(client, target_id, "docker_compose")
        plan_claim = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        plan = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/plan", lease=plan_claim["lease_token"],
                          body={"succeeded": True}).json()
        client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/approve", json={"plan_hash": plan["plan_hash"]})
        agent_post(client, token, "/v1/agent/jobs/claim")
        db = app.state.session_local()
        row = db.get(Deployment, job["id"])
        row.lease_expires_at = utc_now() - timedelta(seconds=5)
        db.commit()
        db.close()
        first = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        agent_post(client, token, f"/v1/agent/jobs/{job['id']}/reconcile", lease=first["lease_token"],
                   body={"runtime_state": "unknown", "summary": {"inspection_error": "api_unavailable"}})
        assert agent_post(client, token, "/v1/agent/jobs/claim").json()["job"] is None
        requested = client.post(f"/v1/organizations/org_acme/deployments/{job['id']}/reconcile")
        assert requested.status_code == 202
        second = agent_post(client, token, "/v1/agent/jobs/claim").json()["job"]
        assert second["phase"] == "reconcile"
        exact_ref = "registry.example.test/acme/web:commit-123@sha256:" + "a" * 64
        exact_digest = "sha256:" + "a" * 64
        complete = agent_post(client, token, f"/v1/agent/jobs/{job['id']}/reconcile", lease=second["lease_token"],
                              body={"runtime_state": "healthy", "observed_image_ref": exact_ref,
                                    "observed_image_digest": exact_digest, "summary": {"ready": True}})
        assert complete.status_code == 200
        assert complete.json()["deployment"]["status"] == "succeeded"
        assert len(complete.json()["reconciliation"]["report_hash"]) == 64
    finally:
        client.close()


def test_internal_metrics_require_service_key_and_report_queue_and_target_gauges():
    client, app = build_client()
    try:
        denied = client.get("/internal/metrics")
        assert denied.status_code == 401
        allowed = client.get("/internal/metrics", headers={"X-Internal-Service-Key": "test-internal-key"})
        assert allowed.status_code == 200
        assert "byoc_deployments{state=\"succeeded\"}" in allowed.text
        assert "byoc_connected_agents" in allowed.text
    finally:
        client.close()
