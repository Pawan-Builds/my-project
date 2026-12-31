from __future__ import annotations

import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


RuntimeType = Literal["docker_compose", "kubernetes", "helm"]


class TargetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    runtime_type: RuntimeType
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Target name is required")
        return value


class AgentEnroll(BaseModel):
    target_id: str = Field(min_length=4, max_length=64)
    enrollment_token: str = Field(min_length=32, max_length=256)
    agent_version: str = Field(default="0.1.0", max_length=64)
    capabilities: list[str] = Field(default_factory=list, max_length=32)


class DeploymentCreate(BaseModel):
    target_id: str = Field(min_length=4, max_length=64)
    pipeline_run_id: str = Field(min_length=4, max_length=64)
    application_name: str = Field(min_length=2, max_length=120)
    runtime_config: dict[str, Any] = Field(default_factory=dict)
    is_preview: bool = False
    preview_ttl_hours: int = Field(default=24, ge=1, le=168)

    @field_validator("application_name")
    @classmethod
    def clean_app_name(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?", value):
            raise ValueError("Application name must be a DNS-compatible name")
        return value


class PlanResult(BaseModel):
    succeeded: bool
    summary: dict[str, Any] = Field(default_factory=dict)
    output: str = Field(default="", max_length=50000)
    failure_code: str | None = Field(default=None, max_length=64)


class DeployResult(BaseModel):
    succeeded: bool
    summary: dict[str, Any] = Field(default_factory=dict)
    output: str = Field(default="", max_length=50000)
    failure_code: str | None = Field(default=None, max_length=64)


class ReconciliationResult(BaseModel):
    runtime_state: Literal["healthy", "degraded", "absent", "unknown"]
    observed_image_ref: str | None = Field(default=None, max_length=1200)
    observed_image_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    summary: dict[str, Any] = Field(default_factory=dict)

    @field_validator("summary")
    @classmethod
    def bound_summary(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(__import__("json").dumps(value, default=str)) > 8000:
            raise ValueError("Reconciliation summary exceeds the allowed size")
        return value


class ApprovalInput(BaseModel):
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class PreviewCloseInput(BaseModel):
    delivery_id: str = Field(min_length=1, max_length=128)
    organization_id: str = Field(min_length=3, max_length=128)
    repository_id: str = Field(min_length=1, max_length=32)
    pull_request_number: int = Field(ge=1)


class HeartbeatInput(BaseModel):
    agent_version: str = Field(max_length=64)
    capabilities: list[str] = Field(default_factory=list, max_length=32)


class RuntimeConfigValidator:
    """Deterministic allow-list validation for runtime-specific desired state."""

    @staticmethod
    def validate(runtime_type: str, config: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(config, dict):
            raise ValueError("runtime_config must be an object")
        if runtime_type == "docker_compose":
            allowed = {"project_name", "service_name", "container_port", "host_port", "environment", "health_path", "run_as_user"}
            if set(config) - allowed:
                raise ValueError("Unsupported Docker Compose configuration fields")
            project = str(config.get("project_name", "byoc-app")).lower()
            service = str(config.get("service_name", "app")).lower()
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", project):
                raise ValueError("Invalid Compose project_name")
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", service):
                raise ValueError("Invalid Compose service_name")
            container_port = int(config.get("container_port", 3000))
            host_port = int(config.get("host_port", 8080))
            if not 1 <= container_port <= 65535 or not 1 <= host_port <= 65535:
                raise ValueError("Container and host ports must be between 1 and 65535")
            environment = config.get("environment", {})
            if not isinstance(environment, dict) or len(environment) > 32:
                raise ValueError("environment must be an object with at most 32 entries")
            safe_environment: dict[str, str] = {}
            for key, value in environment.items():
                key = str(key)
                if not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", key):
                    raise ValueError("Invalid environment variable name")
                if re.search(r"SECRET|PASSWORD|TOKEN|PRIVATE|API[_-]?KEY|CREDENTIAL|AUTH|BEARER|JWT|COOKIE|SESSION|ACCESS_KEY|CONNECTION_STRING|DATABASE_URL|DB_URL|CERT|GCP_|GOOGLE_|AWS_|AZURE_", key, re.I):
                    raise ValueError("Sensitive environment values must be injected through a target-side secret reference")
                if not isinstance(value, (str, int, float, bool)):
                    raise ValueError("Environment values must be scalar")
                safe_environment[key] = str(value)
            health_path = config.get("health_path")
            if health_path is not None and (not isinstance(health_path, str) or not re.fullmatch(r"/[A-Za-z0-9/_\-?&=.]{0,250}", health_path)):
                raise ValueError("health_path must be a safe absolute HTTP path")
            run_as_user = str(config.get("run_as_user", "10001:10001"))
            if not re.fullmatch(r"[1-9][0-9]{0,9}:[1-9][0-9]{0,9}", run_as_user):
                raise ValueError("run_as_user must be a non-root UID:GID pair")
            return {"project_name": project, "service_name": service, "container_port": container_port,
                    "host_port": host_port, "environment": safe_environment, "health_path": health_path,
                    "run_as_user": run_as_user}

        if runtime_type == "kubernetes":
            allowed = {"namespace", "deployment_name", "service_name", "replicas", "container_port", "service_type", "cpu_request", "cpu_limit", "memory_request", "memory_limit", "environment", "image_pull_secret", "health_path"}
            if set(config) - allowed:
                raise ValueError("Unsupported Kubernetes configuration fields")
            namespace = str(config.get("namespace", "default"))
            deployment = str(config.get("deployment_name", "app")).lower()
            service = str(config.get("service_name", deployment)).lower()
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,61}[a-z0-9])?", namespace):
                raise ValueError("Invalid Kubernetes namespace")
            for name in (deployment, service):
                if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", name):
                    raise ValueError("Invalid Kubernetes resource name")
            replicas = int(config.get("replicas", 2))
            port = int(config.get("container_port", 3000))
            if not 1 <= replicas <= 50 or not 1 <= port <= 65535:
                raise ValueError("replicas must be 1..50 and container_port must be 1..65535")
            service_type = str(config.get("service_type", "ClusterIP"))
            if service_type not in {"ClusterIP", "LoadBalancer"}:
                raise ValueError("Only ClusterIP and LoadBalancer services are supported")
            environment = config.get("environment", {})
            if not isinstance(environment, dict) or len(environment) > 32:
                raise ValueError("environment must be an object with at most 32 entries")
            safe_environment: dict[str, str] = {}
            for key, value in environment.items():
                key = str(key)
                if not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", key) or re.search(r"SECRET|PASSWORD|TOKEN|PRIVATE|API[_-]?KEY|CREDENTIAL|AUTH|BEARER|JWT|COOKIE|SESSION|ACCESS_KEY|CONNECTION_STRING|DATABASE_URL|DB_URL|CERT|GCP_|GOOGLE_|AWS_|AZURE_", key, re.I):
                    raise ValueError("Invalid or sensitive environment variable name; use target-side secret references")
                if not isinstance(value, (str, int, float, bool)):
                    raise ValueError("Environment values must be scalar")
                safe_environment[key] = str(value)
            result = {"namespace": namespace, "deployment_name": deployment, "service_name": service,
                      "replicas": replicas, "container_port": port, "service_type": service_type,
                      "environment": safe_environment}
            for field in ("cpu_request", "cpu_limit", "memory_request", "memory_limit", "image_pull_secret"):
                if config.get(field) is not None:
                    value = str(config[field]).strip()
                    if not value or len(value) > 64:
                        raise ValueError(f"Invalid {field}")
                    result[field] = value
            health_path = config.get("health_path")
            if health_path is not None:
                if not isinstance(health_path, str) or not re.fullmatch(r"/[A-Za-z0-9/_\-?&=.]{0,250}", health_path):
                    raise ValueError("health_path must be a safe absolute HTTP path")
                result["health_path"] = health_path
            return result

        if runtime_type == "helm":
            allowed = {"namespace", "release_name", "chart_ref", "chart_version", "chart_sha256", "values"}
            if set(config) - allowed:
                raise ValueError("Unsupported Helm configuration fields")
            namespace = str(config.get("namespace", "default"))
            release = str(config.get("release_name", "app")).lower()
            chart_ref = str(config.get("chart_ref", ""))
            chart_version = str(config.get("chart_version", ""))
            chart_sha256 = str(config.get("chart_sha256", "")).lower()
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,61}[a-z0-9])?", namespace):
                raise ValueError("Invalid Kubernetes namespace")
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", release):
                raise ValueError("Invalid Helm release_name")
            if not chart_ref.startswith("oci://") or len(chart_ref) > 500 or any(c in chart_ref for c in " \t\n;|&$`"):
                raise ValueError("Helm charts must use an OCI registry reference")
            if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", chart_version):
                raise ValueError("Helm chart_version must be an exact semantic version")
            if not re.fullmatch(r"[0-9a-f]{64}", chart_sha256):
                raise ValueError("Helm chart_sha256 must be the SHA-256 digest of the approved chart archive")
            values = config.get("values", {})
            if not isinstance(values, dict) or len(str(values)) > 20000:
                raise ValueError("Helm values must be a JSON object no larger than 20 KB")
            def reject_sensitive_keys(value):
                if isinstance(value, dict):
                    for key, child in value.items():
                        if re.search(r"SECRET|PASSWORD|TOKEN|PRIVATE|API_KEY|CREDENTIAL", str(key), re.I):
                            raise ValueError("Helm values must not contain secret material; reference secrets in the target runtime instead")
                        reject_sensitive_keys(child)
                elif isinstance(value, list):
                    for child in value:
                        reject_sensitive_keys(child)
            reject_sensitive_keys(values)
            return {"namespace": namespace, "release_name": release, "chart_ref": chart_ref,
                    "chart_version": chart_version, "chart_sha256": chart_sha256, "values": values}

        raise ValueError("Unsupported runtime type")
