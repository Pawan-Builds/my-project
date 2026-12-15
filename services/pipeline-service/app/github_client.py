from __future__ import annotations

from pathlib import Path

import httpx

from app.config import Settings


class GitHubIntegrationError(RuntimeError):
    pass


class GitHubIntegrationClient:
    def __init__(self, settings: Settings, *, http_client: httpx.Client | None = None):
        self.settings = settings
        self.http_client = http_client

    def repository(self, organization_id: str, repository_id: str) -> dict:
        response = self._request(
            "GET", f"/v1/internal/organizations/{organization_id}/repositories/{repository_id}"
        )
        return response

    def resolve_ref(self, organization_id: str, repository_id: str, ref: str) -> str:
        response = self._request(
            "GET",
            f"/v1/internal/organizations/{organization_id}/repositories/{repository_id}/resolve-ref",
            params={"ref": ref},
        )
        sha = response.get("commit_sha") if isinstance(response, dict) else None
        if not isinstance(sha, str) or len(sha) not in {40, 64}:
            raise GitHubIntegrationError("GitHub did not return a valid commit identifier")
        return sha

    def download_archive(self, organization_id: str, repository_id: str, commit_sha: str, destination: Path) -> int:
        url = (
            f"{self.settings.github_integration_url}/v1/internal/organizations/"
            f"{organization_id}/repositories/{repository_id}/archive"
        )
        try:
            if self.http_client is not None:
                response = self.http_client.get(
                    url, params={"ref": commit_sha},
                    headers={"X-Internal-Service-Key": self.settings.internal_service_key},
                    timeout=120.0,
                )
            else:
                with httpx.Client(timeout=120.0, follow_redirects=False) as client:
                    response = client.get(
                        url, params={"ref": commit_sha},
                        headers={"X-Internal-Service-Key": self.settings.internal_service_key},
                    )
        except httpx.RequestError as exc:
            raise GitHubIntegrationError("GitHub source archive service is temporarily unavailable") from exc
        if response.status_code != 200:
            raise GitHubIntegrationError("Could not download the authorized repository snapshot")
        max_bytes = self.settings.archive_max_bytes
        if len(response.content) > max_bytes:
            raise GitHubIntegrationError("Repository archive exceeds the configured size limit")
        destination.write_bytes(response.content)
        return len(response.content)

    def _request(self, method: str, path: str, *, params: dict | None = None) -> dict:
        url = f"{self.settings.github_integration_url}{path}"
        headers = {"X-Internal-Service-Key": self.settings.internal_service_key}
        try:
            if self.http_client is not None:
                response = self.http_client.request(method, url, params=params, headers=headers, timeout=15.0)
            else:
                with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                    response = client.request(method, url, params=params, headers=headers)
        except httpx.RequestError as exc:
            raise GitHubIntegrationError("GitHub integration service is temporarily unavailable") from exc
        if response.status_code != 200:
            raise GitHubIntegrationError("GitHub integration service rejected the repository operation")
        payload = response.json()
        if not isinstance(payload, dict):
            raise GitHubIntegrationError("GitHub integration service returned an invalid response")
        return payload
