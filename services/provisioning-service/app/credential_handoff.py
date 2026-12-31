"""Build short-lived, tenant-scoped Kubernetes credential bundles for Terraform jobs.

Only the cloud authentication variables understood by the supported providers are
accepted. Control-plane credentials and arbitrary environment variables never
cross this boundary. Credential files are copied into an immutable, per-invocation
Kubernetes Secret and referenced from a read-only pod volume.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.parse
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from app.executor import TerraformError


_SECRET_ENV_KEYS = {
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
    "AWS_DEFAULT_REGION", "AWS_REGION", "AWS_EC2_METADATA_DISABLED",
    "ARM_TENANT_ID", "ARM_SUBSCRIPTION_ID", "ARM_USE_OIDC", "ARM_USE_CLI",
    "ARM_USE_MSI", "ARM_USE_AZUREAD", "ARM_SKIP_PROVIDER_REGISTRATION",
    "ARM_CLIENT_ID", "ARM_OIDC_TOKEN_FILE_PATH",
    "GOOGLE_APPLICATION_CREDENTIALS", "TF_IN_AUTOMATION", "TF_INPUT",
    "TF_CLI_ARGS", "TF_LOG", "CHECKPOINT_DISABLE", "PATH", "HOME",
    "TMPDIR", "LANG", "LC_ALL",
}

_SECRET_FILE_KEYS = {
    "azure-oidc-token", "azure-state-oidc-token",
    "gcp-external-account.json", "gcp-subject-token",
}


@dataclass(frozen=True)
class CredentialBundle:
    env: dict[str, str]
    secret_data: dict[str, str]
    expires_at: str

    def secret_manifest(self, *, namespace: str, name: str, labels: dict[str, str]) -> dict:
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": name,
                "namespace": namespace,
                "labels": {**labels, "byoc.io/credential-secret": "true"},
                # Informational only. Kubernetes does not expire Secrets from
                # arbitrary annotations; owner-reference GC and the TTL controller
                # provide cleanup if the worker disappears.
                "annotations": {"byoc.io/credential-expected-expiry": self.expires_at},
            },
            "type": "Opaque",
            "immutable": True,
            "data": self.secret_data,
        }


class CredentialHandoff:
    """Strictly copy supported WIF/STS material into a short-lived secret bundle."""

    def __init__(self, settings):
        self.settings = settings
        roots = getattr(settings, "execution_credential_roots", ("/run/secrets/azure", "/run/gcp"))
        self.roots = tuple(Path(value).resolve(strict=False) for value in roots)
        self.mount_path = "/run/byoc-execution-secrets"

    def _resolve_credential_file(self, raw_path: str) -> Path:
        candidate = Path(raw_path)
        try:
            # Kubernetes projected service-account tokens are intentionally exposed
            # through atomic-writer symlinks (..data). Resolve them, then validate
            # the final target is still inside an operator-approved read-only root.
            candidate_metadata = candidate.lstat()
            resolved = candidate.resolve(strict=True)
            metadata = resolved.lstat()
        except OSError as exc:
            raise TerraformError("CREDENTIAL_FILE_UNAVAILABLE", "A required workload identity credential file is unavailable") from exc
        if not stat.S_ISREG(metadata.st_mode):
            raise TerraformError("CREDENTIAL_FILE_UNSAFE", "Workload identity credential target must be a regular file")
        if not any(resolved == root or root in resolved.parents for root in self.roots):
            code = "CREDENTIAL_FILE_UNSAFE" if stat.S_ISLNK(candidate_metadata.st_mode) else "CREDENTIAL_FILE_OUTSIDE_ROOT"
            raise TerraformError(code, "Workload identity credential file is outside the configured read-only credential roots")
        if metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise TerraformError("CREDENTIAL_FILE_PERMISSIONS", "Workload identity credential files must not be group- or world-writable")
        if metadata.st_size <= 0 or metadata.st_size > 256 * 1024:
            raise TerraformError("CREDENTIAL_FILE_SIZE", "Workload identity credential file is empty or exceeds 256 KiB")
        return resolved

    def _read_credential_file(self, raw_path: str) -> tuple[Path, bytes]:
        resolved = self._resolve_credential_file(raw_path)
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(resolved, flags)
            try:
                metadata = os.fstat(fd)
                if (not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
                        or metadata.st_size <= 0 or metadata.st_size > 256 * 1024):
                    raise TerraformError("CREDENTIAL_FILE_UNSAFE", "Workload identity credential file changed or has unsafe permissions")
                chunks = bytearray()
                while len(chunks) <= 256 * 1024:
                    chunk = os.read(fd, min(65536, 256 * 1024 + 1 - len(chunks)))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                if len(chunks) > 256 * 1024:
                    raise TerraformError("CREDENTIAL_FILE_SIZE", "Workload identity credential file exceeds 256 KiB")
                return resolved, bytes(chunks)
            finally:
                os.close(fd)
        except TerraformError:
            raise
        except OSError as exc:
            raise TerraformError("CREDENTIAL_FILE_UNAVAILABLE", "A required workload identity credential file could not be read safely") from exc

    @staticmethod
    def _b64(payload: bytes) -> str:
        return base64.b64encode(payload).decode("ascii")

    def prepare(self, env: Mapping[str, str], workdir: Path, *, ttl_seconds: int) -> CredentialBundle:
        unknown = sorted(set(env) - _SECRET_ENV_KEYS)
        if unknown:
            raise TerraformError("CREDENTIAL_ENVIRONMENT_REJECTED", "Terraform environment contains an unsupported variable")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in env):
            raise TerraformError("CREDENTIAL_ENVIRONMENT_REJECTED", "Terraform environment contains an invalid variable name")
        if "AWS_ACCESS_KEY_ID" in env:
            access_key = str(env.get("AWS_ACCESS_KEY_ID", ""))
            if not access_key.startswith("ASIA") or not env.get("AWS_SECRET_ACCESS_KEY") or not env.get("AWS_SESSION_TOKEN"):
                raise TerraformError("AWS_CREDENTIALS_NOT_EPHEMERAL", "Kubernetes execution accepts only complete temporary AWS STS credentials")
            if str(env.get("AWS_EC2_METADATA_DISABLED", "")).lower() != "true":
                raise TerraformError("AWS_METADATA_MUST_BE_DISABLED", "AWS EC2 metadata credential lookup must be disabled in execution pods")
        if str(env.get("ARM_USE_CLI", "false")).lower() == "true" or str(env.get("ARM_USE_MSI", "false")).lower() == "true":
            raise TerraformError("AZURE_INTERACTIVE_IDENTITY_REJECTED", "Azure CLI and managed-identity fallback are not accepted in isolated Terraform jobs")
        if str(env.get("ARM_USE_OIDC", "false")).lower() == "true":
            required_azure = ("ARM_TENANT_ID", "ARM_SUBSCRIPTION_ID", "ARM_CLIENT_ID", "ARM_OIDC_TOKEN_FILE_PATH")
            if any(not str(env.get(key, "")).strip() for key in required_azure):
                raise TerraformError("AZURE_OIDC_INCOMPLETE", "Azure isolated execution requires tenant, subscription, client and projected OIDC token file")
        elif "ARM_OIDC_TOKEN_FILE_PATH" in env:
            raise TerraformError("AZURE_OIDC_REQUIRED", "Azure credential file handoff requires workload identity OIDC mode")

        if str(env.get("TF_LOG", "off")).lower() not in {"off", ""} or str(env.get("TF_CLI_ARGS", "")):
            raise TerraformError("TERRAFORM_ENVIRONMENT_REJECTED", "Terraform debug logging and injected command-line flags are disabled in isolated execution")
        path_value = str(env.get("PATH", ""))
        allowed_path = {"/usr/local/sbin", "/usr/local/bin", "/usr/sbin", "/usr/bin", "/sbin", "/bin"}
        path_parts = path_value.split(":") if path_value else []
        if not path_parts or any(part not in allowed_path for part in path_parts):
            raise TerraformError("TERRAFORM_PATH_REJECTED", "Isolated Terraform PATH may contain only immutable system binary directories")

        secret_data: dict[str, str] = {}
        rewritten = {str(key): str(value) for key, value in env.items()}
        replacement_map: dict[str, str] = {}

        def add_file(raw_path: str, key: str) -> str:
            resolved, payload = self._read_credential_file(raw_path)
            secret_data[key] = self._b64(payload)
            target_path = f"{self.mount_path}/{key}"
            replacement_map[raw_path] = target_path
            return target_path

        azure_path = rewritten.get("ARM_OIDC_TOKEN_FILE_PATH")
        if azure_path:
            rewritten["ARM_OIDC_TOKEN_FILE_PATH"] = add_file(azure_path, "azure-oidc-token")

        gcp_path = rewritten.get("GOOGLE_APPLICATION_CREDENTIALS")
        if gcp_path:
            _resolved_config, config_payload = self._read_credential_file(gcp_path)
            try:
                config = json.loads(config_payload.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError) as exc:
                raise TerraformError("GCP_WIF_CONFIG_INVALID", "Google workload identity configuration must be valid JSON") from exc
            if not isinstance(config, dict) or config.get("type") != "external_account":
                raise TerraformError("GCP_WIF_CONFIG_REQUIRED", "Only Google external_account Workload Identity Federation configuration is accepted")
            audience = config.get("audience")
            if not isinstance(audience, str) or not audience.startswith("//iam.googleapis.com/"):
                raise TerraformError("GCP_WIF_CONFIG_INVALID", "Google Workload Identity Federation audience must target Google IAM")
            if config.get("subject_token_type") != "urn:ietf:params:oauth:token-type:jwt":
                raise TerraformError("GCP_WIF_CONFIG_INVALID", "Google workload identity must use a JWT subject token")
            token_url = config.get("token_url", "https://sts.googleapis.com/v1/token")
            if token_url != "https://sts.googleapis.com/v1/token":
                raise TerraformError("GCP_WIF_TOKEN_ENDPOINT_REJECTED", "Google workload identity token exchange must use the official Google STS endpoint")
            impersonation_url = config.get("service_account_impersonation_url")
            if impersonation_url is not None:
                parsed_impersonation = urllib.parse.urlparse(str(impersonation_url))
                if (parsed_impersonation.scheme != "https" or parsed_impersonation.hostname != "iamcredentials.googleapis.com"
                        or not parsed_impersonation.path.startswith("/v1/projects/-/serviceAccounts/")):
                    raise TerraformError("GCP_WIF_IMPERSONATION_ENDPOINT_REJECTED", "Google service-account impersonation must use the official IAM Credentials endpoint")
            credential_source = config.get("credential_source")
            if not isinstance(credential_source, dict):
                raise TerraformError("GCP_WIF_SOURCE_UNSUPPORTED", "Google workload identity must use a file-based subject token source")
            if set(credential_source) - {"file", "format"}:
                raise TerraformError("GCP_WIF_SOURCE_UNSUPPORTED", "URL, executable and unknown subject-token sources are disabled in isolated execution")
            source_file = credential_source.get("file")
            if not isinstance(source_file, str) or not source_file:
                raise TerraformError("GCP_WIF_SOURCE_UNSUPPORTED", "Google workload identity must reference a subject token file")
            _token_path, token_payload = self._read_credential_file(source_file)
            token_format = credential_source.get("format")
            if token_format is not None and (not isinstance(token_format, dict) or token_format.get("type") not in {"text", "json"}):
                raise TerraformError("GCP_WIF_SOURCE_UNSUPPORTED", "Google subject-token file format must be text or JSON")
            secret_data["gcp-subject-token"] = self._b64(token_payload)
            config["credential_source"] = {**credential_source, "file": f"{self.mount_path}/gcp-subject-token"}
            secret_data["gcp-external-account.json"] = self._b64(
                json.dumps(config, separators=(",", ":"), sort_keys=True).encode("utf-8")
            )
            replacement_map[gcp_path] = f"{self.mount_path}/gcp-external-account.json"
            rewritten["GOOGLE_APPLICATION_CREDENTIALS"] = f"{self.mount_path}/gcp-external-account.json"

        for key, value in rewritten.items():
            if not isinstance(value, str) or "\x00" in value or len(value) > 16 * 1024:
                raise TerraformError("CREDENTIAL_ENVIRONMENT_REJECTED", "Terraform environment value is invalid or too large")
            secret_data[f"env-{key.lower().replace('_', '-')}"] = self._b64(value.encode("utf-8"))

        # Azure's remote-state backend also stores the projected token path in
        # backend.hcl. Rewrite only exact, already-validated file-path strings.
        if replacement_map:
            # Backend configuration may hold a second Azure token path that is
            # intentionally not present in process environment variables.
            for candidate in workdir.iterdir():
                try:
                    metadata = candidate.lstat()
                    if not stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_size > 1024 * 1024:
                        continue
                    text = candidate.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue
                for raw_path in re.findall(r'"(/[^"\n]+)"', text):
                    if raw_path in replacement_map:
                        continue
                    try:
                        resolved = self._resolve_credential_file(raw_path)
                    except TerraformError:
                        continue
                    key = "azure-state-oidc-token" if "azure" in str(resolved).lower() else "gcp-subject-token-extra"
                    replacement_map[raw_path] = add_file(raw_path, key)

            for candidate in workdir.iterdir():
                try:
                    metadata = candidate.lstat()
                    if not stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode) or metadata.st_size > 1024 * 1024:
                        continue
                    raw = candidate.read_bytes()
                    if b"\x00" in raw:
                        continue
                    text = raw.decode("utf-8")
                    changed = text
                    for original, replacement in replacement_map.items():
                        changed = changed.replace(original, replacement)
                    if changed != text:
                        candidate.write_text(changed, encoding="utf-8")
                except UnicodeError:
                    continue

        if len(secret_data) == 0 or sum(len(value) for value in secret_data.values()) > 900 * 1024:
            raise TerraformError("CREDENTIAL_SECRET_SIZE", "Credential bundle is empty or exceeds the Kubernetes Secret size safety limit")
        from datetime import datetime, timedelta, timezone
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=int(ttl_seconds))).isoformat().replace("+00:00", "Z")
        return CredentialBundle(env=rewritten, secret_data=secret_data, expires_at=expires_at)
