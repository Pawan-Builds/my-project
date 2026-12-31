from __future__ import annotations

import argparse
import os
import signal
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from app.adapters import RuntimeCommandError, RuntimeExecutor


def available_capabilities() -> list[str]:
    capabilities: list[str] = []
    if shutil.which("docker"):
        try:
            check = subprocess.run(["docker", "compose", "version"], capture_output=True, text=True, timeout=8, check=False, shell=False)
            if check.returncode == 0:
                capabilities.append("docker_compose")
        except (OSError, subprocess.TimeoutExpired):
            pass
    if shutil.which("kubectl"):
        capabilities.append("kubernetes")
        if shutil.which("helm"):
            capabilities.append("helm")
    return capabilities


def validate_control_plane_url(base_url: str) -> None:
    from urllib.parse import urlparse
    parsed = urlparse(base_url)
    local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not local_http:
        raise RuntimeError("Deployment agents require HTTPS; plain HTTP is allowed only for localhost development")
    if not parsed.hostname:
        raise RuntimeError("A valid control-plane URL is required")


class DeploymentAgent:
    def __init__(self, base_url: str, target_id: str, token: str, *, poll_seconds: float = 3.0, ca_bundle: str | None = None):
        self.base_url = base_url.rstrip("/")
        validate_control_plane_url(self.base_url)
        self.target_id = target_id
        self.token = token
        self.poll_seconds = max(1.0, poll_seconds)
        self.verify: str | bool = ca_bundle if ca_bundle else True
        self.client = httpx.Client(timeout=httpx.Timeout(30.0, connect=8.0), verify=self.verify)
        self.executor = RuntimeExecutor()
        self.capabilities = available_capabilities()
        self.stopping = threading.Event()
        self.heartbeat_interval_seconds = 30.0

    def request(self, method: str, path: str, *, lease: str | None = None, json_body: dict | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"}
        if lease:
            headers["X-Deployment-Lease"] = lease
        response = self.client.request(method, f"{self.base_url}{path}", headers=headers, json=json_body)
        if response.status_code >= 400:
            raise RuntimeError(f"Control plane request failed ({response.status_code}): {response.text[:500]}")
        value = response.json() if response.content else {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def enroll(base_url: str, target_id: str, enrollment_token: str, *, ca_bundle: str | None = None) -> str:
        verify: str | bool = ca_bundle if ca_bundle else True
        validate_control_plane_url(base_url)
        capabilities = available_capabilities()
        if not capabilities:
            raise RuntimeError("No supported runtime tools detected. Install Docker Compose V2 or kubectl (and Helm for Helm targets).")
        with httpx.Client(timeout=15.0, verify=verify) as client:
            response = client.post(
                f"{base_url.rstrip('/')}/v1/agent/enroll",
                json={"target_id": target_id, "enrollment_token": enrollment_token,
                      "agent_version": "0.2.0", "capabilities": capabilities},
            )
        if response.status_code >= 400:
            raise RuntimeError(f"Enrollment failed ({response.status_code}): {response.text[:500]}")
        token = response.json().get("agent_token")
        if not isinstance(token, str) or not token.startswith("byoc_agent_"):
            raise RuntimeError("Control plane returned an invalid agent credential")
        return token

    @staticmethod
    def save_token(path: str, token: str) -> None:
        destination = Path(path).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination.write_text(token + "\n", encoding="utf-8")
        os.chmod(destination, 0o600)

    def heartbeat(self) -> None:
        if not self.capabilities:
            raise RuntimeError("No supported runtime tools are installed on this target")
        self.request("POST", "/v1/agent/heartbeat", json_body={
            "agent_version": "0.2.0", "capabilities": self.capabilities
        })

    def _renew_lease(self, job_id: str, lease: str, stop: threading.Event, *, preview: bool = False) -> None:
        lease_path = f"/v1/agent/previews/{job_id}/lease" if preview else f"/v1/agent/jobs/{job_id}/lease"
        while not stop.wait(45):
            try:
                self.request("POST", lease_path, lease=lease, json_body={})
            except Exception:
                # The result endpoint will reject an expired/replaced lease; do not invent success.
                pass

    def process(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        phase = job["phase"]
        lease = job["lease_token"]
        stop_renewal = threading.Event()
        renewer = threading.Thread(target=self._renew_lease, args=(job_id, lease, stop_renewal), kwargs={"preview": phase == "cleanup_preview"}, daemon=True)
        renewer.start()
        try:
            if phase == "cleanup_preview":
                summary, output = self.executor.cleanup(job)
                self.request("POST", f"/v1/agent/previews/{job_id}/cleanup-result", lease=lease,
                             json_body={"succeeded": True, "summary": summary, "output": output})
            elif phase == "plan":
                summary, output = self.executor.plan(job)
                payload = {"succeeded": True, "summary": summary, "output": output}
                self.request("POST", f"/v1/agent/jobs/{job_id}/plan", lease=lease, json_body=payload)
            elif phase == "deploy":
                summary, output = self.executor.apply(job)
                payload = {"succeeded": True, "summary": summary, "output": output}
                self.request("POST", f"/v1/agent/jobs/{job_id}/deploy-result", lease=lease, json_body=payload)
            elif phase == "reconcile":
                summary, output = self.executor.reconcile(job)
                payload = {
                    "runtime_state": summary.get("runtime_state", "unknown"),
                    "observed_image_ref": summary.get("observed_image_ref"),
                    "observed_image_digest": summary.get("observed_image_digest"),
                    "summary": summary,
                }
                self.request("POST", f"/v1/agent/jobs/{job_id}/reconcile", lease=lease, json_body=payload)
            else:
                raise RuntimeError("Unknown deployment job phase")
        except RuntimeCommandError as exc:
            result = {"succeeded": False, "failure_code": exc.code, "output": exc.output,
                      "summary": {"message": str(exc)[:500]}}
            endpoint = (
                f"/v1/agent/previews/{job_id}/cleanup-result" if phase == "cleanup_preview" else
                f"/v1/agent/jobs/{job_id}/reconcile" if phase == "reconcile" else
                f"/v1/agent/jobs/{job_id}/{'plan' if phase == 'plan' else 'deploy-result'}"
            )
            if phase == "reconcile":
                result = {"runtime_state": "unknown", "summary": {"inspection_error": "agent_execution_error"}}
            try:
                self.request("POST", endpoint, lease=lease, json_body=result)
            except Exception:
                pass
        except Exception as exc:
            result = {"succeeded": False, "failure_code": "agent_execution_error",
                      "output": str(exc)[:4000], "summary": {"message": "Agent execution failed"}}
            endpoint = (
                f"/v1/agent/previews/{job_id}/cleanup-result" if phase == "cleanup_preview" else
                f"/v1/agent/jobs/{job_id}/reconcile" if phase == "reconcile" else
                f"/v1/agent/jobs/{job_id}/{'plan' if phase == 'plan' else 'deploy-result'}"
            )
            if phase == "reconcile":
                result = {"runtime_state": "unknown", "summary": {"inspection_error": "agent_execution_error"}}
            try:
                self.request("POST", endpoint, lease=lease, json_body=result)
            except Exception:
                pass
        finally:
            stop_renewal.set()
            renewer.join(timeout=2)

    def run(self) -> None:
        last_heartbeat = 0.0
        while not self.stopping.is_set():
            try:
                now = time.monotonic()
                if now - last_heartbeat >= self.heartbeat_interval_seconds:
                    self.heartbeat()
                    last_heartbeat = now
                result = self.request("POST", "/v1/agent/jobs/claim", json_body={})
                job = result.get("job")
                if job:
                    self.process(job)
                else:
                    self.stopping.wait(self.poll_seconds)
            except (httpx.HTTPError, RuntimeError):
                self.stopping.wait(max(self.poll_seconds, 5.0))

    def close(self) -> None:
        self.stopping.set()
        self.client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="BYOC customer-side deployment agent")
    sub = parser.add_subparsers(dest="command", required=True)
    enroll = sub.add_parser("enroll", help="Consume a one-time target enrollment token")
    enroll.add_argument("--url", required=True)
    enroll.add_argument("--target-id", required=True)
    enrollment_group = enroll.add_mutually_exclusive_group(required=True)
    enrollment_group.add_argument("--enrollment-token")
    enrollment_group.add_argument("--enrollment-token-env", help="Read the one-time enrollment token from this environment variable")
    enroll.add_argument("--token-file", default="~/.config/byoc/agent-token")
    enroll.add_argument("--ca-bundle")
    run = sub.add_parser("run", help="Poll and execute approved deployment jobs")
    run.add_argument("--url", required=True)
    run.add_argument("--target-id", required=True)
    run.add_argument("--token-file", default="~/.config/byoc/agent-token")
    run.add_argument("--poll-seconds", type=float, default=3.0)
    run.add_argument("--ca-bundle")
    args = parser.parse_args()

    if args.command == "enroll":
        enrollment_token = args.enrollment_token
        if args.enrollment_token_env:
            enrollment_token = os.environ.get(args.enrollment_token_env, "")
            if not enrollment_token:
                print(f"Environment variable {args.enrollment_token_env} is empty.", file=sys.stderr)
                return 2
        token = DeploymentAgent.enroll(args.url, args.target_id, enrollment_token, ca_bundle=args.ca_bundle)
        DeploymentAgent.save_token(args.token_file, token)
        print(f"Enrollment complete for target {args.target_id}. Agent token saved with mode 0600 to {Path(args.token_file).expanduser()}.")
        return 0

    token_path = Path(args.token_file).expanduser()
    if not token_path.is_file():
        print(f"Agent token file not found: {token_path}", file=sys.stderr)
        return 2
    token = token_path.read_text(encoding="utf-8").strip()
    if not token.startswith("byoc_agent_"):
        print("Agent token file contains an invalid credential.", file=sys.stderr)
        return 2
    agent = DeploymentAgent(args.url, args.target_id, token, poll_seconds=args.poll_seconds, ca_bundle=args.ca_bundle)
    signal.signal(signal.SIGINT, lambda *_: agent.close())
    signal.signal(signal.SIGTERM, lambda *_: agent.close())
    try:
        agent.run()
    finally:
        agent.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
