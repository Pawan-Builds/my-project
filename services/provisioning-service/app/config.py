from __future__ import annotations

import os
import re
from dataclasses import dataclass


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

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./provisioning-local.db"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            organization_service_url=os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/"),
            github_integration_url=os.getenv("GITHUB_INTEGRATION_URL", "http://github-integration-service:8000").rstrip("/"),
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
        )

    def validate(self, component: str = "api") -> None:
        if component not in {"api", "worker"}:
            raise ValueError("component must be api or worker")
        if not self.internal_service_key:
            raise RuntimeError("INTERNAL_SERVICE_KEY is required")
        if self.worker_lease_seconds <= (4 * self.worker_timeout_seconds + 60):
            raise RuntimeError("PROVISIONING_WORKER_LEASE_SECONDS must exceed four Terraform command timeouts plus a 60-second safety margin")
        if not self.external_id_secret:
            raise RuntimeError("PROVISIONING_EXTERNAL_ID_SECRET is required")
        if self.app_env == "production":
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
