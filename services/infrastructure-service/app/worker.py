from __future__ import annotations

import logging
import os
import signal
import time
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any

import httpx

from app.config import Settings
from app.providers import aws, azure, gcp

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("byoc.infrastructure-worker")


class DiscoveryWorker:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))
        self.stopping = False
        self.base_url = os.getenv("INFRASTRUCTURE_SERVICE_URL", "http://infrastructure-service:8000").rstrip("/")
        self.headers = {"X-Internal-Service-Key": settings.worker_service_key}

    def request(self, method: str, path: str, **kwargs):
        return self.client.request(method, f"{self.base_url}{path}", headers={**self.headers, **kwargs.pop("headers", {})}, **kwargs)

    def claim(self) -> dict[str, Any] | None:
        response = self.request("GET", "/v1/internal/discovery-runs/claim")
        if response.status_code >= 400:
            raise RuntimeError(f"Discovery claim failed ({response.status_code})")
        return response.json().get("job")

    def _renew_lease(self, job_id: str, lease: str, stop: threading.Event) -> None:
        while not stop.wait(max(20, self.settings.worker_lease_seconds // 3)):
            try:
                response = self.request("POST", f"/v1/internal/discovery-runs/{job_id}/lease", headers={"X-Discovery-Lease": lease})
                if response.status_code >= 400:
                    logger.warning("Lease renewal rejected for discovery run %s (%s)", job_id, response.status_code)
                    return
            except Exception:
                logger.exception("Could not renew discovery lease for run %s", job_id)
                return

    def execute(self, job: dict[str, Any]) -> None:
        provider = job.get("provider")
        lease = str(job.get("lease_token") or "")
        stop_renewal = threading.Event()
        renewer = threading.Thread(target=self._renew_lease, args=(job["id"], lease, stop_renewal), daemon=True)
        renewer.start()
        try:
            if provider == "aws":
                connection = {key: job.get(key) for key in ("scope_id", "role_arn", "external_id", "regions")}
                items = aws.discover(connection, max_resources=self.settings.max_resources_per_run)
            elif provider == "azure":
                connection = {key: job.get(key) for key in ("scope_id", "tenant_id")}
                items = azure.discover(connection, max_resources=self.settings.max_resources_per_run)
            elif provider == "gcp":
                connection = {"scope_id": job.get("scope_id")}
                items = gcp.discover(connection, max_resources=self.settings.max_resources_per_run)
            else:
                raise RuntimeError("Unsupported provider")
            payload = {"succeeded": True, "items": items}
        except (aws.AwsDiscoveryError, azure.AzureDiscoveryError, gcp.GcpDiscoveryError) as exc:
            payload = {"succeeded": False, "error_code": exc.code, "error_summary": str(exc)}
        except Exception as exc:  # do not leak SDK request payloads or credentials
            logger.exception("Unexpected provider discovery failure for run %s (%s)", job.get("id"), type(exc).__name__)
            payload = {"succeeded": False, "error_code": "provider_worker_error", "error_summary": "Discovery worker encountered an unexpected provider error"}
        finally:
            stop_renewal.set()
            renewer.join(timeout=2)
        response = self.request("POST", f"/v1/internal/discovery-runs/{job['id']}/complete", headers={"X-Discovery-Lease": lease}, json=payload)
        if response.status_code >= 400:
            raise RuntimeError(f"Could not record discovery result ({response.status_code})")
        logger.info("Discovery run %s finished: %s (%s resources)", job["id"], "completed" if payload["succeeded"] else "failed", len(payload.get("items", [])))

    def run_once(self) -> bool:
        job = self.claim()
        if not job:
            return False
        self.execute(job)
        return True

    def run(self) -> None:
        # Each claimed job has its own lease-renewal thread. The API uses
        # SELECT ... FOR UPDATE SKIP LOCKED, so multiple worker threads and
        # multiple replicas can safely claim different jobs.
        active: set[Future] = set()
        with ThreadPoolExecutor(
            max_workers=self.settings.worker_concurrency,
            thread_name_prefix="infra-discovery",
        ) as pool:
            while not self.stopping or active:
                completed_now = {future for future in active if future.done()}
                active.difference_update(completed_now)
                for future in completed_now:
                    try:
                        future.result()
                    except Exception:
                        logger.exception("Infrastructure discovery execution failed")
                while not self.stopping and len(active) < self.settings.worker_concurrency:
                    try:
                        job = self.claim()
                    except (httpx.HTTPError, RuntimeError):
                        logger.exception("Infrastructure worker could not claim a job")
                        break
                    if not job:
                        break
                    active.add(pool.submit(self.execute, job))

                if active:
                    done, pending = wait(active, timeout=0.5, return_when=FIRST_COMPLETED)
                    active = set(pending)
                    for future in done:
                        try:
                            future.result()
                        except Exception:
                            logger.exception("Infrastructure discovery execution failed")
                elif not self.stopping:
                    time.sleep(self.settings.worker_poll_seconds)

    def close(self) -> None:
        self.stopping = True
        self.client.close()


def main() -> int:
    settings = Settings.from_env()
    settings.validate(component="worker")
    worker = DiscoveryWorker(settings)
    signal.signal(signal.SIGTERM, lambda *_: setattr(worker, "stopping", True))
    signal.signal(signal.SIGINT, lambda *_: setattr(worker, "stopping", True))
    try:
        worker.run()
    finally:
        worker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
