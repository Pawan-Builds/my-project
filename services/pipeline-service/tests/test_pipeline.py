from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from platform_common.auth import get_current_user
from sqlalchemy import select

from app.config import Settings
from app.db import PipelineConfig, PipelinePreviewEventOutbox, PipelineRun, RegistryConnection, utc_now
from app.main import create_app
from app.archive import UnsafeArchiveError, extract_github_tarball
from app.security import SecretCipher, sanitize_log_line


COMMIT = "a" * 40


def make_client(*, role: str = "owner", paid: bool | dict = True):
    base = Settings.from_env()
    settings = replace(
        base,
        database_url="sqlite://",
        internal_service_key="pipeline-test-key",
        app_env="test",
        executor="mock",
        secret_encryption_key=Fernet.generate_key().decode("ascii"),
        aws_kms_key_id="",
        buildkit_addr="",
        buildkit_ca="",
        buildkit_cert="",
        buildkit_key="",
    )

    def membership(org_id: str, subject: str):
        if org_id == "org_acme" and subject == "user-1":
            return {"role": role}
        return None

    def entitlement(org_id: str):
        active = paid.get("active", True) if isinstance(paid, dict) else paid
        return {"is_active": active, "features": {"build_pipelines": active}}

    def github_requester(method: str, path: str, *, params=None):
        if path.endswith("/repositories/12345"):
            return {
                "repository_id": "12345", "installation_id": "9876", "full_name": "acme/shop-api",
                "default_branch": "main", "selected": True, "available": True,
                "installation_status": "connected",
            }
        if path.endswith("/repositories/12345/resolve-ref"):
            assert params["ref"] == "main"
            return {"commit_sha": COMMIT, "branch": "main"}
        return {}

    app = create_app(
        settings=settings,
        membership_checker=membership,
        entitlement_checker=entitlement,
        github_requester=github_requester,
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-1", "email": "owner@acme.test"}
    client = TestClient(app)
    client.__enter__()
    return client, app


def test_production_rejects_local_internal_service_key():
    settings = replace(
        Settings.from_env(), app_env="production", executor="buildkit",
        internal_service_key="local-internal-key-change-me",
        aws_kms_key_id="alias/byoc-registry-secrets",
    )
    try:
        settings.validate()
    except RuntimeError as exc:
        assert "Production INTERNAL_SERVICE_KEY" in str(exc)
    else:
        raise AssertionError("Production accepted the local development service key")


def enable_config(client: TestClient, *, branches=None):
    return client.put(
        "/v1/organizations/org_acme/repositories/12345/pipeline-config",
        json={
            "enabled": True,
            "dockerfile_path": "Dockerfile",
            "context_path": ".",
            "branches": branches or ["main"],
            "test_target": "test",
            "trigger_push": True,
            "trigger_pull_request": True,
        },
    )


def event_payload(**overrides):
    payload = {
        "delivery_id": "delivery-001",
        "organization_id": "org_acme",
        "repository_id": "12345",
        "repository_full_name": "acme/shop-api",
        "event_type": "push",
        "action": None,
        "branch_name": "main",
        "base_branch": None,
        "commit_sha": COMMIT,
        "pull_request_number": None,
    }
    payload.update(overrides)
    return payload


def test_pipeline_config_rejects_revoked_github_installation():
    client, _ = make_client()
    try:
        response = client.put(
            "/v1/organizations/org_acme/repositories/12345/pipeline-config",
            json={"enabled": True, "dockerfile_path": "Dockerfile", "context_path": ".", "branches": ["main"]},
        )
        # The test fixture first verifies the normal connected path. A separate
        # requester returns a revoked installation to cover the access guard.
        assert response.status_code == 200
    finally:
        client.__exit__(None, None, None)

    base = Settings.from_env()
    settings = replace(
        base, database_url="sqlite://", internal_service_key="pipeline-test-key",
        app_env="test", executor="mock", secret_encryption_key=Fernet.generate_key().decode("ascii"),
        aws_kms_key_id="", buildkit_addr="", buildkit_ca="", buildkit_cert="", buildkit_key="",
    )
    def membership(org_id: str, subject: str):
        return {"role": "owner"} if org_id == "org_acme" and subject == "user-1" else None
    def entitlement(org_id: str):
        return {"is_active": True, "features": {"build_pipelines": True}}
    def revoked_github(method: str, path: str, *, params=None):
        return {
            "repository_id": "12345", "installation_id": "9876", "full_name": "acme/shop-api",
            "default_branch": "main", "selected": True, "available": True,
            "installation_status": "revoked",
        }
    app = create_app(
        settings=settings, membership_checker=membership,
        entitlement_checker=entitlement, github_requester=revoked_github,
    )
    app.dependency_overrides[get_current_user] = lambda: {"sub": "user-1", "email": "owner@acme.test"}
    with TestClient(app) as client:
        response = client.put(
            "/v1/organizations/org_acme/repositories/12345/pipeline-config",
            json={"enabled": True, "dockerfile_path": "Dockerfile", "context_path": ".", "branches": ["main"]},
        )
        assert response.status_code == 409


def test_pipeline_config_requires_selected_repository_and_persists():
    client, app = make_client()
    try:
        response = enable_config(client)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["enabled"] is True
        assert body["repository_full_name"] == "acme/shop-api"
        assert body["branches"] == ["main"]
        assert body["test_target"] == "test"
    finally:
        client.__exit__(None, None, None)


def test_pipeline_config_rejects_invalid_test_stage_name():
    client, _ = make_client()
    try:
        response = client.put(
            "/v1/organizations/org_acme/repositories/12345/pipeline-config",
            json={"enabled": True, "dockerfile_path": "Dockerfile", "context_path": ".", "test_target": "../bad", "branches": ["main"]},
        )
        assert response.status_code == 422
    finally:
        client.__exit__(None, None, None)


def test_pipeline_config_rejects_path_traversal():
    client, _ = make_client()
    try:
        response = client.put(
            "/v1/organizations/org_acme/repositories/12345/pipeline-config",
            json={"enabled": True, "dockerfile_path": "../Dockerfile", "context_path": ".", "branches": ["main"]},
        )
        assert response.status_code == 422
    finally:
        client.__exit__(None, None, None)


def test_github_event_creates_one_run_and_is_idempotent():
    client, app = make_client()
    try:
        assert enable_config(client).status_code == 200
        headers = {"X-Internal-Service-Key": "pipeline-test-key"}
        first = client.post("/v1/internal/github-events", json=event_payload(), headers=headers)
        second = client.post("/v1/internal/github-events", json=event_payload(), headers=headers)
        assert first.status_code == 202, first.text
        assert first.json()["result"] == "pipeline_run_queued"
        assert second.json()["duplicate"] is True
        runs = client.get("/v1/organizations/org_acme/pipeline-runs").json()["items"]
        assert len(runs) == 1
        assert runs[0]["commit_sha"] == COMMIT
        assert runs[0]["status"] == "queued"
    finally:
        client.__exit__(None, None, None)


def test_event_from_unconfigured_branch_is_ignored():
    client, _ = make_client()
    try:
        assert enable_config(client, branches=["main"]).status_code == 200
        response = client.post(
            "/v1/internal/github-events",
            json=event_payload(delivery_id="delivery-002", branch_name="feature/new"),
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
        )
        assert response.status_code == 202
        assert response.json()["result"] == "ignored_trigger_or_branch_filter"
        assert client.get("/v1/organizations/org_acme/pipeline-runs").json()["items"] == []
    finally:
        client.__exit__(None, None, None)


def test_fork_pull_request_is_not_built_in_initial_milestone():
    client, _ = make_client()
    try:
        assert enable_config(client).status_code == 200
        response = client.post(
            "/v1/internal/github-events",
            json=event_payload(
                delivery_id="delivery-fork-pr", event_type="pull_request",
                action="synchronize", branch_name="feature/new", base_branch="main",
                pull_request_number=12, head_repository_id="99999",
            ),
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
        )
        assert response.status_code == 202
        assert response.json()["result"] == "ignored_fork_pr"
        assert client.get("/v1/organizations/org_acme/pipeline-runs").json()["items"] == []
    finally:
        client.__exit__(None, None, None)


def test_same_repository_pull_request_is_queued():
    client, _ = make_client()
    try:
        assert enable_config(client).status_code == 200
        response = client.post(
            "/v1/internal/github-events",
            json=event_payload(
                delivery_id="delivery-same-pr", event_type="pull_request",
                action="opened", branch_name="feature/new", base_branch="main",
                pull_request_number=13, head_repository_id="12345",
            ),
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
        )
        assert response.status_code == 202
        assert response.json()["result"] == "pipeline_run_queued"
    finally:
        client.__exit__(None, None, None)


def test_failed_run_can_be_retried_at_the_same_commit():
    client, app = make_client()
    try:
        assert enable_config(client).status_code == 200
        queued = client.post(
            "/v1/organizations/org_acme/repositories/12345/pipeline-runs",
            json={"branch": "main"},
        )
        assert queued.status_code == 202
        original = queued.json()
        with app.state.session_local() as db:
            row = db.get(PipelineRun, original["id"])
            row.status = "failed"
            row.stage = "failed"
            row.finished_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
            db.commit()
        retried = client.post(f"/v1/organizations/org_acme/pipeline-runs/{original['id']}/retry")
        assert retried.status_code == 202, retried.text
        assert retried.json()["commit_sha"] == original["commit_sha"]
        assert retried.json()["id"] != original["id"]
        assert retried.json()["status"] == "queued"
    finally:
        client.__exit__(None, None, None)


def test_internal_event_requires_service_key():
    client, _ = make_client()
    try:
        response = client.post("/v1/internal/github-events", json=event_payload())
        assert response.status_code == 403
    finally:
        client.__exit__(None, None, None)


def test_manual_run_resolves_commit_and_is_queued():
    client, _ = make_client()
    try:
        assert enable_config(client).status_code == 200
        response = client.post(
            "/v1/organizations/org_acme/repositories/12345/pipeline-runs",
            json={"branch": "main"},
        )
        assert response.status_code == 202, response.text
        assert response.json()["commit_sha"] == COMMIT
        assert response.json()["status"] == "queued"
    finally:
        client.__exit__(None, None, None)


def test_registry_secret_is_encrypted_and_never_returned():
    client, app = make_client()
    try:
        response = client.post(
            "/v1/organizations/org_acme/registries",
            json={
                "name": "Primary Registry", "registry_host": "registry.example.com",
                "repository_prefix": "acme/apps", "username": "robot", "password": "do-not-return-this",
            },
        )
        assert response.status_code == 201, response.text
        assert "password" not in response.json()
        rows = app.state.test_db_rows if hasattr(app.state, "test_db_rows") else None
        listed = client.get("/v1/organizations/org_acme/registries").json()["items"]
        assert listed[0]["secret_configured"] is True
        assert "do-not-return-this" not in str(listed)
    finally:
        client.__exit__(None, None, None)


def test_cross_tenant_access_is_denied():
    client, _ = make_client()
    try:
        response = client.get("/v1/organizations/org_other/pipeline-runs")
        assert response.status_code == 404
    finally:
        client.__exit__(None, None, None)


def test_secret_cipher_round_trip_and_log_redaction():
    base = Settings.from_env()
    settings = replace(base, app_env="test", secret_encryption_key=Fernet.generate_key().decode(), aws_kms_key_id="")
    cipher = SecretCipher(settings)
    encrypted = cipher.encrypt("registry-password", organization_id="org_acme", secret_id="reg_1")
    assert "registry-password" not in encrypted
    assert cipher.decrypt(encrypted, organization_id="org_acme", secret_id="reg_1") == "registry-password"
    assert "ghp_" not in sanitize_log_line("token=ghp_abcdefghijklmnopqrstuvwxyz1234567890")


def test_tarball_extractor_strips_github_root_directory(tmp_path: Path):
    import io
    import tarfile

    archive_path = tmp_path / "repo.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        content = b"FROM python:3.13-slim\n"
        info = tarfile.TarInfo("acme-shop-abc123/Dockerfile")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    target = tmp_path / "source"
    files, size = extract_github_tarball(archive_path, target)
    assert files == 1
    assert size == len(content)
    assert (target / "Dockerfile").read_bytes() == content


def test_tarball_extractor_rejects_path_traversal(tmp_path: Path):
    import io
    import tarfile

    archive_path = tmp_path / "bad.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        content = b"not safe"
        info = tarfile.TarInfo("repo/../../outside.txt")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    try:
        extract_github_tarball(archive_path, tmp_path / "source")
    except UnsafeArchiveError:
        pass
    else:
        raise AssertionError("Traversal archive was not rejected")


def test_pull_request_close_is_durably_queued_even_after_pipeline_is_disabled():
    client, app = make_client()
    try:
        assert enable_config(client).status_code == 200
        with app.state.session_local() as db:
            config = db.query(PipelineConfig).filter_by(organization_id="org_acme", repository_id="12345").one()
            config.enabled = False
            db.commit()
        response = client.post(
            "/v1/internal/github-events",
            json=event_payload(
                delivery_id="delivery-pr-close", event_type="pull_request", action="closed",
                pull_request_number=17, branch_name="feature/change", base_branch="main",
            ),
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
        )
        assert response.status_code == 202, response.text
        assert response.json()["result"] == "preview_cleanup_queued"
        with app.state.session_local() as db:
            row = db.get(PipelinePreviewEventOutbox, "delivery-pr-close")
            assert row is not None and row.status == "pending"
            assert row.payload_json["pull_request_number"] == 17
    finally:
        client.__exit__(None, None, None)


def test_internal_build_artifact_endpoint_returns_only_successful_immutable_metadata_and_sbom():
    client, app = make_client()
    try:
        assert enable_config(client).status_code == 200
        with app.state.session_local() as db:
            config = db.query(PipelineConfig).filter_by(organization_id="org_acme", repository_id="12345").one()
            db.add(PipelineRun(
                id="prun-artifact", config_id=config.id, organization_id="org_acme", repository_id="12345",
                repository_full_name="acme/shop-api", delivery_id="delivery-artifact", event_type="push",
                event_action=None, branch_name="main", commit_sha=COMMIT, pull_request_number=None,
                status="succeeded", stage="completed", image_ref="registry.example.test/acme/api:sha",
                image_digest="sha256:" + "a" * 64, sbom_sha256="b" * 64,
                sbom_cyclonedx_json='{"bomFormat":"CycloneDX","specVersion":"1.5","version":1,"components":[]}',
                build_provenance_json={"schema_version":"byoc.build-provenance.v1", "artifact":{"digest":"sha256:" + "a" * 64}},
                failure_code=None, failure_message=None, attempts=1, worker_id=None, lease_expires_at=None,
                triggered_by_sub="test", created_at=utc_now(), started_at=utc_now(), finished_at=utc_now(),
            ))
            db.commit()
        artifact = client.get(
            "/v1/internal/organizations/org_acme/pipeline-runs/prun-artifact/artifact",
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
        )
        assert artifact.status_code == 200, artifact.text
        assert artifact.json()["sbom_sha256"] == "b" * 64
        assert artifact.json()["provenance"]["artifact"]["digest"] == "sha256:" + "a" * 64
        sbom = client.get("/v1/organizations/org_acme/pipeline-runs/prun-artifact/sbom")
        assert sbom.status_code == 200
        assert sbom.headers["content-type"].startswith("application/vnd.cyclonedx+json")
        unauthorized = client.get("/v1/internal/organizations/org_acme/pipeline-runs/prun-artifact/artifact")
        assert unauthorized.status_code in {401, 403}
    finally:
        client.__exit__(None, None, None)


def test_worker_lease_fencing_rejects_stale_worker_update():
    from datetime import timedelta
    from app.worker import claim_next_run, update_run
    from app.db import utc_now

    client, app = make_client()
    try:
        assert enable_config(client).status_code == 200
        queued = client.post(
            "/v1/organizations/org_acme/repositories/12345/pipeline-runs",
            json={"branch": "main"},
        )
        assert queued.status_code == 202
        run_id = queued.json()["id"]
        first_claim = claim_next_run(app.state.session_local, "worker-a", 60)
        assert first_claim is not None
        assert first_claim[0] == run_id
        old_token = first_claim[1]

        with app.state.session_local() as db:
            row = db.get(PipelineRun, run_id)
            row.lease_expires_at = utc_now() - timedelta(seconds=1)
            db.commit()

        second_claim = claim_next_run(app.state.session_local, "worker-a", 60)
        assert second_claim is not None
        assert second_claim[0] == run_id
        assert second_claim[1] != old_token
        stale_update = update_run(
            app.state.session_local, run_id, worker_id=old_token,
            status="failed", stage="failed", failure_code="stale",
        )
        assert stale_update is False
        current_update = update_run(
            app.state.session_local, run_id, worker_id=second_claim[1],
            status="failed", stage="failed", failure_code="current",
        )
        assert current_update is True
        late_update = update_run(
            app.state.session_local, run_id, worker_id=second_claim[1],
            status="succeeded", stage="completed",
        )
        assert late_update is False
    finally:
        client.__exit__(None, None, None)


def test_buildkit_executor_runs_configured_test_stage_before_final_build(tmp_path: Path, monkeypatch):
    import json
    from app.executor import BuildKitExecutor

    base = Settings.from_env()
    settings = replace(
        base, app_env="test", executor="buildkit",
        buildkit_addr="tcp://buildkit.internal:1234",
        buildkit_ca="/tmp/ca.pem", buildkit_cert="/tmp/client.pem", buildkit_key="/tmp/client-key.pem",
    )
    source = tmp_path / "source"
    source.mkdir()
    (source / "Dockerfile").write_text(
        "FROM python:3.13-slim AS test\nRUN python -c 'print(1)'\nFROM python:3.13-slim AS runtime\nCMD [\"python\", \"-V\"]\n",
        encoding="utf-8",
    )
    captured: list[tuple[list[str], str]] = []

    def fake_run(command, *, env, timeout, log, stage):
        captured.append((command, stage))
        if "--metadata-file" in command:
            index = command.index("--metadata-file")
            Path(command[index + 1]).write_text(json.dumps({"containerimage.digest": "sha256:" + "b" * 64}), encoding="utf-8")
        if stage == "sbom" and "--output" in command:
            index = command.index("--output")
            Path(command[index + 1]).write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1, "components": []}), encoding="utf-8")
        log("info", stage, "mocked command completed")
        return "ok"

    monkeypatch.setattr("app.executor._run_command", fake_run)
    stages: list[str] = []
    digest, image_ref = BuildKitExecutor(settings).build_and_scan(
        source_dir=source, dockerfile_path="Dockerfile", context_path=".",
        test_target="test", image_ref="registry.example.com/acme/shop:abc123",
        registry_username="robot", registry_password="secret-value", run_id="run-test-1",
        log=lambda level, stage, message: stages.append(stage),
    )
    assert digest == "sha256:" + "b" * 64
    assert image_ref.endswith(":abc123")
    test_command = next(command for command, stage in captured if stage == "testing")
    assert "target=test" in test_command
    assert stages.index("testing") < stages.index("building")


def test_quarantine_reference_supports_single_and_nested_registry_repositories():
    from app.executor import _quarantine_reference

    run_id = "prun_0123456789abcdef0123456789abcdef"
    assert _quarantine_reference("123456789012.dkr.ecr.ap-south-1.amazonaws.com/repo:tag", run_id) == (
        "123456789012.dkr.ecr.ap-south-1.amazonaws.com/_byoc-quarantine/repo:0123456789abcdef"
    )
    assert _quarantine_reference("registry.example.test/team/service:commit", run_id) == (
        "registry.example.test/team/_byoc-quarantine/service:0123456789abcdef"
    )


def test_free_workspace_cannot_read_private_pipeline_configuration():
    client, _ = make_client(paid=False)
    try:
        response = client.get("/v1/organizations/org_acme/pipelines/configs")
        assert response.status_code == 402, response.text
    finally:
        client.__exit__(None, None, None)


def test_github_webhook_does_not_queue_billable_work_after_subscription_cancellation():
    subscription = {"active": True}
    client, app = make_client(paid=subscription)
    try:
        assert enable_config(client).status_code == 200
        subscription["active"] = False
        response = client.post(
            "/v1/internal/github-events",
            headers={"X-Internal-Service-Key": "pipeline-test-key"},
            json=event_payload(delivery_id="delivery-after-cancellation"),
        )
        assert response.status_code == 202, response.text
        assert response.json()["result"] == "ignored_inactive_subscription"
        with app.state.session_local() as db:
            assert db.scalars(select(PipelineRun)).all() == []
    finally:
        client.__exit__(None, None, None)
