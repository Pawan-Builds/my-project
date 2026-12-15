from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    internal_service_key: str
    worker_service_key: str
    organization_service_url: str
    entitlements_url: str
    app_env: str
    agent_token_pepper: str
    agent_poll_seconds: float
    agent_enrollment_ttl_seconds: int
    worker_poll_seconds: float
    worker_lease_seconds: int
    worker_concurrency: int
    aws_platform_principal_arn: str
    aws_session_name_prefix: str
    max_resources_per_run: int
    max_regions_per_connection: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./infrastructure-local.db"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            worker_service_key=os.getenv("INFRA_WORKER_SERVICE_KEY", os.getenv("INTERNAL_SERVICE_KEY", "")),
            organization_service_url=os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/"),
            app_env=os.getenv("APP_ENV", "development").strip().lower(),
            agent_token_pepper=os.getenv("INFRA_AGENT_TOKEN_PEPPER", ""),
            agent_poll_seconds=max(2.0, float(os.getenv("INFRA_AGENT_POLL_SECONDS", "5"))),
            agent_enrollment_ttl_seconds=max(300, int(os.getenv("INFRA_AGENT_ENROLLMENT_TTL_SECONDS", "1800"))),
            worker_poll_seconds=max(0.5, float(os.getenv("INFRA_WORKER_POLL_SECONDS", "3"))),
            worker_lease_seconds=max(60, int(os.getenv("INFRA_WORKER_LEASE_SECONDS", "900"))),
            worker_concurrency=max(1, min(8, int(os.getenv("INFRA_WORKER_CONCURRENCY", "2")))),
            aws_platform_principal_arn=os.getenv("AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN", "").strip(),
            aws_session_name_prefix=os.getenv("AWS_DISCOVERY_SESSION_PREFIX", "byoc-discovery"),
            max_resources_per_run=max(100, min(20000, int(os.getenv("INFRA_MAX_RESOURCES_PER_RUN", "10000")))),
            max_regions_per_connection=max(1, min(20, int(os.getenv("INFRA_MAX_REGIONS_PER_CONNECTION", "10")))),
        )

    def validate(self, *, component: str = "api") -> None:
        if component not in {"api", "worker"}:
            raise ValueError("component must be 'api' or 'worker'")
        if not self.worker_service_key:
            raise RuntimeError("INFRA_WORKER_SERVICE_KEY is required")
        if component == "api":
            if not self.internal_service_key:
                raise RuntimeError("INTERNAL_SERVICE_KEY is required for organization and entitlement checks")
            if not self.agent_token_pepper:
                raise RuntimeError("INFRA_AGENT_TOKEN_PEPPER is required for agent credentials and leases")
        if self.app_env == "production":
            worker_minimum = ("INFRA_WORKER_SERVICE_KEY", self.worker_service_key)
            if len(worker_minimum[1]) < 32 or "change-me" in worker_minimum[1].lower() or "local-only" in worker_minimum[1].lower():
                raise RuntimeError("Production INFRA_WORKER_SERVICE_KEY must be a unique random value of at least 32 characters")
            if self.database_url.startswith("sqlite"):
                raise RuntimeError("Production infrastructure service requires PostgreSQL; SQLite is local-test only")
            if component == "api":
                for name, value in (
                    ("INTERNAL_SERVICE_KEY", self.internal_service_key),
                    ("INFRA_AGENT_TOKEN_PEPPER", self.agent_token_pepper),
                ):
                    if len(value) < 32 or "change-me" in value.lower() or "local-only" in value.lower():
                        raise RuntimeError(f"Production {name} must be a unique random value of at least 32 characters")
                if self.worker_service_key == self.internal_service_key:
                    raise RuntimeError("Production INFRA_WORKER_SERVICE_KEY must be different from INTERNAL_SERVICE_KEY")
            if self.aws_platform_principal_arn and not re.fullmatch(
                r"arn:(aws|aws-us-gov|aws-cn):iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}",
                self.aws_platform_principal_arn,
            ):
                raise RuntimeError("AWS_DISCOVERY_PLATFORM_PRINCIPAL_ARN must be a valid IAM role ARN")
