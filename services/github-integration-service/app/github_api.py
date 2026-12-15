from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from app.config import GitHubSettings


class GitHubApiError(RuntimeError):
    def __init__(self, status_code: int, message: str = "GitHub API request failed"):
        self.status_code = status_code
        super().__init__(message)


class GitHubAppClient:
    """GitHub App client. Installation and user tokens are short-lived and never persisted."""

    def __init__(self, settings: GitHubSettings, *, http_client: Any | None = None):
        self.settings = settings
        self.http_client = http_client

    def _app_jwt(self) -> str:
        self.settings.require_app_configuration()
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self.settings.app_id}
        return jwt.encode(payload, self.settings.private_key_pem(), algorithm="RS256")

    def _request(
        self,
        method: str,
        path: str,
        *,
        token: str,
        token_type: str = "Bearer",
        json_body: dict | None = None,
        base_url: str | None = None,
    ) -> Any:
        url = f"{(base_url or self.settings.api_base_url).rstrip('/')}/{path.lstrip('/')}"
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"{token_type} {token}",
            "X-GitHub-Api-Version": self.settings.api_version,
        }
        try:
            if self.http_client is not None:
                response = self.http_client.request(method, url, headers=headers, json=json_body, timeout=15.0)
            else:
                with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                    response = client.request(method, url, headers=headers, json=json_body)
        except httpx.RequestError as exc:
            raise GitHubApiError(503, "GitHub is temporarily unavailable") from exc
        if response.status_code >= 400:
            # Never return GitHub's body or request headers to customers; they may contain details.
            raise GitHubApiError(response.status_code)
        if response.status_code == 204 or not response.content:
            return {}
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubApiError(502, "GitHub returned an unreadable response") from exc
        if not isinstance(data, (dict, list)):
            raise GitHubApiError(502, "GitHub returned an unexpected response")
        return data

    def exchange_user_code(self, code: str, code_verifier: str) -> str:
        self.settings.require_app_configuration()
        payload = {
            "client_id": self.settings.client_id,
            "client_secret": self.settings.client_secret,
            "code": code,
            "redirect_uri": self.settings.callback_url,
            "code_verifier": code_verifier,
        }
        try:
            if self.http_client is not None:
                response = self.http_client.post(
                    self.settings.oauth_token_url,
                    data=payload,
                    headers={"Accept": "application/json"},
                    timeout=15.0,
                )
            else:
                with httpx.Client(timeout=15.0, follow_redirects=False) as client:
                    response = client.post(
                        self.settings.oauth_token_url,
                        data=payload,
                        headers={"Accept": "application/json"},
                    )
        except httpx.RequestError as exc:
            raise GitHubApiError(503, "GitHub authorization is temporarily unavailable") from exc
        if response.status_code >= 400:
            raise GitHubApiError(response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubApiError(502, "GitHub authorization response was unreadable") from exc
        access_token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(access_token, str) or not access_token:
            raise GitHubApiError(401, "GitHub did not return an access token")
        return access_token

    def list_user_installations(self, user_token: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for page in range(1, 21):
            data = self._request("GET", f"user/installations?per_page=100&page={page}", token=user_token)
            batch = data.get("installations", [])
            if not isinstance(batch, list):
                raise GitHubApiError(502, "GitHub returned an unexpected installation list")
            result.extend(item for item in batch if isinstance(item, dict))
            if len(batch) < 100:
                break
        return result

    def get_app_installation(self, installation_id: str) -> dict[str, Any]:
        return self._request(
            "GET", f"app/installations/{quote(installation_id, safe='')}", token=self._app_jwt()
        )

    def create_installation_token(self, installation_id: str, *, write: bool = False) -> str:
        # Each token is restricted to the minimum permissions needed for this operation.
        permissions = {"contents": "read", "metadata": "read", "pull_requests": "read"}
        if write:
            permissions["contents"] = "write"
            permissions["pull_requests"] = "write"
        data = self._request(
            "POST",
            f"app/installations/{quote(installation_id, safe='')}/access_tokens",
            token=self._app_jwt(),
            json_body={"permissions": permissions},
        )
        value = data.get("token")
        if not isinstance(value, str) or not value:
            raise GitHubApiError(502, "GitHub did not issue an installation token")
        return value

    def list_installation_repositories(self, installation_token: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for page in range(1, 51):
            data = self._request(
                "GET", f"installation/repositories?per_page=100&page={page}", token=installation_token
            )
            batch = data.get("repositories", [])
            if not isinstance(batch, list):
                raise GitHubApiError(502, "GitHub returned an unexpected repository list")
            result.extend(item for item in batch if isinstance(item, dict))
            if len(batch) < 100:
                break
        return result

    def list_branches(self, installation_token: str, owner: str, repo: str) -> list[dict[str, Any]]:
        data = self._request(
            "GET",
            f"repos/{quote(owner, safe='')}/{quote(repo, safe='')}/branches?per_page=100",
            token=installation_token,
        )
        if not isinstance(data, list):
            raise GitHubApiError(502, "GitHub returned an unexpected branch list")
        return [item for item in data if isinstance(item, dict)]

    def get_repository_tree(
        self, installation_token: str, owner: str, repo: str, branch: str
    ) -> dict[str, Any]:
        ref = self._request(
            "GET",
            f"repos/{quote(owner, safe='')}/{quote(repo, safe='')}/git/ref/heads/{quote(branch, safe='')}",
            token=installation_token,
        )
        object_data = ref.get("object", {})
        commit_sha = object_data.get("sha") if isinstance(object_data, dict) else None
        if not isinstance(commit_sha, str) or not commit_sha:
            raise GitHubApiError(502, "GitHub did not return the branch commit")
        return self._request(
            "GET",
            f"repos/{quote(owner, safe='')}/{quote(repo, safe='')}/git/trees/{quote(commit_sha, safe='')}?recursive=1",
            token=installation_token,
        )


    def create_provisioning_pull_request(
        self,
        installation_id: str,
        owner: str,
        repo: str,
        base_branch: str,
        branch_name: str,
        title: str,
        body: str,
        files: list[dict[str, str]],
    ) -> dict[str, str]:
        """Create one atomic Git commit and PR from validated platform-generated files."""
        token = self.create_installation_token(installation_id, write=True)
        prefix = f"repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
        # A delivery branch is deterministic per BYOC delivery. On an HTTP retry,
        # reuse the existing branch/PR instead of creating duplicate commits/PRs.
        try:
            existing_ref = self._request(
                "GET", f"{prefix}/git/ref/heads/{quote(branch_name, safe='/')}", token=token
            )
            if existing_ref:
                pulls = self._request(
                    "GET", f"{prefix}/pulls?state=open&head={quote(owner + ':' + branch_name, safe='')}", token=token
                )
                for pull in pulls if isinstance(pulls, list) else []:
                    if isinstance(pull, dict) and isinstance(pull.get("html_url"), str):
                        sha = ((existing_ref.get("object") or {}).get("sha"))
                        return {
                            "branch_name": branch_name,
                            "commit_sha": sha if isinstance(sha, str) else "",
                            "pull_request_url": pull["html_url"],
                            "pull_request_number": str(pull.get("number", "")),
                        }
        except GitHubApiError as exc:
            if exc.status_code != 404:
                raise
        ref = self._request(
            "GET", f"{prefix}/git/ref/heads/{quote(base_branch, safe='')}", token=token
        )
        base_sha = (ref.get("object") or {}).get("sha")
        if not isinstance(base_sha, str) or not base_sha:
            raise GitHubApiError(502, "GitHub did not return the base branch commit")
        base_commit = self._request("GET", f"{prefix}/git/commits/{quote(base_sha, safe='')}", token=token)
        base_tree_sha = (base_commit.get("tree") or {}).get("sha")
        if not isinstance(base_tree_sha, str) or not base_tree_sha:
            raise GitHubApiError(502, "GitHub did not return the base tree")

        tree_entries = []
        for item in files:
            path = item.get("path", "")
            content = item.get("content", "")
            if not isinstance(path, str) or not path or not isinstance(content, str):
                raise GitHubApiError(422, "Provisioning source package contains an invalid file")
            import base64
            blob = self._request(
                "POST", f"{prefix}/git/blobs", token=token,
                json_body={"content": base64.b64encode(content.encode("utf-8")).decode("ascii"), "encoding": "base64"},
            )
            blob_sha = blob.get("sha")
            if not isinstance(blob_sha, str) or not blob_sha:
                raise GitHubApiError(502, "GitHub did not return a source blob identifier")
            tree_entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob_sha})

        tree = self._request(
            "POST", f"{prefix}/git/trees", token=token,
            json_body={"base_tree": base_tree_sha, "tree": tree_entries},
        )
        tree_sha = tree.get("sha")
        if not isinstance(tree_sha, str) or not tree_sha:
            raise GitHubApiError(502, "GitHub did not return the source tree")
        commit = self._request(
            "POST", f"{prefix}/git/commits", token=token,
            json_body={"message": title, "tree": tree_sha, "parents": [base_sha]},
        )
        commit_sha = commit.get("sha")
        if not isinstance(commit_sha, str) or not commit_sha:
            raise GitHubApiError(502, "GitHub did not return the source commit")

        created_ref = False
        try:
            self._request(
                "POST", f"{prefix}/git/refs", token=token,
                json_body={"ref": f"refs/heads/{branch_name}", "sha": commit_sha},
            )
            created_ref = True
            pull = self._request(
                "POST", f"{prefix}/pulls", token=token,
                json_body={"title": title, "head": branch_name, "base": base_branch, "body": body},
            )
            number = pull.get("number")
            html_url = pull.get("html_url")
            if not isinstance(number, int) or not isinstance(html_url, str):
                raise GitHubApiError(502, "GitHub did not return a pull request URL")
            return {"branch_name": branch_name, "commit_sha": commit_sha, "pull_request_url": html_url, "pull_request_number": str(number)}
        except GitHubApiError:
            if created_ref:
                try:
                    self._request("DELETE", f"{prefix}/git/refs/heads/{quote(branch_name, safe='/')}", token=token)
                except GitHubApiError:
                    pass
            raise
