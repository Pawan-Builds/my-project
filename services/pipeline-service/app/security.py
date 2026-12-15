from __future__ import annotations

import base64
import hmac
import re
from typing import Any

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from app.config import Settings


class SecretCipher:
    """Local Fernet for development; AWS KMS envelope encryption in production."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._fernet = None
        if settings.secret_encryption_key:
            self._fernet = Fernet(settings.secret_encryption_key.encode("ascii"))

    def encrypt(self, value: str, *, organization_id: str, secret_id: str) -> str:
        if self.settings.aws_kms_key_id:
            import boto3

            response = boto3.client("kms", region_name=self.settings.aws_region).encrypt(
                KeyId=self.settings.aws_kms_key_id,
                Plaintext=value.encode("utf-8"),
                EncryptionContext={"organization_id": organization_id, "secret_id": secret_id},
            )
            return "kms:" + base64.urlsafe_b64encode(response["CiphertextBlob"]).decode("ascii")
        if self.settings.app_env == "production" or self._fernet is None:
            raise RuntimeError("A KMS key is required for production secret encryption")
        return "fernet:" + self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str, *, organization_id: str, secret_id: str) -> str:
        try:
            if value.startswith("kms:"):
                import boto3

                ciphertext = base64.urlsafe_b64decode(value[4:].encode("ascii"))
                response = boto3.client("kms", region_name=self.settings.aws_region).decrypt(
                    CiphertextBlob=ciphertext,
                    EncryptionContext={"organization_id": organization_id, "secret_id": secret_id},
                )
                return response["Plaintext"].decode("utf-8")
            if value.startswith("fernet:") and self._fernet is not None:
                return self._fernet.decrypt(value[7:].encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError, KeyError) as exc:
            raise RuntimeError("Could not decrypt registry credentials") from exc
        raise RuntimeError("Registry secret encryption key is not configured")


def require_internal_key(received: str, configured: str) -> None:
    if not configured or not hmac.compare_digest(received, configured):
        raise HTTPException(status_code=403, detail="Internal service authentication failed")


def remote_membership_checker(base_url: str, key: str, org_id: str, subject: str) -> dict[str, Any] | None:
    if not key:
        raise HTTPException(status_code=503, detail="Internal service authentication is not configured")
    try:
        response = httpx.get(
            f"{base_url}/v1/internal/organizations/{org_id}/members/{subject}",
            headers={"X-Internal-Service-Key": key}, timeout=4.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Organization service is temporarily unavailable") from exc
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Could not verify organization membership")
    data = response.json()
    return data if isinstance(data, dict) else None


def remote_entitlement_checker(base_url: str, key: str, org_id: str) -> dict[str, Any]:
    try:
        response = httpx.get(
            f"{base_url}/v1/entitlements/{org_id}",
            headers={"X-Internal-Service-Key": key}, timeout=4.0,
        )
    except httpx.RequestError as exc:
        raise HTTPException(status_code=503, detail="Entitlements service is temporarily unavailable") from exc
    if response.status_code != 200:
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    data = response.json()
    if not isinstance(data, dict) or not data.get("is_active"):
        raise HTTPException(status_code=402, detail="An active, verified paid subscription is required")
    if not data.get("features", {}).get("build_pipelines"):
        raise HTTPException(status_code=403, detail="Build pipelines are not included in this entitlement")
    return data


def validate_registry_host(value: str) -> str:
    value = value.strip().lower()
    if "@" in value or "://" in value or "/" in value or "\\" in value:
        raise ValueError("Enter a registry hostname only, without scheme, path or credentials")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?", value):
        raise ValueError("Invalid registry hostname")
    host_only = value.rsplit(":", 1)[0] if value.count(":") == 1 else value
    if host_only.startswith(".") or host_only.endswith(".") or ".." in host_only:
        raise ValueError("Invalid registry hostname")
    if value.count(":") == 1:
        try:
            port = int(value.rsplit(":", 1)[1])
        except ValueError as exc:
            raise ValueError("Invalid registry port") from exc
        if not 1 <= port <= 65535:
            raise ValueError("Registry port must be between 1 and 65535")
    return value


def validate_repository_prefix(value: str) -> str:
    value = value.strip().lower().strip("/")
    if not value or len(value) > 255 or not re.fullmatch(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*", value):
        raise ValueError("Repository prefix must contain lowercase registry path segments")
    if ".." in value or "//" in value:
        raise ValueError("Invalid repository prefix")
    return value


def sanitize_log_line(value: str, *, max_chars: int = 4000) -> str:
    value = value.replace("\x00", "")
    value = re.sub(r"(?i)(authorization:\s*bearer\s+)[^\s]+", r"\1[REDACTED]", value)
    value = re.sub(r"(?i)(password|token|secret|api[_-]?key)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", value)
    value = re.sub(r"gh[pousr]_[A-Za-z0-9]{20,}", "[REDACTED_GITHUB_TOKEN]", value)
    value = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", value)
    return value[:max_chars]
