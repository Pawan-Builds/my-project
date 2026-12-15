from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx


SENSITIVE_KEY = ("secret", "password", "token", "credential", "private", "user_data", "environment", "env_vars", "access_key", "connection_string")


def validate_control_plane_url(value: str) -> None:
    parsed = urlparse(value)
    local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme != "https" and not local_http:
        raise RuntimeError("Infrastructure agents require HTTPS; HTTP is permitted only for localhost development")
    if not parsed.hostname:
        raise RuntimeError("A valid control-plane URL is required")


def run_command(args: list[str], timeout: int = 15) -> tuple[int, str]:
    if not args or not shutil.which(args[0]):
        return 127, "command_not_found"
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, shell=False, env={**os.environ, "NO_COLOR": "1"})
        return result.returncode, result.stdout[:1_000_000]
    except subprocess.TimeoutExpired:
        return 124, "command_timeout"
    except OSError:
        return 126, "command_execution_failed"


def _json_lines(text: str) -> list[dict[str, Any]]:
    values = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
            if isinstance(value, dict):
                values.append(value)
        except json.JSONDecodeError:
            continue
    return values


def collect_inventory(agent_type: str) -> tuple[list[dict[str, Any]], list[str]]:
    items: list[dict[str, Any]] = []
    capabilities: list[str] = []
    host_id = socket.gethostname()
    items.append({
        "provider": "onprem", "resource_type": "host.machine", "resource_id": host_id, "name": host_id,
        "location": None, "lifecycle_state": "reachable",
        "metadata": {"os": platform.system(), "os_release": platform.release(), "architecture": platform.machine(), "python": platform.python_version()},
    })

    if shutil.which("docker"):
        code, output = run_command(["docker", "info", "--format", "{{json .}}"], timeout=15)
        if code == 0:
            capabilities.append("docker_read_only")
            try:
                info = json.loads(output)
                items.append({
                    "provider": "docker", "resource_type": "docker.engine", "resource_id": f"docker://{host_id}", "name": host_id,
                    "lifecycle_state": "available",
                    "metadata": {"server_version": info.get("ServerVersion"), "operating_system": info.get("OperatingSystem"), "architecture": info.get("Architecture"), "cpus": info.get("NCPU"), "memory_bytes": info.get("MemTotal")},
                })
            except json.JSONDecodeError:
                pass
            code, output = run_command(["docker", "ps", "--all", "--format", "{{json .}}"], timeout=20)
            if code == 0:
                for row in _json_lines(output)[:1000]:
                    container_id = str(row.get("ID") or "")
                    if not container_id:
                        continue
                    items.append({
                        "provider": "docker", "resource_type": "docker.container", "resource_id": f"docker://{host_id}/container/{container_id}",
                        "name": str(row.get("Names") or container_id), "lifecycle_state": str(row.get("State") or "unknown"),
                        "metadata": {"image": row.get("Image"), "status": row.get("Status"), "ports": str(row.get("Ports", ""))[:256]},
                    })
            code, output = run_command(["docker", "compose", "ls", "--format", "json"], timeout=20)
            if code == 0:
                try:
                    projects = json.loads(output)
                    if isinstance(projects, list):
                        for project in projects[:500]:
                            items.append({
                                "provider": "docker", "resource_type": "docker.compose_project",
                                "resource_id": f"docker://{host_id}/compose/{project.get('Name', 'unknown')}",
                                "name": str(project.get("Name") or "Compose project"),
                                "lifecycle_state": str(project.get("Status") or "unknown"),
                                "metadata": {"config_files_present": bool(project.get("ConfigFiles"))},
                            })
                except json.JSONDecodeError:
                    pass

    if shutil.which("kubectl"):
        code, output = run_command(["kubectl", "get", "nodes", "-o", "json", "--request-timeout=12s"], timeout=18)
        if code == 0:
            capabilities.append("kubernetes_read_only")
            try:
                body = json.loads(output)
                for node in body.get("items", [])[:500]:
                    metadata = node.get("metadata", {})
                    status = node.get("status", {})
                    conditions = status.get("conditions", [])
                    ready = next((x.get("status") for x in conditions if x.get("type") == "Ready"), "Unknown")
                    labels = {k: str(v)[:128] for k, v in list(metadata.get("labels", {}).items())[:20] if not any(s in k.lower() for s in SENSITIVE_KEY)}
                    items.append({
                        "provider": "kubernetes", "resource_type": "kubernetes.node", "resource_id": str(metadata.get("uid") or metadata.get("name")),
                        "name": str(metadata.get("name") or "node"), "lifecycle_state": "ready" if ready == "True" else "not_ready",
                        "metadata": {"kubelet_version": status.get("nodeInfo", {}).get("kubeletVersion"), "os_image": status.get("nodeInfo", {}).get("osImage"), "architecture": status.get("nodeInfo", {}).get("architecture"), "labels": labels},
                    })
            except json.JSONDecodeError:
                pass
        for kind in ("namespaces", "deployments", "services", "statefulsets", "ingresses"):
            code, output = run_command(["kubectl", "get", kind, "-A", "-o", "json", "--request-timeout=12s"], timeout=18)
            if code != 0:
                continue
            try:
                body = json.loads(output)
                for obj in body.get("items", [])[:1000]:
                    meta = obj.get("metadata", {})
                    name = str(meta.get("name") or "unknown")
                    namespace = str(meta.get("namespace") or "cluster")
                    labels = {k: str(v)[:128] for k, v in list(meta.get("labels", {}).items())[:20] if not any(s in k.lower() for s in SENSITIVE_KEY)}
                    metadata: dict[str, Any] = {"namespace": namespace, "labels": labels}
                    spec = obj.get("spec", {})
                    if kind == "deployments":
                        metadata.update({"replicas": spec.get("replicas", 1), "ready_replicas": obj.get("status", {}).get("readyReplicas", 0), "images": [c.get("image") for c in spec.get("template", {}).get("spec", {}).get("containers", [])[:20]]})
                    elif kind == "services":
                        metadata.update({"service_type": spec.get("type"), "ports": [{"port": x.get("port"), "protocol": x.get("protocol")} for x in spec.get("ports", [])[:20]]})
                    elif kind == "statefulsets":
                        metadata.update({"replicas": spec.get("replicas", 1), "ready_replicas": obj.get("status", {}).get("readyReplicas", 0)})
                    items.append({
                        "provider": "kubernetes", "resource_type": f"kubernetes.{kind[:-1] if kind.endswith('s') else kind}",
                        "resource_id": str(meta.get("uid") or f"{namespace}/{name}"),
                        "name": name, "location": namespace,
                        "lifecycle_state": str(obj.get("status", {}).get("phase") or obj.get("status", {}).get("availableReplicas") or "present"),
                        "metadata": metadata,
                    })
            except json.JSONDecodeError:
                continue
        include_helm = os.getenv("BYOC_DISCOVERY_INCLUDE_HELM", "false").strip().lower() in {"1", "true", "yes"}
        if include_helm and shutil.which("helm"):
            # Helm's default secret-backed storage requires reading release Secrets.
            # Keep this opt-in because that RBAC permission is broader than the
            # Kubernetes read-only inventory permissions used by default.
            code, output = run_command(["helm", "list", "--all-namespaces", "--output", "json"], timeout=20)
            if code == 0:
                capabilities.append("helm_read_only")
                try:
                    releases = json.loads(output)
                    for release in releases[:1000] if isinstance(releases, list) else []:
                        items.append({
                            "provider": "kubernetes", "resource_type": "helm.release",
                            "resource_id": f"helm://{release.get('namespace', 'default')}/{release.get('name', 'unknown')}",
                            "name": str(release.get("name") or "Helm release"),
                            "location": str(release.get("namespace") or "default"),
                            "lifecycle_state": str(release.get("status") or "unknown"),
                            "metadata": {"chart": release.get("chart"), "app_version": release.get("app_version")},
                        })
                except json.JSONDecodeError:
                    pass

    # Avoid accidental large reports from noisy clusters/hosts.
    return items[:5000], sorted(set(capabilities))


class InfrastructureAgent:
    def __init__(self, base_url: str, agent_id: str, token: str, *, poll_seconds: float = 5.0, ca_bundle: str | None = None):
        validate_control_plane_url(base_url)
        self.base_url = base_url.rstrip("/")
        self.agent_id = agent_id
        self.token = token
        self.poll_seconds = max(2.0, poll_seconds)
        self.client = httpx.Client(timeout=httpx.Timeout(45, connect=10), verify=ca_bundle or True)
        self.stopping = threading.Event()

    def request(self, method: str, path: str, *, lease: str | None = None, body: dict | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.token}"}
        if lease:
            headers["X-Discovery-Lease"] = lease
        response = self.client.request(method, f"{self.base_url}{path}", headers=headers, json=body)
        if response.status_code >= 400:
            raise RuntimeError(f"Discovery control-plane request failed ({response.status_code})")
        value = response.json() if response.content else {}
        return value if isinstance(value, dict) else {}

    @staticmethod
    def enroll(base_url: str, agent_id: str, enrollment_token: str, *, ca_bundle: str | None = None) -> str:
        validate_control_plane_url(base_url)
        items, capabilities = collect_inventory("auto")
        if not items:
            raise RuntimeError("No host metadata could be collected")
        with httpx.Client(timeout=20, verify=ca_bundle or True) as client:
            response = client.post(
                f"{base_url.rstrip('/')}/v1/agents/enroll",
                json={"agent_id": agent_id, "enrollment_token": enrollment_token, "agent_version": "0.7.0", "capabilities": capabilities},
            )
        if response.status_code >= 400:
            raise RuntimeError(f"Enrollment failed ({response.status_code}): {response.text[:300]}")
        token = response.json().get("agent_token")
        if not isinstance(token, str) or not token.startswith("byoc_infra_agent_"):
            raise RuntimeError("Control plane returned an invalid agent credential")
        return token

    @staticmethod
    def save_token(path: str, token: str) -> None:
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        target.write_text(token + "\n", encoding="utf-8")
        os.chmod(target, 0o600)

    def heartbeat(self, capabilities: list[str]) -> None:
        self.request("POST", "/v1/agents/heartbeat", body={"agent_version": "0.7.0", "capabilities": capabilities})

    def _renew_lease(self, job_id: str, lease: str, stop: threading.Event) -> None:
        while not stop.wait(120):
            try:
                self.request("POST", f"/v1/agents/jobs/{job_id}/lease", lease=lease, body={})
            except Exception:
                return

    def run(self) -> None:
        last_heartbeat = 0.0
        items, capabilities = collect_inventory("auto")
        while not self.stopping.is_set():
            try:
                if time.monotonic() - last_heartbeat > 30:
                    self.heartbeat(capabilities)
                    last_heartbeat = time.monotonic()
                result = self.request("POST", "/v1/agents/jobs/claim", body={"wait_seconds": 0})
                job = result.get("job")
                if not job:
                    self.stopping.wait(self.poll_seconds)
                    continue
                stop_renewal = threading.Event()
                renewer = threading.Thread(target=self._renew_lease, args=(job["id"], job["lease_token"], stop_renewal), daemon=True)
                renewer.start()
                try:
                    # Refresh the snapshot for each job rather than trusting a stale cache.
                    items, capabilities = collect_inventory("auto")
                    report = {"succeeded": True, "items": items, "capabilities": capabilities, "agent_version": "0.7.0"}
                    self.request("POST", f"/v1/agents/jobs/{job['id']}/complete", lease=job["lease_token"], body=report)
                finally:
                    stop_renewal.set()
                    renewer.join(timeout=2)
            except (httpx.HTTPError, RuntimeError):
                # No secret-bearing request or token is written to logs.
                self.stopping.wait(max(5.0, self.poll_seconds))

    def close(self) -> None:
        self.stopping.set()
        self.client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="BYOC read-only infrastructure discovery agent")
    sub = parser.add_subparsers(dest="command", required=True)
    enroll = sub.add_parser("enroll", help="Consume a one-time enrollment token")
    enroll.add_argument("--url", required=True)
    enroll.add_argument("--agent-id", required=True)
    group = enroll.add_mutually_exclusive_group(required=True)
    group.add_argument("--enrollment-token")
    group.add_argument("--enrollment-token-env")
    enroll.add_argument("--token-file", default="~/.config/byoc/infrastructure-agent-token")
    enroll.add_argument("--ca-bundle")
    run = sub.add_parser("run", help="Run read-only inventory discovery")
    run.add_argument("--url", required=True)
    run.add_argument("--agent-id", required=True)
    run.add_argument("--token-file", default="~/.config/byoc/infrastructure-agent-token")
    run.add_argument("--poll-seconds", type=float, default=5.0)
    run.add_argument("--ca-bundle")
    args = parser.parse_args()
    if args.command == "enroll":
        enrollment_token = args.enrollment_token
        if args.enrollment_token_env:
            enrollment_token = os.environ.get(args.enrollment_token_env, "")
        if not enrollment_token:
            print("Enrollment token environment variable is empty.", file=sys.stderr)
            return 2
        token = InfrastructureAgent.enroll(args.url, args.agent_id, enrollment_token, ca_bundle=args.ca_bundle)
        InfrastructureAgent.save_token(args.token_file, token)
        print(f"Enrollment complete for {args.agent_id}; credential saved with file mode 0600.")
        return 0
    token_path = Path(args.token_file).expanduser()
    if not token_path.is_file():
        print(f"Agent token file not found: {token_path}", file=sys.stderr)
        return 2
    agent = InfrastructureAgent(args.url, args.agent_id, token_path.read_text(encoding="utf-8").strip(), poll_seconds=args.poll_seconds, ca_bundle=args.ca_bundle)
    signal.signal(signal.SIGTERM, lambda *_: agent.stopping.set())
    signal.signal(signal.SIGINT, lambda *_: agent.stopping.set())
    try:
        agent.run()
    finally:
        agent.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
