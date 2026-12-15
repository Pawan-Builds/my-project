from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import socket
import time
import uuid
import threading
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.archive import UnsafeArchiveError, extract_github_tarball
from app.config import Settings
from app.db import (
    PipelineConfig, PipelineLog, PipelineRun, RegistryConnection, PipelinePreviewEventOutbox,
    apply_migrations, build_engine, utc_now,
)
from app.executor import BuildExecutionError, BuildKitExecutor
from app.github_client import GitHubIntegrationClient, GitHubIntegrationError
from app.security import SecretCipher, sanitize_log_line


def append_log(SessionLocal, run_id: str, level: str, stage: str, message: str, *, worker_id: str | None = None) -> None:
    message = sanitize_log_line(message)
    with SessionLocal() as db:
        if worker_id is not None:
            active = db.get(PipelineRun, run_id)
            if active is None or active.status != "running" or active.worker_id != worker_id:
                return
        current = db.scalar(
            select(PipelineLog.sequence).where(PipelineLog.run_id == run_id)
            .order_by(PipelineLog.sequence.desc()).limit(1)
        ) or 0
        db.add(PipelineLog(
            id=f"plog_{uuid.uuid4().hex}", run_id=run_id, sequence=int(current) + 1,
            level=level, stage=stage, message=message, created_at=utc_now(),
        ))
        db.commit()


def update_run(SessionLocal, run_id: str, *, worker_id: str | None = None, lease_seconds: int = 900, **values) -> bool:
    with SessionLocal() as db:
        row = db.get(PipelineRun, run_id)
        if row is None:
            return False
        if worker_id is not None and (row.worker_id != worker_id or row.status != "running"):
            return False
        for key, value in values.items():
            setattr(row, key, value)
        row.lease_expires_at = utc_now() + timedelta(seconds=lease_seconds) if row.status == "running" else None
        db.commit()
        return True


def claim_next_run(SessionLocal, worker_id: str, lease_seconds: int) -> tuple[str, str] | None:
    now = utc_now()
    with SessionLocal() as db:
        # Recover a worker process that died after taking a lease.
        stale = db.scalars(select(PipelineRun).where(
            PipelineRun.status == "running", PipelineRun.lease_expires_at < now
        ).with_for_update(skip_locked=True).limit(20)).all()
        for row in stale:
            if row.attempts >= 3:
                row.status = "failed"
                row.stage = "recovery"
                row.failure_code = "worker_lease_expired"
                row.failure_message = "The worker stopped renewing its execution lease."
                row.finished_at = now
                row.lease_expires_at = None
            else:
                row.status = "queued"
                row.stage = "queued"
                row.worker_id = None
                row.lease_expires_at = None
        db.flush()
        row = db.scalars(select(PipelineRun).where(
            PipelineRun.status == "queued"
        ).order_by(PipelineRun.created_at.asc()).with_for_update(skip_locked=True).limit(1)).first()
        if row is None:
            db.commit()
            return None
        row.status = "running"
        row.stage = "checkout"
        row.attempts += 1
        # Per-attempt token fences off an old worker if its lease expires and
        # the same process later claims the run again.
        row.worker_id = f"{worker_id}:{row.id}:{row.attempts}"
        row.started_at = row.started_at or now
        row.lease_expires_at = now + timedelta(seconds=lease_seconds)
        db.commit()
        return row.id, row.worker_id


def process_run(run_id: str, worker_id: str, settings: Settings, SessionLocal, github: GitHubIntegrationClient, cipher: SecretCipher) -> None:
    last_stage = {"value": "checkout"}

    def log(level: str, stage: str, message: str) -> None:
        if stage != last_stage["value"]:
            update_run(
                SessionLocal, run_id, worker_id=worker_id,
                lease_seconds=settings.worker_lease_seconds, stage=stage,
            )
            last_stage["value"] = stage
        append_log(SessionLocal, run_id, level, stage, message, worker_id=worker_id)

    with SessionLocal() as db:
        run = db.get(PipelineRun, run_id)
        if run is None:
            return
        config = db.get(PipelineConfig, run.config_id)
        if config is None:
            log("error", "failed", "Pipeline configuration no longer exists.")
            update_run(SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, status="failed", stage="failed", failure_code="config_missing", failure_message="Pipeline configuration no longer exists.", finished_at=utc_now())
            return
        registry = db.get(RegistryConnection, config.registry_id) if config.registry_id else None
        run_data = {
            "attempts": run.attempts,
            "organization_id": run.organization_id,
            "repository_id": run.repository_id,
            "repository_full_name": run.repository_full_name,
            "commit_sha": run.commit_sha,
            "branch_name": run.branch_name,
        }
        config_data = {
            "dockerfile_path": config.dockerfile_path,
            "context_path": config.context_path,
            "test_target": config.test_target,
            "registry_id": config.registry_id,
        }
        registry_data = None
        if registry is not None:
            registry_data = {
                "id": registry.id,
                "host": registry.registry_host,
                "prefix": registry.repository_prefix,
                "username": registry.username,
                "ciphertext": registry.password_ciphertext,
            }

    heartbeat_stop = threading.Event()
    def renew_lease() -> None:
        while not heartbeat_stop.wait(max(20, settings.worker_lease_seconds // 3)):
            with SessionLocal() as heartbeat_db:
                active = heartbeat_db.get(PipelineRun, run_id)
                if active is None or active.status != "running" or active.worker_id != worker_id:
                    return
                active.lease_expires_at = utc_now() + timedelta(seconds=settings.worker_lease_seconds)
                heartbeat_db.commit()
    heartbeat_thread = threading.Thread(target=renew_lease, name=f"lease-{run_id[:12]}", daemon=True)
    heartbeat_thread.start()

    workspace = Path(settings.workspace_root) / f"{run_id}-attempt-{run_data['attempts']}"
    try:
        workspace.mkdir(parents=True, exist_ok=False)
        archive = workspace / "source.tar.gz"
        source = workspace / "source"
        log("info", "checkout", f"Retrieving {run_data['repository_full_name']} at commit {run_data['commit_sha'][:12]}.")
        github.download_archive(run_data["organization_id"], run_data["repository_id"], run_data["commit_sha"], archive)
        file_count, expanded = extract_github_tarball(
            archive, source, max_files=settings.archive_max_files,
            max_expanded_bytes=settings.archive_max_expanded_bytes,
        )
        archive.unlink(missing_ok=True)
        log("info", "checkout", f"Source snapshot extracted: {file_count} files, {expanded} bytes.")

        dockerfile_path = config_data["dockerfile_path"]
        context_path = config_data["context_path"]
        dockerfile = (source / dockerfile_path).resolve()
        context = (source / context_path).resolve()
        root = source.resolve()
        if root not in dockerfile.parents and dockerfile != root:
            raise UnsafeArchiveError("Configured Dockerfile path escaped the source directory")
        if root not in context.parents and context != root:
            raise UnsafeArchiveError("Configured build context escaped the source directory")
        if not dockerfile.is_file() or not context.is_dir():
            raise BuildExecutionError("Configured Dockerfile or build context was not found in this commit")

        if settings.executor == "mock":
            log("warning", "simulation", "SIMULATED RUN ONLY: no image was built, scanned or pushed.")
            time.sleep(0.05)
            log("warning", "simulation", "Configure a dedicated mTLS BuildKit endpoint to execute real builds.")
            update_run(
                SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, status="simulated", stage="simulated",
                failure_code=None, failure_message=None, image_ref=None, image_digest=None,
                finished_at=utc_now(),
            )
            return

        if registry_data is None:
            raise BuildExecutionError("Select an OCI registry connection before enabling real image builds")
        password = cipher.decrypt(
            registry_data["ciphertext"], organization_id=run_data["organization_id"],
            secret_id=registry_data["id"],
        )
        repo_part = re.sub(r"[^a-z0-9._/-]+", "-", run_data["repository_full_name"].lower()).strip("-/.")
        repo_part = repo_part.replace("/", "-")
        image_name = f"{registry_data['prefix']}/{repo_part}".lower()
        image_name = re.sub(r"[^a-z0-9._/-]+", "-", image_name).strip("-/.")
        image_ref = f"{registry_data['host']}/{image_name}:{run_data['commit_sha'][:12]}"
        update_run(SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, stage="scanning")
        executor = BuildKitExecutor(settings)
        digest, built_ref, sbom_json, provenance = executor.build_and_scan_with_artifacts(
            source_dir=source,
            dockerfile_path=dockerfile_path,
            context_path=context_path,
            test_target=config_data["test_target"],
            image_ref=image_ref,
            registry_username=registry_data["username"],
            registry_password=password,
            run_id=run_id,
            log=log,
            provenance_inputs={
                "repository_full_name": run_data["repository_full_name"],
                "commit_sha": run_data["commit_sha"],
            },
        )
        sbom_sha256 = hashlib.sha256(sbom_json.encode("utf-8")).hexdigest()
        log("info", "completed", f"Image built, scanned and published: {built_ref}. SBOM SHA-256: {sbom_sha256}.")
        update_run(
            SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, status="succeeded", stage="completed",
            image_ref=built_ref, image_digest=digest, sbom_sha256=sbom_sha256,
            sbom_cyclonedx_json=sbom_json, build_provenance_json=provenance,
            failure_code=None, failure_message=None, finished_at=utc_now(),
        )
    except (GitHubIntegrationError, UnsafeArchiveError, BuildExecutionError, RuntimeError) as exc:
        log("error", "failed", str(exc))
        update_run(
            SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, status="failed", stage="failed",
            failure_code=type(exc).__name__.lower(), failure_message=str(exc)[:1000], finished_at=utc_now(),
        )
    except Exception:
        log("error", "failed", "Unexpected worker error. Check platform telemetry; internal exception details are not exposed.")
        update_run(
            SessionLocal, run_id, worker_id=worker_id, lease_seconds=settings.worker_lease_seconds, status="failed", stage="failed",
            failure_code="unexpected_worker_error", failure_message="The build worker encountered an unexpected error.", finished_at=utc_now(),
        )
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=2)
        shutil.rmtree(workspace, ignore_errors=True)


async def dispatch_preview_close_events(settings: Settings, SessionLocal) -> None:
    """Durably notify the deployment service when a same-repository PR closes."""
    import httpx

    endpoint = settings.deployment_service_url + "/v1/internal/previews/close"
    headers = {"X-Internal-Service-Key": settings.internal_service_key}
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
        while True:
            claimed_id = None
            payload = None
            now = utc_now()
            with SessionLocal() as db:
                row = db.scalar(select(PipelinePreviewEventOutbox).where(
                    ((PipelinePreviewEventOutbox.status == "pending") & (PipelinePreviewEventOutbox.available_at <= now))
                    | ((PipelinePreviewEventOutbox.status == "claimed") & (PipelinePreviewEventOutbox.claimed_until < now))
                ).order_by(PipelinePreviewEventOutbox.created_at.asc()).with_for_update(skip_locked=True).limit(1))
                if row is not None:
                    row.status = "claimed"
                    row.attempts += 1
                    row.claimed_until = now + timedelta(seconds=60)
                    claimed_id = row.delivery_id
                    payload = dict(row.payload_json)
                    db.commit()
            if claimed_id is None:
                await asyncio.sleep(2.0)
                continue
            try:
                response = await client.post(endpoint, json=payload, headers=headers)
                if response.status_code not in {200, 202}:
                    raise RuntimeError(f"deployment service returned HTTP {response.status_code}")
                with SessionLocal() as db:
                    row = db.get(PipelinePreviewEventOutbox, claimed_id)
                    if row is not None:
                        row.status = "delivered"
                        row.delivered_at = utc_now()
                        row.claimed_until = None
                        row.last_error = None
                        db.commit()
            except Exception as exc:
                with SessionLocal() as db:
                    row = db.get(PipelinePreviewEventOutbox, claimed_id)
                    if row is not None:
                        row.status = "pending"
                        row.available_at = utc_now() + timedelta(seconds=min(3600, 2 ** min(row.attempts, 10)))
                        row.claimed_until = None
                        row.last_error = type(exc).__name__[:500]
                        db.commit()
                await asyncio.sleep(0.2)


async def run_worker(settings: Settings) -> None:
    settings.validate()
    engine = build_engine(settings.database_url)
    apply_migrations(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    github = GitHubIntegrationClient(settings)
    cipher = SecretCipher(settings)
    concurrency = max(1, min(16, int(os.getenv("PIPELINE_WORKER_CONCURRENCY", "2"))))
    worker_id = f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    active: set[asyncio.Task] = set()
    preview_dispatcher = asyncio.create_task(dispatch_preview_close_events(settings, SessionLocal))

    try:
        while True:
            active = {task for task in active if not task.done()}
            while len(active) < concurrency:
                claim = claim_next_run(SessionLocal, worker_id, settings.worker_lease_seconds)
                if claim is None:
                    break
                run_id, lease_token = claim
                active.add(asyncio.create_task(
                    asyncio.to_thread(process_run, run_id, lease_token, settings, SessionLocal, github, cipher)
                ))
            if active:
                done, pending = await asyncio.wait(active, timeout=settings.worker_poll_seconds, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    try:
                        task.result()
                    except Exception:
                        # process_run already records safe failure details; keep the worker loop alive.
                        pass
                active = set(pending)
            else:
                await asyncio.sleep(settings.worker_poll_seconds)
    finally:
        preview_dispatcher.cancel()
        await asyncio.gather(preview_dispatcher, return_exceptions=True)
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        engine.dispose()


def main() -> None:
    import logging
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    settings = Settings.from_env()
    asyncio.run(run_worker(settings))


if __name__ == "__main__":
    main()
