from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet


@dataclass(frozen=True)
class GitHubSettings:
    app_id: str = ""
    app_slug: str = ""
    client_id: str = ""
    client_secret: str = ""
    private_key_path: str = ""
    private_key_b64: str = ""
    webhook_secret: str = ""
    state_encryption_key: str = ""
    callback_url: str = "http://localhost:8005/v1/github/callback"
    dashboard_callback_url: str = "http://localhost:3000/console/integrations"
    api_base_url: str = "https://api.github.com"
    oauth_token_url: str = "https://github.com/login/oauth/access_token"
    oauth_authorize_url: str = "https://github.com/login/oauth/authorize"
    api_version: str = "2026-03-10"
    organization_service_url: str = "http://organization-service:8000"
    entitlements_url: str = "http://entitlements-service:8000"
    internal_service_key: str = ""
    pipeline_service_url: str = ""
    state_ttl_seconds: int = 600
    cors_origins: str = "http://localhost:3000"

    @classmethod
    def from_env(cls) -> "GitHubSettings":
        return cls(
            app_id=os.getenv("GITHUB_APP_ID", "").strip(),
            app_slug=os.getenv("GITHUB_APP_SLUG", "").strip(),
            client_id=os.getenv("GITHUB_CLIENT_ID", "").strip(),
            client_secret=os.getenv("GITHUB_CLIENT_SECRET", ""),
            private_key_path=os.getenv("GITHUB_APP_PRIVATE_KEY_PATH", "").strip(),
            private_key_b64=os.getenv("GITHUB_APP_PRIVATE_KEY_B64", "").strip(),
            webhook_secret=os.getenv("GITHUB_WEBHOOK_SECRET", ""),
            state_encryption_key=os.getenv("GITHUB_STATE_ENCRYPTION_KEY", ""),
            callback_url=os.getenv("GITHUB_CALLBACK_URL", cls.callback_url),
            dashboard_callback_url=os.getenv(
                "GITHUB_DASHBOARD_CALLBACK_URL", cls.dashboard_callback_url
            ),
            api_base_url=os.getenv("GITHUB_API_BASE_URL", cls.api_base_url).rstrip("/"),
            oauth_token_url=os.getenv("GITHUB_OAUTH_TOKEN_URL", cls.oauth_token_url),
            oauth_authorize_url=os.getenv("GITHUB_OAUTH_AUTHORIZE_URL", cls.oauth_authorize_url),
            api_version=os.getenv("GITHUB_API_VERSION", cls.api_version),
            organization_service_url=os.getenv(
                "ORGANIZATION_SERVICE_URL", cls.organization_service_url
            ).rstrip("/"),
            entitlements_url=os.getenv("ENTITLEMENTS_URL", cls.entitlements_url).rstrip("/"),
            internal_service_key=os.getenv("INTERNAL_SERVICE_KEY", ""),
            pipeline_service_url=os.getenv("PIPELINE_SERVICE_URL", "").rstrip("/"),
            state_ttl_seconds=int(os.getenv("GITHUB_STATE_TTL_SECONDS", "600")),
            cors_origins=os.getenv("CORS_ORIGINS", cls.cors_origins),
        )

    @property
    def install_page_url(self) -> str:
        if not self.app_slug:
            return ""
        return f"https://github.com/apps/{self.app_slug}/installations/new"

    def private_key_pem(self) -> str:
        if self.private_key_path:
            return Path(self.private_key_path).read_text(encoding="utf-8")
        if self.private_key_b64:
            return base64.b64decode(self.private_key_b64, validate=True).decode("utf-8")
        raise RuntimeError("GitHub App private key is not configured")

    def require_app_configuration(self) -> None:
        missing = []
        for name, value in (
            ("GITHUB_APP_ID", self.app_id),
            ("GITHUB_APP_SLUG", self.app_slug),
            ("GITHUB_CLIENT_ID", self.client_id),
            ("GITHUB_CLIENT_SECRET", self.client_secret),
            ("GITHUB_CALLBACK_URL", self.callback_url),
            ("GITHUB_STATE_ENCRYPTION_KEY", self.state_encryption_key),
        ):
            if not value:
                missing.append(name)
        try:
            self.private_key_pem()
        except (RuntimeError, OSError, ValueError):
            missing.append("GITHUB_APP_PRIVATE_KEY_PATH or GITHUB_APP_PRIVATE_KEY_B64")
        try:
            Fernet(self.state_encryption_key.encode("ascii"))
        except (ValueError, TypeError, UnicodeEncodeError):
            missing.append("GITHUB_STATE_ENCRYPTION_KEY (valid Fernet key)")
        if missing:
            raise RuntimeError("GitHub App integration is not configured: " + ", ".join(missing))

    def require_webhook_configuration(self) -> None:
        if not self.webhook_secret:
            raise RuntimeError("GITHUB_WEBHOOK_SECRET is not configured")
