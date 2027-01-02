from __future__ import annotations

import os
import re
import sys
from decimal import Decimal
from pathlib import PurePosixPath
from dataclasses import dataclass


def _cpu_millicores(value: str, name: str) -> int:
    raw = str(value).strip()
    if re.fullmatch(r"\d+m", raw):
        amount = int(raw[:-1])
    elif re.fullmatch(r"\d+(?:\.\d+)?", raw):
        amount = int(Decimal(raw) * 1000)
    else:
        raise RuntimeError(f"{name} must be a positive Kubernetes CPU quantity (cores or millicores)")
    if amount <= 0:
        raise RuntimeError(f"{name} must be greater than zero")
    return amount


def _memory_bytes(value: str, name: str) -> int:
    match = re.fullmatch(r"(\d+)(Ki|Mi|Gi|Ti|K|M|G|T)?", str(value).strip())
    if not match:
        raise RuntimeError(f"{name} must be a positive integer Kubernetes memory quantity")
    amount = int(match.group(1))
    suffix = match.group(2) or ""
    multipliers = {
        "": 1, "K": 1000, "M": 1000**2, "G": 1000**3, "T": 1000**4,
        "Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4,
    }
    total = amount * multipliers[suffix]
    if total <= 0:
        raise RuntimeError(f"{name} must be greater than zero")
    return total


@dataclass(frozen=True)
class Settings:
    database_url: str
    internal_service_key: str
    organization_service_url: str
    entitlements_url: str
    github_integration_url: str
    app_env: str
    external_id_secret: str
    plan_encryption_key: str
    kms_key_id: str
    platform_principal_arn: str
    terraform_bin: str
    terraform_work_root: str
    worker_poll_seconds: float
    worker_lease_seconds: int
    worker_timeout_seconds: int
    plan_ttl_seconds: int
    max_attempts: int
    azure_client_id: str = ""
    azure_managing_tenant_id: str = ""
    azure_federated_token_file: str = ""
    azure_state_federated_token_file: str = ""
    azure_enabled: bool = False
    azure_auth_mode: str = "workload_identity"
    gcp_enabled: bool = False
    gcp_auth_mode: str = "workload_identity"
    gcp_credentials_file: str = ""
    terraform_cpu_limit_seconds: int = 900
    terraform_file_limit_mb: int = 256
    terraform_nofile_limit: int = 256
    terraform_nproc_limit: int = 64
    terraform_max_output_bytes: int = 4 * 1024 * 1024
    execution_backend: str = "local"
    execution_namespace: str = "byoc-execution"
    execution_runtime_class: str = ""
    execution_image: str = ""
    execution_workspace_pvc: str = ""
    execution_workspace_mount_path: str = "/var/lib/byoc-execution"
    execution_service_account: str = "byoc-execution-job"
    execution_job_ttl_seconds: int = 300
    execution_poll_seconds: float = 1.0
    execution_cpu_request: str = "500m"
    execution_cpu_limit: str = "2"
    execution_memory_request: str = "512Mi"
    execution_memory_limit: str = "2Gi"
    execution_secret_ttl_seconds: int = 2400
    execution_egress_policy: str = "deny_all"
    execution_secret_encryption_confirmed: bool = False
    execution_workspace_encryption_confirmed: bool = False
    execution_secret_audit_redaction_confirmed: bool = False
    execution_workspace_retention_seconds: int = 21600
    execution_credential_roots: tuple[str, ...] = ("/run/secrets/azure", "/run/gcp")
    kubernetes_api_url: str = ""
    kubernetes_token_file: str = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    kubernetes_ca_file: str = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
    finops_api_url: str = "http://architecture-advisor-service:8000"
    finops_preflight_required: bool = True
    block_over_budget_changes: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./provisioning-local.db"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            organization_service_url=os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/"),
            github_integration_url=os.getenv("GITHUB_INTEGRATION_URL", "http://github-integration-service:8000").rstrip("/"),
            finops_api_url=os.getenv("ARCHITECTURE_ADVISOR_URL", "http://architecture-advisor-service:8000").rstrip("/"),
            finops_preflight_required=os.getenv("PROVISIONING_FINOPS_PREFLIGHT_REQUIRED", "true").strip().lower() in {"1", "true", "yes", "on"},
            block_over_budget_changes=os.getenv("PROVISIONING_BLOCK_OVER_BUDGET", "true").strip().lower() in {"1", "true", "yes", "on"},
            app_env=os.getenv("APP_ENV", "development").strip().lower(),
            external_id_secret=os.getenv("PROVISIONING_EXTERNAL_ID_SECRET", ""),
            plan_encryption_key=os.getenv("PROVISIONING_PLAN_ENCRYPTION_KEY", ""),
            kms_key_id=os.getenv("PROVISIONING_KMS_KEY_ID", "").strip(),
            platform_principal_arn=os.getenv("PROVISIONING_PLATFORM_PRINCIPAL_ARN", "").strip(),
            terraform_bin=os.getenv("TERRAFORM_BIN", "terraform"),
            terraform_work_root=os.getenv("PROVISIONING_WORK_ROOT", "/tmp/byoc-terraform"),
            worker_poll_seconds=max(0.5, float(os.getenv("PROVISIONING_WORKER_POLL_SECONDS", "3"))),
            worker_lease_seconds=max(600, int(os.getenv("PROVISIONING_WORKER_LEASE_SECONDS", "3000"))),
            worker_timeout_seconds=max(60, min(1800, int(os.getenv("PROVISIONING_WORKER_TIMEOUT_SECONDS", "600")))),
            plan_ttl_seconds=max(300, min(3600, int(os.getenv("PROVISIONING_PLAN_TTL_SECONDS", "1800")))),
            max_attempts=max(1, min(5, int(os.getenv("PROVISIONING_MAX_ATTEMPTS", "2")))),
            azure_client_id=os.getenv("AZURE_CLIENT_ID", "").strip(),
            azure_managing_tenant_id=os.getenv("AZURE_TENANT_ID", "").strip(),
            azure_federated_token_file=os.getenv("AZURE_FEDERATED_TOKEN_FILE", "").strip(),
            azure_state_federated_token_file=(os.getenv("AZURE_STATE_FEDERATED_TOKEN_FILE", "") or os.getenv("AZURE_FEDERATED_TOKEN_FILE", "")).strip(),
            azure_enabled=os.getenv("PROVISIONING_AZURE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"},
            azure_auth_mode=os.getenv("AZURE_AUTH_MODE", "workload_identity").strip().lower(),
            gcp_enabled=os.getenv("PROVISIONING_GCP_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"},
            gcp_auth_mode=os.getenv("GCP_AUTH_MODE", "workload_identity").strip().lower(),
            gcp_credentials_file=os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip(),
            terraform_cpu_limit_seconds=int(os.getenv("PROVISIONING_TERRAFORM_CPU_LIMIT_SECONDS", "900")),
            terraform_file_limit_mb=int(os.getenv("PROVISIONING_TERRAFORM_FILE_LIMIT_MB", "256")),
            terraform_nofile_limit=int(os.getenv("PROVISIONING_TERRAFORM_NOFILE_LIMIT", "256")),
            terraform_nproc_limit=int(os.getenv("PROVISIONING_TERRAFORM_NPROC_LIMIT", "64")),
            terraform_max_output_bytes=int(os.getenv("PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES", str(4 * 1024 * 1024))),
            execution_backend=os.getenv("PROVISIONING_EXECUTION_BACKEND", "local").strip().lower(),
            execution_namespace=os.getenv("PROVISIONING_EXECUTION_NAMESPACE", "byoc-execution").strip().lower(),
            execution_runtime_class=os.getenv("PROVISIONING_EXECUTION_RUNTIME_CLASS", "").strip().lower(),
            execution_image=os.getenv("PROVISIONING_EXECUTION_IMAGE", "").strip(),
            execution_workspace_pvc=os.getenv("PROVISIONING_EXECUTION_WORKSPACE_PVC", "").strip().lower(),
            execution_workspace_mount_path=os.getenv("PROVISIONING_EXECUTION_WORKSPACE_MOUNT_PATH", "/var/lib/byoc-execution").strip(),
            execution_service_account=os.getenv("PROVISIONING_EXECUTION_SERVICE_ACCOUNT", "byoc-execution-job").strip().lower(),
            execution_job_ttl_seconds=int(os.getenv("PROVISIONING_EXECUTION_JOB_TTL_SECONDS", "300")),
            execution_poll_seconds=max(0.1, float(os.getenv("PROVISIONING_EXECUTION_POLL_SECONDS", "1"))),
            execution_cpu_request=os.getenv("PROVISIONING_EXECUTION_CPU_REQUEST", "500m").strip(),
            execution_cpu_limit=os.getenv("PROVISIONING_EXECUTION_CPU_LIMIT", "2").strip(),
            execution_memory_request=os.getenv("PROVISIONING_EXECUTION_MEMORY_REQUEST", "512Mi").strip(),
            execution_memory_limit=os.getenv("PROVISIONING_EXECUTION_MEMORY_LIMIT", "2Gi").strip(),
            execution_secret_ttl_seconds=int(os.getenv("PROVISIONING_EXECUTION_SECRET_TTL_SECONDS", "2400")),
            execution_egress_policy=os.getenv("PROVISIONING_EXECUTION_EGRESS_POLICY", "deny_all").strip().lower(),
            execution_secret_encryption_confirmed=os.getenv("PROVISIONING_EXECUTION_SECRET_ENCRYPTION_CONFIRMED", "false").strip().lower() in {"1", "true", "yes", "on"},
            execution_workspace_encryption_confirmed=os.getenv("PROVISIONING_EXECUTION_WORKSPACE_ENCRYPTION_CONFIRMED", "false").strip().lower() in {"1", "true", "yes", "on"},
            execution_secret_audit_redaction_confirmed=os.getenv("PROVISIONING_EXECUTION_SECRET_AUDIT_REDACTION_CONFIRMED", "false").strip().lower() in {"1", "true", "yes", "on"},
            execution_workspace_retention_seconds=int(os.getenv("PROVISIONING_EXECUTION_WORKSPACE_RETENTION_SECONDS", "21600")),
            execution_credential_roots=tuple(
                item.strip() for item in os.getenv("PROVISIONING_EXECUTION_CREDENTIAL_ROOTS", "/run/secrets/azure,/run/gcp").split(",") if item.strip()
            ),
            kubernetes_api_url=os.getenv("KUBERNETES_API_URL", "").strip(),
            kubernetes_token_file=os.getenv("KUBERNETES_TOKEN_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/token").strip(),
            kubernetes_ca_file=os.getenv("KUBERNETES_CA_FILE", "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt").strip(),
        )

    def validate(self, component: str = "api") -> None:
        if component not in {"api", "worker"}:
            raise ValueError("component must be api or worker")
        if not self.internal_service_key:
            raise RuntimeError("INTERNAL_SERVICE_KEY is required")
        if self.worker_lease_seconds <= (4 * self.worker_timeout_seconds + 60):
            raise RuntimeError("PROVISIONING_WORKER_LEASE_SECONDS must exceed four Terraform command timeouts plus a 60-second safety margin")
        if not (30 <= self.terraform_cpu_limit_seconds <= 1800):
            raise RuntimeError("PROVISIONING_TERRAFORM_CPU_LIMIT_SECONDS must be between 30 and 1800")
        if not (16 <= self.terraform_file_limit_mb <= 512):
            raise RuntimeError("PROVISIONING_TERRAFORM_FILE_LIMIT_MB must be between 16 and 512")
        if not (64 <= self.terraform_nofile_limit <= 1024):
            raise RuntimeError("PROVISIONING_TERRAFORM_NOFILE_LIMIT must be between 64 and 1024")
        if not (16 <= self.terraform_nproc_limit <= 128):
            raise RuntimeError("PROVISIONING_TERRAFORM_NPROC_LIMIT must be between 16 and 128")
        if not (64 * 1024 <= self.terraform_max_output_bytes <= 16 * 1024 * 1024):
            raise RuntimeError("PROVISIONING_TERRAFORM_MAX_OUTPUT_BYTES must be between 65536 and 16777216")
        if not self.external_id_secret:
            raise RuntimeError("PROVISIONING_EXTERNAL_ID_SECRET is required")
        if self.app_env == "production":
            if not sys.platform.startswith("linux"):
                raise RuntimeError("Production Terraform execution requires Linux process controls")
            for name, value in (
                ("INTERNAL_SERVICE_KEY", self.internal_service_key),
                ("PROVISIONING_EXTERNAL_ID_SECRET", self.external_id_secret),
            ):
                if len(value) < 32 or "change-me" in value.lower() or "local-only" in value.lower():
                    raise RuntimeError(f"Production {name} must be a unique random value of at least 32 characters")
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("Production provisioning service requires PostgreSQL")
            if not self.kms_key_id:
                raise RuntimeError("Production provisioning requires PROVISIONING_KMS_KEY_ID; local Fernet encryption is development-only")
            if not self.platform_principal_arn or not re.fullmatch(r"arn:(aws|aws-us-gov|aws-cn):iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}", self.platform_principal_arn):
                raise RuntimeError("Production requires a valid dedicated PROVISIONING_PLATFORM_PRINCIPAL_ARN")
        elif not self.plan_encryption_key:
            raise RuntimeError("PROVISIONING_PLAN_ENCRYPTION_KEY is required outside production")
        if self.execution_backend not in {"local", "kubernetes"}:
            raise RuntimeError("PROVISIONING_EXECUTION_BACKEND must be local or kubernetes")
        if self.execution_backend == "kubernetes":
            dns_label = r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?"
            for name, value in (
                ("PROVISIONING_EXECUTION_NAMESPACE", self.execution_namespace),
                ("PROVISIONING_EXECUTION_RUNTIME_CLASS", self.execution_runtime_class),
                ("PROVISIONING_EXECUTION_WORKSPACE_PVC", self.execution_workspace_pvc),
                ("PROVISIONING_EXECUTION_SERVICE_ACCOUNT", self.execution_service_account),
            ):
                if not value or len(value) > 63 or not re.fullmatch(dns_label, value):
                    raise RuntimeError(f"{name} must be a valid Kubernetes DNS label")
            if self.execution_namespace in {"default", "kube-system", "kube-public"}:
                raise RuntimeError("Terraform execution requires a dedicated non-system Kubernetes namespace")
            if self.terraform_work_root != self.execution_workspace_mount_path or not self.terraform_work_root.startswith("/"):
                raise RuntimeError("PROVISIONING_WORK_ROOT must exactly match the shared Kubernetes execution PVC mount path")
            if (not self.execution_workspace_mount_path.startswith("/")
                    or os.path.normpath(self.execution_workspace_mount_path) != self.execution_workspace_mount_path
                    or self.execution_workspace_mount_path == "/"
                    or any(part in {".", ".."} for part in PurePosixPath(self.execution_workspace_mount_path).parts)):
                raise RuntimeError("PROVISIONING_EXECUTION_WORKSPACE_MOUNT_PATH must be a clean, dedicated absolute path")
            if _cpu_millicores(self.execution_cpu_request, "PROVISIONING_EXECUTION_CPU_REQUEST") > _cpu_millicores(self.execution_cpu_limit, "PROVISIONING_EXECUTION_CPU_LIMIT"):
                raise RuntimeError("PROVISIONING_EXECUTION_CPU_REQUEST must not exceed PROVISIONING_EXECUTION_CPU_LIMIT")
            if _memory_bytes(self.execution_memory_request, "PROVISIONING_EXECUTION_MEMORY_REQUEST") > _memory_bytes(self.execution_memory_limit, "PROVISIONING_EXECUTION_MEMORY_LIMIT"):
                raise RuntimeError("PROVISIONING_EXECUTION_MEMORY_REQUEST must not exceed PROVISIONING_EXECUTION_MEMORY_LIMIT")
            if not re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", self.execution_image):
                raise RuntimeError("PROVISIONING_EXECUTION_IMAGE must be pinned by a complete immutable sha256 digest")
            if not (60 <= self.execution_job_ttl_seconds <= 3600):
                raise RuntimeError("PROVISIONING_EXECUTION_JOB_TTL_SECONDS must be between 60 and 3600")
            if not (300 <= self.execution_secret_ttl_seconds <= 7200):
                raise RuntimeError("PROVISIONING_EXECUTION_SECRET_TTL_SECONDS must be between 300 and 7200")
            if not (7200 <= self.execution_workspace_retention_seconds <= 604800):
                raise RuntimeError("PROVISIONING_EXECUTION_WORKSPACE_RETENTION_SECONDS must be between 7200 and 604800")
            if self.execution_workspace_retention_seconds < (4 * self.worker_timeout_seconds + 60):
                raise RuntimeError("Execution workspace retention must exceed four Terraform command timeouts plus a 60-second margin")
            if self.execution_secret_ttl_seconds < self.worker_timeout_seconds + 60:
                raise RuntimeError("Credential Secret TTL must exceed the maximum Terraform command timeout by at least 60 seconds")
            if not self.execution_credential_roots:
                raise RuntimeError("PROVISIONING_EXECUTION_CREDENTIAL_ROOTS must not be empty")
        if self.execution_egress_policy not in {"deny_all", "cilium_fqdn"}:
            raise RuntimeError("PROVISIONING_EXECUTION_EGRESS_POLICY must be deny_all or cilium_fqdn")
        if self.gcp_auth_mode not in {"workload_identity", "adc"}:
            raise RuntimeError("GCP_AUTH_MODE must be workload_identity or adc")
        if self.app_env == "production" and self.gcp_auth_mode != "workload_identity":
            raise RuntimeError("Production GCP provisioning requires workload identity federation; ADC user credentials are development-only")
        if self.gcp_enabled:
            if not self.gcp_credentials_file:
                raise RuntimeError("GCP provisioning requires GOOGLE_APPLICATION_CREDENTIALS")
            if self.gcp_auth_mode == "workload_identity" and self.app_env == "production" and not self.gcp_credentials_file.startswith("/run/"):
                raise RuntimeError("Production GCP Workload Identity credential configuration must be mounted into the worker from a managed secret/config volume")
            if component == "worker":
                from pathlib import Path
                import json
                credential_path = Path(self.gcp_credentials_file)
                if not credential_path.is_file() or not os.access(credential_path, os.R_OK):
                    raise RuntimeError("GCP provisioning requires a readable GOOGLE_APPLICATION_CREDENTIALS file in the worker")
                try:
                    credential_info = json.loads(credential_path.read_text(encoding="utf-8"))
                except Exception as exc:
                    raise RuntimeError("GOOGLE_APPLICATION_CREDENTIALS must be a valid Google ADC credential configuration JSON file") from exc
                credential_type = credential_info.get("type")
                if credential_type == "service_account":
                    raise RuntimeError("GCP service-account private-key JSON files are not accepted; use Workload Identity Federation")
                if self.gcp_auth_mode == "workload_identity" and credential_type != "external_account":
                    raise RuntimeError("GCP workload identity requires an external_account credential configuration")
                if self.gcp_auth_mode == "adc" and self.app_env not in {"development", "test"}:
                    raise RuntimeError("GCP ADC user credentials are restricted to local development and tests")
        if self.azure_auth_mode not in {"workload_identity", "azure_cli"}:
            raise RuntimeError("AZURE_AUTH_MODE must be workload_identity or azure_cli")
        if self.app_env == "production" and self.azure_auth_mode != "workload_identity":
            raise RuntimeError("Production Azure provisioning requires workload identity; Azure CLI authentication is development-only")
        if self.azure_enabled:
            if not self.azure_managing_tenant_id:
                raise RuntimeError("Azure provisioning requires AZURE_TENANT_ID (the BYOC managing tenant)")
            if self.azure_auth_mode == "workload_identity":
                if not self.azure_client_id or not self.azure_federated_token_file:
                    raise RuntimeError("Azure workload identity requires AZURE_CLIENT_ID and AZURE_FEDERATED_TOKEN_FILE")
                if not self.azure_state_federated_token_file:
                    raise RuntimeError("Azure workload identity requires AZURE_STATE_FEDERATED_TOKEN_FILE (it may reference the same projected token file)")
                if component == "worker":
                    from pathlib import Path
                    for token_path in (self.azure_federated_token_file, self.azure_state_federated_token_file):
                        if not Path(token_path).is_file() or not os.access(token_path, os.R_OK):
                            raise RuntimeError("Azure workload identity token files must be mounted read-only and readable by the provisioning worker")
            elif self.app_env not in {"development", "test"}:
                raise RuntimeError("Azure CLI authentication is restricted to local development and tests")
        # Evaluate the isolated-execution production gates only after the existing
        # provider-authentication checks, so their actionable errors remain stable.
        if self.app_env == "production" and component == "worker":
            if self.execution_backend != "kubernetes":
                raise RuntimeError("Production provisioning workers must use the isolated Kubernetes execution backend; local subprocess execution is development-only")
            if self.execution_egress_policy != "cilium_fqdn":
                raise RuntimeError("Production isolated Terraform execution requires PROVISIONING_EXECUTION_EGRESS_POLICY=cilium_fqdn")
            if not self.execution_secret_encryption_confirmed:
                raise RuntimeError("Production requires verified Kubernetes API Secret encryption at rest with a KMS-backed provider; set PROVISIONING_EXECUTION_SECRET_ENCRYPTION_CONFIRMED=true only after verifying the cluster")
            if not self.execution_workspace_encryption_confirmed:
                raise RuntimeError("Production requires verified encryption at rest for the isolated Terraform workspace PVC")
            if not self.execution_secret_audit_redaction_confirmed:
                raise RuntimeError("Production requires a Kubernetes audit policy that excludes Secret request/response bodies")
