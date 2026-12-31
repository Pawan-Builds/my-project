from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml


class RuntimeCommandError(RuntimeError):
    def __init__(self, code: str, message: str, output: str = ""):
        super().__init__(message)
        self.code = code
        self.output = output[-12000:]


def _run(args: list[str], *, timeout: int = 300, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    if not args or any(not isinstance(arg, str) for arg in args):
        raise RuntimeCommandError("invalid_command", "Invalid runtime command")
    try:
        # Preserve only runtime-specific configuration needed to reach the target
        # runtime and its local credential store. Do not inherit cloud-provider
        # or arbitrary shell credentials from the agent process.
        import os
        inherited = os.environ
        safe_env = {
            "PATH": inherited.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": inherited.get("HOME", "/tmp"),
            "LANG": inherited.get("LANG", "C.UTF-8"),
            "DOCKER_HOST": inherited.get("DOCKER_HOST", ""),
            "DOCKER_CONTEXT": inherited.get("DOCKER_CONTEXT", ""),
            "DOCKER_CONFIG": inherited.get("DOCKER_CONFIG", ""),
            "KUBECONFIG": inherited.get("KUBECONFIG", ""),
            "HELM_CONFIG_HOME": inherited.get("HELM_CONFIG_HOME", ""),
            "HELM_CACHE_HOME": inherited.get("HELM_CACHE_HOME", ""),
            "HELM_DATA_HOME": inherited.get("HELM_DATA_HOME", ""),
        }
        safe_env = {key: value for key, value in safe_env.items() if value}
        result = subprocess.run(
            args, input=stdin, text=True, capture_output=True, timeout=timeout,
            check=False, shell=False, env=safe_env,
        )
    except FileNotFoundError as exc:
        raise RuntimeCommandError("runtime_tool_missing", f"Required runtime tool is not installed: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeCommandError("runtime_command_timeout", f"Runtime command timed out: {args[0]}", str(exc.stdout or "")) from exc
    output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
    if result.returncode != 0:
        raise RuntimeCommandError("runtime_command_failed", f"Runtime command failed: {args[0]} (exit {result.returncode})", output)
    return result


def _clean_output(value: str, limit: int = 18000) -> str:
    import re
    value = value.replace("\x00", "")
    value = re.sub(r"(?i)(authorization:\s*bearer\s+)[^\s]+", r"\1[REDACTED]", value)
    value = re.sub(r"(?i)(password|token|secret|api[_-]?key)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", value)
    value = re.sub(r"gh[pousr]_[A-Za-z0-9]{20,}", "[REDACTED_GITHUB_TOKEN]", value)
    value = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", value)
    return value[:limit]


def _image_parts(image_ref: str) -> tuple[str, str]:
    if "@sha256:" not in image_ref:
        raise RuntimeCommandError("image_not_immutable", "Deployment requires an image reference pinned by sha256 digest")
    repository, digest = image_ref.rsplit("@", 1)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise RuntimeCommandError("invalid_image_digest", "Image digest is invalid")
    if not repository or any(char.isspace() for char in repository):
        raise RuntimeCommandError("invalid_image_reference", "Image repository reference is invalid")
    return repository, digest


def _image_repository(image_ref: str) -> str:
    value = image_ref.split("@", 1)[0]
    slash = value.rfind("/")
    colon = value.rfind(":")
    if colon > slash:
        value = value[:colon]
    return value


def _compose_document(job: dict[str, Any]) -> dict[str, Any]:
    config = job["runtime_config"]
    service = {
        "image": job["image_ref"],
        "restart": "unless-stopped",
        # Bind previews and standalone Compose deployments to loopback by default;
        # customer ingress is provided by their own reverse proxy/load balancer.
        "ports": [f"127.0.0.1:{config['host_port']}:{config['container_port']}"] ,
        "security_opt": ["no-new-privileges:true"],
        "cap_drop": ["ALL"],
        "read_only": True,
        "user": config.get("run_as_user", "10001:10001"),
        "tmpfs": ["/tmp"],
        "labels": {"com.byoc.managed-by": "byoc-platform"},
    }
    if config.get("environment"):
        service["environment"] = config["environment"]
    # This product-managed Compose file intentionally excludes build contexts,
    # host bind mounts, privileged mode, host namespaces, devices and capabilities.
    return {"services": {config["service_name"]: service}}


def _kubernetes_manifests(job: dict[str, Any]) -> list[dict[str, Any]]:
    config = job["runtime_config"]
    _image_parts(job["image_ref"])
    app = job["application_name"]
    name = config["deployment_name"]
    namespace = config["namespace"]
    port = config["container_port"]
    resources = {
        "requests": {"cpu": config.get("cpu_request", "100m"), "memory": config.get("memory_request", "128Mi")},
        "limits": {"cpu": config.get("cpu_limit", "500m"), "memory": config.get("memory_limit", "512Mi")},
    }
    env = [{"name": key, "value": value} for key, value in sorted(config.get("environment", {}).items())]
    container: dict[str, Any] = {
        "name": app,
        "image": job["image_ref"],
        "imagePullPolicy": "IfNotPresent",
        "ports": [{"name": "http", "containerPort": port, "protocol": "TCP"}],
        "resources": resources,
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "runAsNonRoot": True,
            "runAsUser": 10001,
            "capabilities": {"drop": ["ALL"]},
        },
    }
    if env:
        container["env"] = env
    if config.get("health_path"):
        probe = {
            "httpGet": {"path": config["health_path"], "port": port, "scheme": "HTTP"},
            "initialDelaySeconds": 10, "periodSeconds": 10, "timeoutSeconds": 3,
            "failureThreshold": 6,
        }
        container["readinessProbe"] = dict(probe)
        container["livenessProbe"] = dict(probe)
    pod_spec: dict[str, Any] = {
        "automountServiceAccountToken": False,
        "securityContext": {"seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [container],
    }
    if config.get("image_pull_secret"):
        pod_spec["imagePullSecrets"] = [{"name": config["image_pull_secret"]}]
    deployment = {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": name, "namespace": namespace, "labels": {"app.kubernetes.io/name": app, "app.kubernetes.io/managed-by": "byoc-platform"}},
        "spec": {
            "replicas": config["replicas"],
            "selector": {"matchLabels": {"app.kubernetes.io/name": name}},
            "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxUnavailable": 0, "maxSurge": 1}},
            "template": {"metadata": {"labels": {"app.kubernetes.io/name": name}}, "spec": pod_spec},
        },
    }
    service = {
        "apiVersion": "v1", "kind": "Service",
        "metadata": {"name": config["service_name"], "namespace": namespace, "labels": {"app.kubernetes.io/managed-by": "byoc-platform"}},
        "spec": {
            "type": config["service_type"],
            "selector": {"app.kubernetes.io/name": name},
            "ports": [{"name": "http", "port": port, "targetPort": port, "protocol": "TCP"}],
        },
    }
    # Namespace is deliberately not created here. The customer prepares it and
    # binds the agent's Kubernetes identity to that namespace (least privilege).
    return [deployment, service]


class ComposeAdapter:
    def cleanup(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        doc = _compose_document(job)
        with tempfile.TemporaryDirectory(prefix="byoc-compose-cleanup-") as temp:
            path = Path(temp) / "compose.yaml"
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            # Never remove named volumes: customer data may live outside the preview.
            result = _run([
                "docker", "compose", "--project-name", config["project_name"], "-f", str(path),
                "down", "--remove-orphans", "--timeout", "30",
            ], timeout=90)
        return {"runtime": "docker_compose", "project": config["project_name"], "status": "cleaned"}, _clean_output(result.stdout + "\n" + result.stderr)

    def plan(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        doc = _compose_document(job)
        with tempfile.TemporaryDirectory(prefix="byoc-compose-plan-") as temp:
            path = Path(temp) / "compose.yaml"
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            _run(["docker", "compose", "--project-name", config["project_name"], "-f", str(path), "config", "--quiet"], timeout=60)
            ps = _run(["docker", "compose", "--project-name", config["project_name"], "-f", str(path), "ps", "--format", "json"], timeout=30)
        output = "Validated product-managed Compose manifest.\n" + _clean_output(ps.stdout, 8000)
        summary = {
            "runtime": "docker_compose", "project": config["project_name"],
            "services": [config["service_name"]], "image": job["image_ref"],
            "port_mapping": f"{config['host_port']}:{config['container_port']}",
            "actions": ["pull immutable image", "reconcile Compose project", "wait for containers to reach running state"],
            "security_defaults": ["no-new-privileges", "drop all capabilities", "read-only root filesystem", "tmpfs /tmp"],
        }
        return summary, output

    def apply(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        doc = _compose_document(job)
        with tempfile.TemporaryDirectory(prefix="byoc-compose-apply-") as temp:
            path = Path(temp) / "compose.yaml"
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            _run(["docker", "compose", "--project-name", config["project_name"], "-f", str(path), "pull"], timeout=900)
            up = _run([
                "docker", "compose", "--project-name", config["project_name"], "-f", str(path),
                "up", "-d", "--wait", "--wait-timeout", "180",
            ], timeout=240)
            ps = _run(["docker", "compose", "--project-name", config["project_name"], "-f", str(path), "ps", "--format", "json"], timeout=30)
            health_path = config.get("health_path")
            if health_path:
                import time
                import urllib.error
                import urllib.request
                url = f"http://127.0.0.1:{config['host_port']}{health_path}"
                deadline = time.monotonic() + 120
                last_error = "no response"
                while time.monotonic() < deadline:
                    try:
                        with urllib.request.urlopen(url, timeout=3) as response:
                            if 200 <= response.status < 400:
                                last_error = ""
                                break
                            last_error = f"HTTP {response.status}"
                    except (urllib.error.URLError, TimeoutError) as exc:
                        last_error = str(exc)[:200]
                    time.sleep(3)
                if last_error:
                    raise RuntimeCommandError("compose_health_check_failed", "Application did not pass the configured HTTP health check", last_error)
        output = _clean_output(up.stdout + "\n" + ps.stdout)
        return {"runtime": "docker_compose", "project": config["project_name"], "status": "running", "health_check": bool(config.get("health_path"))}, output

    def reconcile(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        doc = _compose_document(job)
        with tempfile.TemporaryDirectory(prefix="byoc-compose-reconcile-") as temp:
            path = Path(temp) / "compose.yaml"
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
            ids_result = _run([
                "docker", "compose", "--project-name", config["project_name"],
                "-f", str(path), "ps", "-q", config["service_name"],
            ], timeout=30)
            container_ids = [item.strip() for item in ids_result.stdout.splitlines() if item.strip()]
            if not container_ids:
                return {"runtime_state": "absent", "observed_image_ref": None,
                        "observed_image_digest": None, "containers": 0}, "No product-managed Compose container exists."
            inspected = _run(["docker", "inspect", *container_ids], timeout=30)
            import json
            containers = json.loads(inspected.stdout)
        expected_ref = job["image_ref"]
        states = []
        refs = []
        for item in containers:
            state = item.get("State") or {}
            image_ref = str((item.get("Config") or {}).get("Image") or "")
            refs.append(image_ref)
            health = (state.get("Health") or {}).get("Status")
            states.append(state.get("Status") == "running" and (health in {None, "healthy"}))
        exact = bool(refs) and all(ref == expected_ref for ref in refs)
        healthy = bool(states) and all(states)
        observed_ref = refs[0] if refs and all(ref == refs[0] for ref in refs) else None
        digest_match = re.search(r"@(?P<digest>sha256:[0-9a-f]{64})$", observed_ref or "")
        http_health = None
        if config.get("health_path"):
            # Re-run the configured application check after an interrupted apply.
            # Product-managed Compose ports are loopback-only by construction.
            import urllib.error
            import urllib.request
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{int(config['host_port'])}{config['health_path']}", timeout=5
                ) as response:
                    http_health = 200 <= response.status < 400
            except (urllib.error.URLError, TimeoutError, ValueError, OSError):
                http_health = False
            healthy = healthy and http_health
        return {
            "runtime_state": "healthy" if exact and healthy else "degraded",
            "observed_image_ref": observed_ref,
            "observed_image_digest": digest_match.group("digest") if digest_match else None,
            "containers": len(containers), "all_running": healthy,
            "http_health_check": http_health, "exact_image_match": exact,
        }, "Compose containers and configured health endpoint inspected read-only; no runtime mutation was performed."


class KubernetesAdapter:
    def cleanup(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        with tempfile.TemporaryDirectory(prefix="byoc-k8s-cleanup-") as temp:
            path = self._write_manifests(temp, job)
            result = _run([
                "kubectl", "delete", "--namespace", config["namespace"],
                "--ignore-not-found=true", "--wait=true", "--timeout=120s", "-f", path,
            ], timeout=150)
        return {"runtime": "kubernetes", "namespace": config["namespace"], "status": "cleaned"}, _clean_output(result.stdout + "\n" + result.stderr)

    def _write_manifests(self, temp: str, job: dict[str, Any]) -> str:
        path = Path(temp) / "manifests.yaml"
        path.write_text("---\n".join(yaml.safe_dump(item, sort_keys=False) for item in _kubernetes_manifests(job)), encoding="utf-8")
        return str(path)

    def plan(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        with tempfile.TemporaryDirectory(prefix="byoc-k8s-plan-") as temp:
            path = self._write_manifests(temp, job)
            result = subprocess.run(["kubectl", "diff", "--namespace", config["namespace"], "--server-side", "--field-manager=byoc-platform", "-f", path], text=True, capture_output=True, timeout=120, check=False, shell=False)
            # kubectl diff returns 1 when a difference exists; >1 is an error.
            if result.returncode not in (0, 1):
                raise RuntimeCommandError("kubernetes_plan_failed", "kubectl diff failed", _clean_output((result.stdout or "") + "\n" + (result.stderr or "")))
            diff = _clean_output((result.stdout or "") + "\n" + (result.stderr or ""))
        summary = {
            "runtime": "kubernetes", "namespace": config["namespace"],
            "deployment": config["deployment_name"], "service": config["service_name"],
            "replicas": config["replicas"], "image": job["image_ref"],
            "service_type": config["service_type"], "actions": ["server-side diff", "apply Deployment and Service", "wait for rollout"],
            "diff_available": bool(diff.strip()),
        }
        return summary, diff or "No Kubernetes manifest differences detected."

    def apply(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        with tempfile.TemporaryDirectory(prefix="byoc-k8s-apply-") as temp:
            path = self._write_manifests(temp, job)
            applied = _run(["kubectl", "apply", "--namespace", config["namespace"], "--server-side", "--field-manager=byoc-platform", "-f", path], timeout=180)
            rollout = _run(["kubectl", "rollout", "status", f"deployment/{config['deployment_name']}", "-n", config["namespace"], "--timeout=240s"], timeout=270)
        return {"runtime": "kubernetes", "namespace": config["namespace"], "deployment": config["deployment_name"], "status": "rolled_out"}, _clean_output(applied.stdout + "\n" + rollout.stdout)

    def reconcile(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import json
        config = job["runtime_config"]
        result = subprocess.run(
            ["kubectl", "get", "deployment", config["deployment_name"], "--namespace", config["namespace"], "-o", "json"],
            text=True, capture_output=True, timeout=45, check=False, shell=False,
        )
        output = _clean_output((result.stdout or "") + "\n" + (result.stderr or ""), 6000)
        if result.returncode != 0:
            if "notfound" in output.lower() or "not found" in output.lower():
                return {"runtime_state": "absent", "observed_image_ref": None,
                        "observed_image_digest": None, "deployment_found": False}, "Kubernetes Deployment is absent."
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "kubectl_get_failed"}, output
        try:
            body = json.loads(result.stdout)
            spec = body.get("spec") or {}
            status_body = body.get("status") or {}
            containers = ((spec.get("template") or {}).get("spec") or {}).get("containers") or []
            app_container = next((item for item in containers if item.get("name") == job["application_name"]), None)
            observed_ref = str(app_container.get("image")) if app_container else None
            digest_match = re.search(r"@(?P<digest>sha256:[0-9a-f]{64})$", observed_ref or "")
            replicas = int(spec.get("replicas", 1))
            ready = int(status_body.get("readyReplicas", 0) or 0)
            available = int(status_body.get("availableReplicas", 0) or 0)
            observed_generation = int(status_body.get("observedGeneration", 0) or 0)
            generation = int((body.get("metadata") or {}).get("generation", 0) or 0)
            exact = observed_ref == job["image_ref"]
            healthy = exact and ready >= replicas and available >= replicas and observed_generation >= generation
            return {
                "runtime_state": "healthy" if healthy else "degraded",
                "observed_image_ref": observed_ref,
                "observed_image_digest": digest_match.group("digest") if digest_match else None,
                "ready_replicas": ready, "desired_replicas": replicas,
                "available_replicas": available, "generation_observed": observed_generation >= generation,
            }, "Kubernetes Deployment status inspected read-only; no resources were changed."
        except (ValueError, TypeError, AttributeError, StopIteration):
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "invalid_deployment_response"}, "Kubernetes returned an invalid Deployment status document."


class HelmAdapter:
    def cleanup(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        # Exact release name + namespace only. Do not delete the customer's namespace.
        result = subprocess.run(
            ["helm", "list", "--namespace", config["namespace"], "--filter", f"^{re.escape(config['release_name'])}$", "--short"],
            text=True, capture_output=True, timeout=30, check=False, shell=False,
        )
        if result.returncode != 0:
            raise RuntimeCommandError("helm_cleanup_list_failed", "Could not inspect the exact preview release", _clean_output((result.stdout or "") + "\n" + (result.stderr or "")))
        output = (result.stdout or "").strip()
        if output:
            removed = _run(["helm", "uninstall", config["release_name"], "--namespace", config["namespace"], "--wait", "--timeout", "5m", "--no-hooks"], timeout=360)
            output += "\n" + removed.stdout
        return {"runtime": "helm", "release": config["release_name"], "namespace": config["namespace"], "status": "cleaned"}, _clean_output(output or "Preview release was already absent.")

    def _values(self, job: dict[str, Any]) -> dict[str, Any]:
        values = dict(job["runtime_config"].get("values", {}))
        repository, digest = _image_parts(job["image_ref"])
        current = values.setdefault("image", {})
        if not isinstance(current, dict):
            raise RuntimeCommandError("invalid_helm_values", "Helm values.image must be an object")
        current["repository"] = repository
        current["digest"] = digest
        return values

    def _pull_verified_chart(self, config: dict[str, Any], destination: str) -> str:
        _run(["helm", "pull", config["chart_ref"], "--version", config["chart_version"], "--destination", destination], timeout=180)
        archives = list(Path(destination).glob("*.tgz"))
        if len(archives) != 1:
            raise RuntimeCommandError("helm_chart_download_invalid", "Expected exactly one OCI chart archive")
        import hashlib
        actual = hashlib.sha256(archives[0].read_bytes()).hexdigest()
        if actual != config["chart_sha256"]:
            raise RuntimeCommandError("helm_chart_digest_mismatch", "Downloaded Helm chart digest does not match the approved chart SHA-256")
        return str(archives[0])

    def plan(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        values = self._values(job)
        with tempfile.TemporaryDirectory(prefix="byoc-helm-plan-") as temp:
            chart_archive = self._pull_verified_chart(config, temp)
            values_path = Path(temp) / "values.yaml"
            values_path.write_text(yaml.safe_dump(values, sort_keys=False), encoding="utf-8")
            rendered = _run(["helm", "template", config["release_name"], chart_archive,
                             "--namespace", config["namespace"], "--values", str(values_path), "--no-hooks"], timeout=180)
            manifest_path = Path(temp) / "rendered.yaml"
            manifest_path.write_text(rendered.stdout, encoding="utf-8")
            diff = subprocess.run(["kubectl", "diff", "--namespace", config["namespace"], "--server-side", "--field-manager=byoc-platform", "-f", str(manifest_path)],
                                  text=True, capture_output=True, timeout=180, check=False, shell=False)
            if diff.returncode not in (0, 1):
                raise RuntimeCommandError("helm_plan_failed", "Helm render or Kubernetes diff failed", _clean_output((diff.stdout or "") + "\n" + (diff.stderr or "")))
            output = _clean_output((diff.stdout or "") + "\n" + (diff.stderr or ""))
        summary = {
            "runtime": "helm", "release": config["release_name"], "namespace": config["namespace"],
            "chart_ref": config["chart_ref"], "chart_version": config["chart_version"],
            "chart_sha256": config["chart_sha256"], "image": job["image_ref"],
            "actions": ["download and verify OCI chart SHA-256", "render chart", "server-side diff", "atomic Helm upgrade", "wait for release"],
        }
        return summary, output or "No Helm-rendered resource differences detected."

    def apply(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        config = job["runtime_config"]
        values = self._values(job)
        with tempfile.TemporaryDirectory(prefix="byoc-helm-apply-") as temp:
            chart_archive = self._pull_verified_chart(config, temp)
            values_path = Path(temp) / "values.yaml"
            values_path.write_text(yaml.safe_dump(values, sort_keys=False), encoding="utf-8")
            result = _run([
                "helm", "upgrade", "--install", config["release_name"], chart_archive,
                "--namespace", config["namespace"], "--values", str(values_path),
                "--atomic", "--wait", "--timeout", "5m", "--no-hooks",
            ], timeout=360)
        return {"runtime": "helm", "release": config["release_name"], "namespace": config["namespace"], "status": "deployed"}, _clean_output(result.stdout)

    def reconcile(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import json
        config = job["runtime_config"]
        status = subprocess.run(
            ["helm", "status", config["release_name"], "--namespace", config["namespace"], "--output", "json"],
            text=True, capture_output=True, timeout=45, check=False, shell=False,
        )
        status_output = _clean_output((status.stdout or "") + "\n" + (status.stderr or ""), 5000)
        if status.returncode != 0:
            if "not found" in status_output.lower() or "release: not found" in status_output.lower():
                return {"runtime_state": "absent", "observed_image_ref": None,
                        "observed_image_digest": None, "release_found": False}, "Helm release is absent."
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "helm_status_failed"}, status_output

        manifest = subprocess.run(
            ["helm", "get", "manifest", config["release_name"], "--namespace", config["namespace"]],
            text=True, capture_output=True, timeout=60, check=False, shell=False,
        )
        if manifest.returncode != 0:
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "helm_manifest_failed"}, _clean_output(manifest.stderr or "Helm release manifest could not be inspected.")
        try:
            status_body = json.loads(status.stdout)
            info = status_body.get("info") if isinstance(status_body.get("info"), dict) else {}
            release_status = str(info.get("status") or "").lower()
            expected_ref = job["image_ref"]
            _image_parts(expected_ref)
            expected_repository_name = _image_repository(expected_ref)
            rendered_refs: list[str] = []
            for resource in yaml.safe_load_all(manifest.stdout):
                if not isinstance(resource, dict):
                    continue
                kind = str(resource.get("kind") or "")
                spec = resource.get("spec") if isinstance(resource.get("spec"), dict) else {}
                if kind in {"Deployment", "StatefulSet", "DaemonSet", "Job"}:
                    pod_spec = ((spec.get("template") or {}).get("spec") or {})
                elif kind == "CronJob":
                    pod_spec = (((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec") or {}
                else:
                    continue
                if not isinstance(pod_spec, dict):
                    continue
                for container in pod_spec.get("containers") or []:
                    image = str(container.get("image") or "") if isinstance(container, dict) else ""
                    if image and _image_repository(image) == expected_repository_name:
                        rendered_refs.append(image)
            if not rendered_refs:
                return {"runtime_state": "degraded", "observed_image_ref": None,
                        "observed_image_digest": None, "release_status": release_status,
                        "expected_image_in_rendered_workloads": False}, "Helm release has no rendered workload using the approved image repository."

            pods = subprocess.run(
                ["kubectl", "get", "pods", "--namespace", config["namespace"],
                 "--selector", f"app.kubernetes.io/instance={config['release_name']}", "--output", "json"],
                text=True, capture_output=True, timeout=45, check=False, shell=False,
            )
            if pods.returncode != 0:
                return {"runtime_state": "unknown", "observed_image_ref": None,
                        "observed_image_digest": None, "inspection_error": "helm_pod_inspection_failed"}, _clean_output(pods.stderr or "Helm release pods could not be inspected.")
            pod_body = json.loads(pods.stdout)
            items = pod_body.get("items") if isinstance(pod_body.get("items"), list) else []
            matching_pods = []
            observed_refs: list[str] = []
            for pod in items:
                pod_spec = pod.get("spec") if isinstance(pod.get("spec"), dict) else {}
                pod_status = pod.get("status") if isinstance(pod.get("status"), dict) else {}
                candidates = [container for container in (pod_spec.get("containers") or [])
                              if isinstance(container, dict)
                              and _image_repository(str(container.get("image") or "")) == expected_repository_name]
                if not candidates:
                    continue
                statuses = pod_status.get("containerStatuses") if isinstance(pod_status.get("containerStatuses"), list) else []
                ready_by_name = {
                    str(item.get("name") or ""): bool(item.get("ready"))
                    for item in statuses if isinstance(item, dict)
                }
                candidate_refs = [str(container.get("image") or "") for container in candidates]
                pod_ready = (
                    str(pod_status.get("phase") or "") == "Running"
                    and any(condition.get("type") == "Ready" and condition.get("status") == "True"
                            for condition in (pod_status.get("conditions") or []) if isinstance(condition, dict))
                    and all(str(container.get("image") or "") == expected_ref
                            and ready_by_name.get(str(container.get("name") or ""), False)
                            for container in candidates)
                )
                matching_pods.append(pod_ready)
                observed_refs.extend(candidate_refs)
            observed_ref = observed_refs[0] if observed_refs and all(item == observed_refs[0] for item in observed_refs) else None
            digest_match = re.search(r"@(?P<digest>sha256:[0-9a-f]{64})$", observed_ref or "")
            exact = bool(observed_refs) and all(item == expected_ref for item in observed_refs) and all(rendered == expected_ref for rendered in rendered_refs)
            healthy = release_status == "deployed" and exact and bool(matching_pods) and all(matching_pods)
            return {
                "runtime_state": "healthy" if healthy else "degraded",
                "observed_image_ref": observed_ref,
                "observed_image_digest": digest_match.group("digest") if digest_match else None,
                "release_status": release_status, "exact_image_match": exact,
                "rendered_workload_count": len(rendered_refs), "ready_application_pod_count": sum(matching_pods),
                "application_pods_found": len(matching_pods),
            }, "Helm release manifest and live release-labeled application pods inspected read-only."
        except (ValueError, TypeError, AttributeError, yaml.YAMLError):
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "invalid_helm_response"}, "Helm returned an invalid status, manifest, or pod document."



class RuntimeExecutor:
    def __init__(self):
        self.adapters = {
            "docker_compose": ComposeAdapter(),
            "kubernetes": KubernetesAdapter(),
            "helm": HelmAdapter(),
        }

    def cleanup(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        adapter = self.adapters.get(job["runtime_type"])
        if adapter is None:
            raise RuntimeCommandError("unsupported_runtime", "Runtime is not supported by this agent")
        return adapter.cleanup(job)

    def plan(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        adapter = self.adapters.get(job["runtime_type"])
        if adapter is None:
            raise RuntimeCommandError("unsupported_runtime", "Runtime is not supported by this agent")
        return adapter.plan(job)

    def apply(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        adapter = self.adapters.get(job["runtime_type"])
        if adapter is None:
            raise RuntimeCommandError("unsupported_runtime", "Runtime is not supported by this agent")
        return adapter.apply(job)

    def reconcile(self, job: dict[str, Any]) -> tuple[dict[str, Any], str]:
        adapter = self.adapters.get(job["runtime_type"])
        if adapter is None:
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": "unsupported_runtime"}, "Runtime is not supported by this agent."
        try:
            return adapter.reconcile(job)
        except RuntimeCommandError as exc:
            return {"runtime_state": "unknown", "observed_image_ref": None,
                    "observed_image_digest": None, "inspection_error": exc.code}, _clean_output(exc.output, 2000)
