from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    internal_service_key: str
    github_integration_url: str
    organization_service_url: str
    entitlements_url: str
    executor: str
    app_env: str
    buildkit_addr: str
    buildkit_ca: str
    buildkit_cert: str
    buildkit_key: str
    trivy_bin: str
    workspace_root: str
    worker_poll_seconds: float
    worker_lease_seconds: int
    archive_max_bytes: int
    archive_max_files: int
    archive_max_expanded_bytes: int
    secret_encryption_key: str
    aws_kms_key_id: str
    aws_region: str
    log_retention_days: int
    component: str
    deployment_service_url: str = "http://deployment-service:8000"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./pipeline-local.db"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            github_integration_url=os.getenv(
                "GITHUB_INTEGRATION_URL", "http://github-integration-service:8000"
            ).rstrip("/"),
            deployment_service_url=os.getenv("DEPLOYMENT_SERVICE_URL", "http://deployment-service:8000").rstrip("/"),
            organization_service_url=os.getenv(
                "ORGANIZATION_SERVICE_URL", "http://organization-service:8000"
            ).rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/"),
            executor=os.getenv("PIPELINE_EXECUTOR", "mock").strip().lower(),
            app_env=os.getenv("APP_ENV", "development").strip().lower(),
            buildkit_addr=os.getenv("BUILDKIT_ADDR", ""),
            buildkit_ca=os.getenv("BUILDKIT_CA_CERT", ""),
            buildkit_cert=os.getenv("BUILDKIT_CLIENT_CERT", ""),
            buildkit_key=os.getenv("BUILDKIT_CLIENT_KEY", ""),
            trivy_bin=os.getenv("TRIVY_BIN", "trivy"),
            workspace_root=os.getenv("PIPELINE_WORKSPACE_ROOT", "/tmp/byoc-builds"),
            worker_poll_seconds=max(0.5, float(os.getenv("PIPELINE_WORKER_POLL_SECONDS", "2"))),
            worker_lease_seconds=max(60, int(os.getenv("PIPELINE_WORKER_LEASE_SECONDS", "900"))),
            archive_max_bytes=max(1_048_576, int(os.getenv("PIPELINE_ARCHIVE_MAX_BYTES", str(100 * 1024 * 1024)))),
            archive_max_files=max(100, int(os.getenv("PIPELINE_ARCHIVE_MAX_FILES", "15000"))),
            archive_max_expanded_bytes=max(10_485_760, int(os.getenv("PIPELINE_ARCHIVE_MAX_EXPANDED_BYTES", str(500 * 1024 * 1024)))),
            secret_encryption_key=os.getenv("PIPELINE_SECRET_ENCRYPTION_KEY", ""),
            aws_kms_key_id=os.getenv("PIPELINE_AWS_KMS_KEY_ID", ""),
            aws_region=os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-south-1")),
            log_retention_days=max(7, int(os.getenv("PIPELINE_LOG_RETENTION_DAYS", "30"))),
            component=os.getenv("PIPELINE_COMPONENT", "api").strip().lower(),
        )

    def validate(self) -> None:
        if self.executor not in {"mock", "buildkit"}:
            raise RuntimeError("PIPELINE_EXECUTOR must be 'mock' or 'buildkit'")
        if not self.internal_service_key:
            raise RuntimeError("INTERNAL_SERVICE_KEY is required")
        if self.app_env == "production":
            if len(self.internal_service_key) < 32 or "change-me" in self.internal_service_key.lower():
                raise RuntimeError("Production INTERNAL_SERVICE_KEY must be a unique random value of at least 32 characters")
        if self.app_env == "production" and self.executor == "mock":
            raise RuntimeError("Mock pipeline execution is forbidden in production")
        if self.executor == "buildkit" and self.component == "worker":
            missing = [name for name, value in (
                ("BUILDKIT_ADDR", self.buildkit_addr),
                ("BUILDKIT_CA_CERT", self.buildkit_ca),
                ("BUILDKIT_CLIENT_CERT", self.buildkit_cert),
                ("BUILDKIT_CLIENT_KEY", self.buildkit_key),
            ) if not value]
            for path in (self.buildkit_ca, self.buildkit_cert, self.buildkit_key):
                if path and not Path(path).is_file():
                    missing.append(f"file:{path}")
            if missing:
                raise RuntimeError("BuildKit mTLS configuration is incomplete: " + ", ".join(missing))
        if self.app_env == "production" and not self.aws_kms_key_id:
            raise RuntimeError("PIPELINE_AWS_KMS_KEY_ID is required in production for registry secret encryption")
        if self.app_env != "production" and not self.aws_kms_key_id and not self.secret_encryption_key:
            raise RuntimeError("PIPELINE_SECRET_ENCRYPTION_KEY is required outside production")
