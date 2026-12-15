from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    internal_service_key: str
    organization_service_url: str
    entitlements_url: str
    pipeline_service_url: str
    app_env: str
    agent_token_pepper: str
    agent_poll_seconds: float
    agent_lease_seconds: int
    agent_enrollment_ttl_seconds: int
    max_plan_output_chars: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=os.getenv("DATABASE_URL", "sqlite:///./deployments-local.db"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            organization_service_url=os.getenv("ORGANIZATION_SERVICE_URL", "http://organization-service:8000").rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", "http://entitlements-service:8000").rstrip("/"),
            pipeline_service_url=os.getenv("PIPELINE_SERVICE_URL", "http://pipeline-service:8000").rstrip("/"),
            app_env=os.getenv("APP_ENV", "development").lower(),
            agent_token_pepper=os.getenv("DEPLOYMENT_AGENT_TOKEN_PEPPER", ""),
            agent_poll_seconds=max(1.0, float(os.getenv("DEPLOYMENT_AGENT_POLL_SECONDS", "3"))),
            agent_lease_seconds=max(60, int(os.getenv("DEPLOYMENT_AGENT_LEASE_SECONDS", "600"))),
            agent_enrollment_ttl_seconds=max(300, int(os.getenv("DEPLOYMENT_AGENT_ENROLLMENT_TTL_SECONDS", "1800"))),
            max_plan_output_chars=max(1000, min(50000, int(os.getenv("DEPLOYMENT_MAX_PLAN_OUTPUT_CHARS", "20000")))),
        )

    def validate(self) -> None:
        if not self.internal_service_key:
            raise RuntimeError("INTERNAL_SERVICE_KEY is required")
        if not self.agent_token_pepper:
            raise RuntimeError("DEPLOYMENT_AGENT_TOKEN_PEPPER is required")
        if self.app_env == "production":
            if len(self.internal_service_key) < 32 or "change-me" in self.internal_service_key.lower():
                raise RuntimeError("Production INTERNAL_SERVICE_KEY must be unique and at least 32 characters")
            if len(self.agent_token_pepper) < 32 or "change-me" in self.agent_token_pepper.lower():
                raise RuntimeError("Production DEPLOYMENT_AGENT_TOKEN_PEPPER must be unique and at least 32 characters")
