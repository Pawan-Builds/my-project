from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import boto3

from app.config import Settings
from app.crypto import ArtifactCipher
from app.db import CloudTarget, ProvisioningStack


class TerraformError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class AssumedCredentials:
    access_key: str
    secret_key: str
    session_token: str
    account_id: str


TEMPLATES = {
    "private_s3_bucket": {
        "version": "0.9.0", "provider": "aws", "file": "private_s3_bucket.tf",
        "output_keys": ["bucket_name", "bucket_arn"],
        "description": "Private, versioned S3 bucket with public access blocked and server-side encryption.",
    },
    "private_ecr_repository": {
        "version": "0.9.0", "provider": "aws", "file": "private_ecr_repository.tf",
        "output_keys": ["repository_url", "repository_arn"],
        "description": "ECR repository with immutable tags, scan-on-push and AES-256 encryption.",
    },
    "secure_azure_storage_account": {
        "version": "0.15.0", "provider": "azure", "file": "secure_azure_storage_account.tf",
        "output_keys": ["storage_account_id", "storage_account_name", "primary_blob_endpoint"],
        "description": "Azure StorageV2 account with HTTPS-only, TLS 1.2+, shared-key access disabled and anonymous blob access disabled.",
    },
    "azure_container_registry": {
        "version": "0.15.0", "provider": "azure", "file": "azure_container_registry.tf",
        "output_keys": ["registry_id", "registry_name", "login_server"],
        "description": "Azure Container Registry with the admin account disabled and managed-identity authentication.",
    },
    "secure_gcp_storage_bucket": {
        "version": "0.16.0", "provider": "gcp", "file": "secure_gcp_storage_bucket.tf",
        "output_keys": ["bucket_name", "bucket_url"],
        "description": "Google Cloud Storage bucket with uniform bucket-level access, public access prevention and object versioning.",
    },
    "gcp_artifact_registry": {
        "version": "0.16.0", "provider": "gcp", "file": "gcp_artifact_registry.tf",
        "output_keys": ["repository_id", "repository_url"],
        "description": "IAM-restricted Docker Artifact Registry repository with immutable image tags.",
    },
}


def validate_template_inputs(template_key: str, inputs: dict[str, Any]) -> dict[str, str]:
    if template_key == "private_s3_bucket":
        if set(inputs) != {"bucket_name"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "private_s3_bucket accepts only bucket_name")
        value = str(inputs["bucket_name"]).strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", value) or ".." in value or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "bucket_name must be a valid S3 bucket name")
        if not value.startswith("byoc-"):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "bucket_name must start with byoc- to stay inside the sandbox IAM permission boundary")
        return {"bucket_name": value}
    if template_key == "private_ecr_repository":
        if set(inputs) != {"repository_name"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "private_ecr_repository accepts only repository_name")
        value = str(inputs["repository_name"]).strip()
        if len(value) > 256 or not re.fullmatch(r"[a-z0-9]+(?:[._/-][a-z0-9]+)*", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "repository_name must use lowercase ECR name characters")
        if not value.startswith("byoc-"):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "repository_name must start with byoc- to stay inside the sandbox IAM permission boundary")
        return {"repository_name": value}
    if template_key == "secure_azure_storage_account":
        if set(inputs) != {"storage_account_name"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "secure_azure_storage_account accepts only storage_account_name")
        value = str(inputs["storage_account_name"]).strip().lower()
        if not re.fullmatch(r"byoc[a-z0-9]{3,20}", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "storage_account_name must be 6–24 lowercase letters/digits and start with byoc")
        return {"storage_account_name": value}
    if template_key == "azure_container_registry":
        if set(inputs) != {"registry_name"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "azure_container_registry accepts only registry_name")
        value = str(inputs["registry_name"]).strip().lower()
        if not re.fullmatch(r"byoc[a-z0-9]{3,46}", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "registry_name must be 7–50 lowercase letters/digits and start with byoc")
        return {"registry_name": value}
    if template_key == "secure_gcp_storage_bucket":
        if set(inputs) != {"bucket_name"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "secure_gcp_storage_bucket accepts only bucket_name")
        value = str(inputs["bucket_name"]).strip().lower()
        if (not re.fullmatch(r"byoc-[a-z0-9][a-z0-9._-]{1,56}[a-z0-9]", value)
                or any(item in value for item in ("..", ".-", "-."))
                or value.startswith("goog") or "google" in value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "bucket_name must be a globally unique 8–63 character GCS name beginning byoc- and obey GCS naming restrictions")
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "GCS bucket name cannot be formatted as an IP address")
        return {"bucket_name": value}
    if template_key == "gcp_artifact_registry":
        if set(inputs) != {"repository_id"}:
            raise TerraformError("INVALID_TEMPLATE_INPUT", "gcp_artifact_registry accepts only repository_id")
        value = str(inputs["repository_id"]).strip().lower()
        if not re.fullmatch(r"byoc-[a-z][a-z0-9-]{0,56}[a-z0-9]", value):
            raise TerraformError("INVALID_TEMPLATE_INPUT", "repository_id must start with byoc- and be at most 63 lowercase Artifact Registry ID characters")
        return {"repository_id": value}
    raise TerraformError("TEMPLATE_NOT_SUPPORTED", "The selected template is not enabled in this release")


class AwsRoleProvider:
    def __init__(self, settings: Settings, cipher: ArtifactCipher):
        self.settings = settings
        self.cipher = cipher

    def assume(self, target: CloudTarget) -> AssumedCredentials:
        external_id = self.cipher.decrypt(target.external_id_ciphertext).decode("utf-8")
        try:
            # Use the worker's short-lived platform identity (SSO-derived for local
            # development, workload role in hosted deployments) to assume the
            # customer target role. No customer access keys are stored by BYOC.
            platform_session = boto3.Session()
            sts = platform_session.client("sts", region_name=target.region)
            response = sts.assume_role(
                RoleArn=target.role_arn,
                RoleSessionName=f"byoc-prov-{target.id[:12]}",
                ExternalId=external_id,
                DurationSeconds=3600,
            )
            credentials = response["Credentials"]
            assumed_session = boto3.Session(
                aws_access_key_id=credentials["AccessKeyId"],
                aws_secret_access_key=credentials["SecretAccessKey"],
                aws_session_token=credentials["SessionToken"],
                region_name=target.region,
            )
            identity = assumed_session.client("sts").get_caller_identity()
            account_id = identity.get("Account", "")
            if account_id != target.account_id:
                raise TerraformError("ACCOUNT_MISMATCH", "Assumed AWS role account does not match the registered target")
            self._verify_state_backend(assumed_session, target)
            return AssumedCredentials(
                credentials["AccessKeyId"], credentials["SecretAccessKey"],
                credentials["SessionToken"], account_id,
            )
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError("AWS_ASSUME_ROLE_FAILED", "Could not assume the configured AWS provisioning role") from exc


    @staticmethod
    def _verify_state_backend(session: boto3.Session, target: CloudTarget) -> None:
        """Require a usable, versioned, private, encrypted customer S3 state bucket."""
        try:
            s3 = session.client("s3", region_name=target.region)
            s3.head_bucket(Bucket=target.state_bucket)
            location = s3.get_bucket_location(Bucket=target.state_bucket).get("LocationConstraint")
            actual_region = location or "us-east-1"
            if actual_region != target.region:
                raise TerraformError("STATE_BUCKET_REGION_MISMATCH", "The Terraform state bucket must be in the registered target region")

            versioning = s3.get_bucket_versioning(Bucket=target.state_bucket)
            if versioning.get("Status") != "Enabled":
                raise TerraformError("STATE_BUCKET_VERSIONING_REQUIRED", "Enable versioning on the customer-owned Terraform state bucket")

            public_access = s3.get_public_access_block(Bucket=target.state_bucket).get("PublicAccessBlockConfiguration", {})
            required = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
            if not all(public_access.get(key) is True for key in required):
                raise TerraformError("STATE_BUCKET_PUBLIC_ACCESS", "Enable all four S3 Block Public Access settings on the Terraform state bucket")

            encryption = s3.get_bucket_encryption(Bucket=target.state_bucket).get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
            algorithms = {
                rule.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm")
                for rule in encryption
            }
            if not algorithms.intersection({"AES256", "aws:kms"}):
                raise TerraformError("STATE_BUCKET_ENCRYPTION_REQUIRED", "Enable default SSE-S3 or SSE-KMS encryption on the Terraform state bucket")
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError(
                "STATE_BUCKET_PREFLIGHT_FAILED",
                "The assumed AWS role cannot verify the state bucket; check its region, versioning, Block Public Access, encryption and IAM permissions",
            ) from exc



@dataclass
class AzureWorkloadCredentials:
    account_id: str
    tenant_id: str
    client_id: str
    token_file_path: str
    state_tenant_id: str
    state_client_id: str
    state_token_file_path: str


class AzureWorkloadIdentityProvider:
    """Verifies a Lighthouse-delegated subscription and a separately authorized Blob state backend.

    Azure Lighthouse grants ARM management-plane access only. The customer must separately
    grant Storage Blob Data Contributor to the state workload identity on the state container.
    No client secret, storage key or SAS token is accepted or persisted.
    """

    def __init__(self, settings: Settings):
        self.settings = settings

    def _credential(self, *, tenant_id: str, client_id: str, token_file: str):
        if not tenant_id:
            raise TerraformError("AZURE_WORKLOAD_IDENTITY_INCOMPLETE", "Azure tenant ID is required")
        try:
            if self.settings.azure_auth_mode == "azure_cli":
                from azure.identity import AzureCliCredential
                return AzureCliCredential(tenant_id=tenant_id)
            if not client_id or not token_file:
                raise TerraformError("AZURE_WORKLOAD_IDENTITY_INCOMPLETE", "Azure workload identity configuration is incomplete")
            token_path = Path(token_file)
            if not token_path.is_file() or not os.access(token_path, os.R_OK):
                raise TerraformError("AZURE_FEDERATED_TOKEN_UNAVAILABLE", "Azure federated token file is not mounted/readable by the worker")
            from azure.identity import WorkloadIdentityCredential
            return WorkloadIdentityCredential(tenant_id=tenant_id, client_id=client_id, token_file_path=token_file)
        except ImportError as exc:
            raise TerraformError("AZURE_SDK_UNAVAILABLE", "Azure Identity SDK is not installed in the provisioning worker") from exc

    def assume(self, target: CloudTarget) -> AzureWorkloadCredentials:
        if target.provider != "azure":
            raise TerraformError("PROVIDER_MISMATCH", "Azure identity provider received a non-Azure target")
        if not target.tenant_id or not target.resource_group_name or not target.state_resource_group or not target.state_container or not target.state_tenant_id or not (target.state_subscription_id or target.account_id):
            raise TerraformError("AZURE_TARGET_INCOMPLETE", "Azure target is missing tenant, resource group or state backend configuration")
        if self.settings.azure_auth_mode == "workload_identity" and not target.state_client_id:
            raise TerraformError("AZURE_TARGET_INCOMPLETE", "Azure workload identity mode requires a state identity client ID")
        platform_credential = self._credential(
            tenant_id=self.settings.azure_managing_tenant_id,
            client_id=self.settings.azure_client_id,
            token_file=self.settings.azure_federated_token_file,
        )
        state_token_file = self.settings.azure_state_federated_token_file or self.settings.azure_federated_token_file
        state_credential = self._credential(
            tenant_id=target.state_tenant_id,
            client_id=target.state_client_id,
            token_file=state_token_file,
        )
        blob = None
        try:
            import httpx
            token = platform_credential.get_token("https://management.azure.com/.default").token
            response = httpx.get(
                f"https://management.azure.com/subscriptions/{target.account_id}/resourceGroups/{target.resource_group_name}?api-version=2021-04-01",
                headers={"Authorization": f"Bearer {token}"}, timeout=20.0,
            )
            if response.status_code in {401, 403}:
                raise TerraformError("AZURE_LIGHTHOUSE_ACCESS_DENIED", "The BYOC managing-tenant identity is not authorized through Azure Lighthouse for the registered resource group")
            if response.status_code == 404:
                raise TerraformError("AZURE_RESOURCE_GROUP_NOT_FOUND", "The delegated Azure resource group was not found in the registered subscription")
            response.raise_for_status()
            resource_group = response.json()
            actual_id = str(resource_group.get("id", "")).rstrip("/").lower()
            expected_id = f"/subscriptions/{target.account_id}/resourcegroups/{target.resource_group_name}".lower()
            if actual_id != expected_id:
                raise TerraformError("AZURE_RESOURCE_GROUP_MISMATCH", "Azure Resource Manager did not confirm the registered delegated resource group")
            state_token = state_credential.get_token("https://storage.azure.com/.default")
            from azure.storage.blob import BlobServiceClient
            blob = BlobServiceClient(
                account_url=f"https://{target.state_bucket}.blob.core.windows.net",
                credential=state_credential,
            )
            blob.get_container_client(target.state_container).get_container_properties()
            if not state_token.token:
                raise TerraformError("AZURE_STATE_AUTH_FAILED", "Azure state workload identity did not return a storage token")
            return AzureWorkloadCredentials(
                account_id=target.account_id,
                tenant_id=self.settings.azure_managing_tenant_id,
                client_id=self.settings.azure_client_id,
                token_file_path=self.settings.azure_federated_token_file,
                state_tenant_id=target.state_tenant_id,
                state_client_id=target.state_client_id,
                state_token_file_path=state_token_file,
            )
        except TerraformError:
            raise
        except Exception as exc:
            code = getattr(exc, "status_code", None)
            if code in {401, 403}:
                raise TerraformError("AZURE_STATE_ACCESS_DENIED", "The state identity needs direct Storage Blob Data Contributor access to the configured container") from exc
            raise TerraformError("AZURE_TARGET_VERIFICATION_FAILED", "Azure delegated resource group or customer-owned Blob state backend verification failed") from exc
        finally:
            if blob is not None:
                try:
                    blob.close()
                except Exception:
                    pass
            for credential in (platform_credential, state_credential):
                try:
                    credential.close()
                except Exception:
                    pass


@dataclass
class GCPWorkloadCredentials:
    account_id: str
    project_id: str
    target_service_account_email: str
    state_project_id: str
    state_service_account_email: str
    target_credentials: Any
    state_credentials: Any
    source_credentials: Any = None

    def close(self) -> None:
        # Keep the base WIF/ADC source alive until both impersonated clients have
        # completed the job; otherwise refreshes after token expiry can fail.
        for credential in (self.target_credentials, self.state_credentials, self.source_credentials):
            try:
                close = getattr(credential, "close", None)
                if callable(close):
                    close()
            except Exception:
                pass


class GCPWorkloadIdentityProvider:
    """Uses ADC/Workload Identity Federation and per-customer service-account impersonation.

    Credential configuration files contain federation metadata, not service-account private
    keys. Customer target and GCS state access are performed through separate service accounts.
    """

    def __init__(self, settings: Settings):
        self.settings = settings

    def _source_credentials(self):
        if not self.settings.gcp_credentials_file:
            raise TerraformError("GCP_CREDENTIALS_NOT_CONFIGURED", "GOOGLE_APPLICATION_CREDENTIALS is not configured")
        path = Path(self.settings.gcp_credentials_file)
        if not path.is_file() or not os.access(path, os.R_OK):
            raise TerraformError("GCP_CREDENTIALS_UNAVAILABLE", "The Google ADC or Workload Identity credential configuration is not readable by the worker")
        try:
            import json
            info = json.loads(path.read_text(encoding="utf-8"))
            if info.get("type") == "service_account":
                raise TerraformError("GCP_SERVICE_ACCOUNT_KEY_REJECTED", "Service-account private-key JSON is not accepted; use Workload Identity Federation")
            if self.settings.gcp_auth_mode == "workload_identity" and info.get("type") != "external_account":
                raise TerraformError("GCP_WIF_CONFIG_REQUIRED", "Production GCP credentials must be an external_account Workload Identity Federation configuration")
            if info.get("service_account_impersonation_url"):
                raise TerraformError(
                    "GCP_DOUBLE_IMPERSONATION_CONFIG",
                    "Do not embed service-account impersonation in the external_account file; BYOC separately impersonates the target and state service accounts.",
                )
            import google.auth
            credentials, _ = google.auth.load_credentials_from_file(
                str(path), scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            return credentials
        except TerraformError:
            raise
        except ImportError as exc:
            raise TerraformError("GCP_SDK_UNAVAILABLE", "google-auth is not installed in the provisioning worker") from exc
        except Exception as exc:
            raise TerraformError("GCP_CREDENTIALS_INVALID", "Google Workload Identity credential configuration could not be loaded") from exc

    @staticmethod
    def _state_bucket_belongs_to_project(state_project: dict[str, Any], bucket: Any) -> bool:
        project_number = str(state_project.get("projectNumber") or "")
        bucket_project_number = str(getattr(bucket, "project_number", "") or "")
        return bool(project_number and bucket_project_number and secrets.compare_digest(project_number, bucket_project_number))

    @staticmethod
    def _impersonate(source_credentials, service_account_email: str):
        try:
            from google.auth import impersonated_credentials
            from google.auth.transport.requests import Request
            credentials = impersonated_credentials.Credentials(
                source_credentials=source_credentials,
                target_principal=service_account_email,
                target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
                lifetime=3600,
            )
            credentials.refresh(Request())
            return credentials
        except Exception as exc:
            raise TerraformError(
                "GCP_SERVICE_ACCOUNT_IMPERSONATION_FAILED",
                "The federated BYOC identity could not impersonate the configured customer service account; check Workload Identity User/Token Creator bindings and IAM Credentials API",
            ) from exc

    def assume(self, target: CloudTarget) -> GCPWorkloadCredentials:
        if target.provider != "gcp":
            raise TerraformError("PROVIDER_MISMATCH", "GCP identity provider received a non-GCP target")
        if not target.gcp_service_account_email or not target.gcp_state_service_account_email or not target.gcp_state_project_id:
            raise TerraformError("GCP_TARGET_INCOMPLETE", "GCP target is missing target/state service-account or state project configuration")
        source = self._source_credentials()
        target_credentials = state_credentials = None
        handed_off = False
        session = None
        state_session = None
        storage_client = None
        try:
            target_credentials = self._impersonate(source, target.gcp_service_account_email)
            state_credentials = self._impersonate(source, target.gcp_state_service_account_email)
            from google.auth.transport.requests import AuthorizedSession
            session = AuthorizedSession(target_credentials)
            project_response = session.get(
                f"https://cloudresourcemanager.googleapis.com/v3/projects/{target.account_id}", timeout=20
            )
            if project_response.status_code in {401, 403}:
                raise TerraformError("GCP_PROJECT_ACCESS_DENIED", "The target service account cannot inspect the registered Google Cloud project")
            if project_response.status_code == 404:
                raise TerraformError("GCP_PROJECT_NOT_FOUND", "The registered Google Cloud project ID was not found")
            project_response.raise_for_status()
            project = project_response.json()
            if project.get("projectId") != target.account_id or project.get("state") != "ACTIVE":
                raise TerraformError("GCP_PROJECT_MISMATCH", "Google Cloud project identity or ACTIVE state does not match the registered target")

            for service in ("storage.googleapis.com", "artifactregistry.googleapis.com", "cloudresourcemanager.googleapis.com"):
                response = session.get(
                    f"https://serviceusage.googleapis.com/v1/projects/{target.account_id}/services/{service}", timeout=20
                )
                if response.status_code in {401, 403}:
                    raise TerraformError("GCP_SERVICE_USAGE_ACCESS_DENIED", "The target identity cannot verify required Google Cloud APIs")
                response.raise_for_status()
                if response.json().get("state") != "ENABLED":
                    raise TerraformError("GCP_REQUIRED_API_DISABLED", f"Enable {service} in the customer project before provisioning")

            state_session = AuthorizedSession(state_credentials)
            state_project_response = state_session.get(
                f"https://cloudresourcemanager.googleapis.com/v3/projects/{target.gcp_state_project_id}", timeout=20
            )
            if state_project_response.status_code in {401, 403}:
                raise TerraformError("GCP_STATE_PROJECT_ACCESS_DENIED", "The state service account cannot inspect the registered GCS state project")
            if state_project_response.status_code == 404:
                raise TerraformError("GCP_STATE_PROJECT_NOT_FOUND", "The configured GCS state project was not found")
            state_project_response.raise_for_status()
            state_project = state_project_response.json()
            if state_project.get("projectId") != target.gcp_state_project_id or state_project.get("state") != "ACTIVE":
                raise TerraformError("GCP_STATE_PROJECT_MISMATCH", "The registered GCS state project identity or ACTIVE state is invalid")

            from google.cloud import storage
            storage_client = storage.Client(project=target.gcp_state_project_id, credentials=state_credentials)
            bucket = storage_client.get_bucket(target.state_bucket)
            bucket.reload()
            if not self._state_bucket_belongs_to_project(state_project, bucket):
                raise TerraformError("GCP_STATE_BUCKET_PROJECT_MISMATCH", "The configured GCS state bucket does not belong to the registered state project")
            if bucket.versioning_enabled is not True:
                raise TerraformError("GCP_STATE_VERSIONING_REQUIRED", "Enable Object Versioning on the customer-owned GCS state bucket")
            iam_config = bucket.iam_configuration
            if not getattr(iam_config, "uniform_bucket_level_access_enabled", False):
                raise TerraformError("GCP_STATE_UNIFORM_ACCESS_REQUIRED", "Enable uniform bucket-level access on the GCS state bucket")
            if getattr(iam_config, "public_access_prevention", "") != "enforced":
                raise TerraformError("GCP_STATE_PUBLIC_ACCESS_REQUIRED", "Set public access prevention to enforced on the GCS state bucket")
            # Exercise list permission under the registered state prefix before queuing Terraform.
            next(storage_client.list_blobs(bucket, prefix=target.state_key_prefix.rstrip("/") + "/", max_results=1), None)
            result = GCPWorkloadCredentials(
                account_id=target.account_id,
                project_id=target.account_id,
                target_service_account_email=target.gcp_service_account_email,
                state_project_id=target.gcp_state_project_id,
                state_service_account_email=target.gcp_state_service_account_email,
                target_credentials=target_credentials,
                state_credentials=state_credentials,
                source_credentials=source,
            )
            handed_off = True
            return result
        except TerraformError:
            raise
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code in {401, 403}:
                raise TerraformError("GCP_STATE_ACCESS_DENIED", "The GCP state service account needs Storage Object Admin on the configured state bucket") from exc
            raise TerraformError("GCP_TARGET_VERIFICATION_FAILED", "Google Cloud project, required APIs or customer-owned GCS state backend verification failed") from exc
        finally:
            if storage_client is not None:
                try:
                    storage_client.close()
                except Exception:
                    pass
            if state_session is not None:
                try:
                    state_session.close()
                except Exception:
                    pass
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass
            if not handed_off:
                for credential in (target_credentials, state_credentials, source):
                    try:
                        close = getattr(credential, "close", None)
                        if callable(close):
                            close()
                    except Exception:
                        pass


class MultiCloudRoleProvider:
    def __init__(self, settings: Settings, cipher: ArtifactCipher):
        self.aws = AwsRoleProvider(settings, cipher)
        self.azure = AzureWorkloadIdentityProvider(settings)
        self.gcp = GCPWorkloadIdentityProvider(settings)

    def assume(self, target: CloudTarget):
        if target.provider == "aws":
            return self.aws.assume(target)
        if target.provider == "azure":
            if not self.azure.settings.azure_enabled:
                raise TerraformError("AZURE_PROVISIONING_DISABLED", "Azure managed provisioning is disabled by PROVISIONING_AZURE_ENABLED")
            return self.azure.assume(target)
        if target.provider == "gcp":
            if not self.gcp.settings.gcp_enabled:
                raise TerraformError("GCP_PROVISIONING_DISABLED", "GCP managed provisioning is disabled by PROVISIONING_GCP_ENABLED")
            return self.gcp.assume(target)
        raise TerraformError("PROVIDER_NOT_SUPPORTED", "This cloud provider is not enabled for managed provisioning")


def _redact(value: str) -> str:
    value = re.sub(r"(?i)(access[_ -]?key|secret|token|password)(\s*[=:]\s*)[^\s,;]+", r"\1\2[REDACTED]", value)
    value = re.sub(r"AKIA[0-9A-Z]{16}", "[REDACTED_AWS_KEY]", value)
    return value[-2500:]


class TerraformExecutor:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _azure_environment(self, target: CloudTarget, credentials: AzureWorkloadCredentials, workdir: Path) -> dict[str, str]:
        home = workdir / ".home"
        tmp = workdir / ".tmp"
        home.mkdir(mode=0o700)
        tmp.mkdir(mode=0o700)
        # Azure CLI auth must see the developer's logged-in az profile. Workload
        # identity jobs keep an isolated HOME and only read the projected token file.
        effective_home = os.path.expanduser("~") if self.settings.azure_auth_mode == "azure_cli" else str(home)
        env = {
            "PATH": os.getenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
            "HOME": effective_home, "TMPDIR": str(tmp), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "ARM_TENANT_ID": credentials.tenant_id,
            "ARM_SUBSCRIPTION_ID": target.account_id,
            "ARM_USE_OIDC": "true" if self.settings.azure_auth_mode == "workload_identity" else "false",
            "ARM_USE_CLI": "true" if self.settings.azure_auth_mode == "azure_cli" else "false",
            "ARM_USE_MSI": "false",
            "ARM_USE_AZUREAD": "true",
            "ARM_SKIP_PROVIDER_REGISTRATION": "true",
            "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "TF_CLI_ARGS": "", "TF_LOG": "off", "CHECKPOINT_DISABLE": "1",
        }
        if self.settings.azure_auth_mode == "workload_identity":
            env["ARM_CLIENT_ID"] = credentials.client_id
            # Terraform's azurerm provider reads the OIDC assertion file on each
            # worker process. Each plan/apply job gets a fresh Terraform process.
            env["ARM_OIDC_TOKEN_FILE_PATH"] = credentials.token_file_path
        return env

    def _prepare_azure(self, target: CloudTarget, stack: ProvisioningStack, credentials: AzureWorkloadCredentials) -> tuple[Path, dict[str, str]]:
        root = Path(self.settings.terraform_work_root)
        root.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix=f"{stack.id}-", dir=str(root)))
        spec = TEMPLATES[stack.template_key]
        template_text = (Path(__file__).parent / "templates" / spec["file"]).read_text(encoding="utf-8")
        if self.settings.azure_auth_mode == "azure_cli":
            # Match whitespace variants in the pinned Azure templates.
            template_text = re.sub(
                r"(?m)^\s*use_oidc\s*=\s*true\s*$",
                "  use_cli = true",
                template_text,
            )
        (workdir / "main.tf").write_text(template_text, encoding="utf-8")
        backend = {
            "resource_group_name": target.state_resource_group,
            "storage_account_name": target.state_bucket,
            "container_name": target.state_container,
            "key": stack.state_key,
            "subscription_id": target.state_subscription_id or target.account_id,
            "tenant_id": credentials.state_tenant_id,
            "use_oidc": self.settings.azure_auth_mode == "workload_identity",
            "use_cli": self.settings.azure_auth_mode == "azure_cli",
            "use_azuread_auth": True,
        }
        if self.settings.azure_auth_mode == "workload_identity":
            backend["client_id"] = credentials.state_client_id
            backend["oidc_token_file_path"] = credentials.state_token_file_path
        (workdir / "backend.hcl").write_text("\n".join(f"{key} = {json.dumps(value)}" for key, value in backend.items()) + "\n", encoding="utf-8")
        values = {
            **stack.inputs_json,
            "subscription_id": target.account_id,
            "managing_tenant_id": credentials.tenant_id,
            "resource_group_name": target.resource_group_name,
            "location": target.region,
            "platform_tags": {
                "managed-by": "byoc-platform",
                "byoc-organization-id": hashlib.sha256(target.organization_id.encode()).hexdigest()[:16],
                "byoc-stack-id": stack.id,
                "byoc-template-version": stack.template_version,
            },
        }
        (workdir / "terraform.tfvars.json").write_text(json.dumps(values, sort_keys=True), encoding="utf-8")
        return workdir, self._azure_environment(target, credentials, workdir)

    def _azure_plan(self, target: CloudTarget, stack: ProvisioningStack, credentials: AzureWorkloadCredentials, timeout: int) -> tuple[bytes, dict[str, Any]]:
        workdir, env = self._prepare_azure(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            self._run(["plan", "-input=false", "-no-color", "-lock-timeout=5m", "-out=tfplan"], workdir, env, timeout)
            plan_bytes = (workdir / "tfplan").read_bytes()
            parsed = json.loads(self._run(["show", "-json", "tfplan"], workdir, env, timeout))
            changes, blocked = [], []
            for item in parsed.get("resource_changes", []):
                actions = item.get("change", {}).get("actions", [])
                address = str(item.get("address", ""))[:255]
                changes.append({"address": address, "actions": actions})
                if actions not in ([], ["no-op"], ["create"]):
                    blocked.append(address)
            summary = {
                "provider": "azure", "subscription_id": target.account_id,
                "resource_changes": changes,
                "create_count": sum(1 for item in changes if item["actions"] == ["create"]),
                "no_op_count": sum(1 for item in changes if item["actions"] in ([], ["no-op"])),
                "blocked_addresses": sorted(set(blocked)),
                "terraform_version": parsed.get("terraform_version", "unknown"),
                "format_version": parsed.get("format_version", "unknown"),
                "applyable": not blocked and any(item["actions"] == ["create"] for item in changes),
            }
            if blocked:
                raise TerraformError("UNSAFE_PLAN", "Azure plan contains updates, replacements or deletions; this release only permits create-only plans")
            if not summary["applyable"]:
                raise TerraformError("EMPTY_PLAN", "Azure plan contains no new resources to create")
            return plan_bytes, summary
        except json.JSONDecodeError as exc:
            raise TerraformError("INVALID_TERRAFORM_PLAN", "Terraform returned an unreadable Azure plan summary") from exc
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _azure_safe_outputs(self, workdir: Path, env: dict[str, str], stack: ProvisioningStack, timeout: int) -> dict[str, str]:
        try:
            payload = json.loads(self._run(["output", "-json"], workdir, env, timeout) or "{}")
        except json.JSONDecodeError as exc:
            raise TerraformError("TERRAFORM_OUTPUT_INVALID", "Terraform returned an invalid Azure output document") from exc
        result = {}
        for key in TEMPLATES[stack.template_key]["output_keys"]:
            item = payload.get(key)
            if not isinstance(item, dict) or item.get("sensitive") is True or not isinstance(item.get("value"), str) or not item.get("value"):
                raise TerraformError("TERRAFORM_OUTPUT_MISSING", "A required non-sensitive Azure output is missing")
            result[key] = item["value"]
        return result

    def _verify_azure_resource(self, target: CloudTarget, stack: ProvisioningStack, credentials: AzureWorkloadCredentials, outputs: dict[str, str]) -> None:
        credential = None
        try:
            import httpx
            credential = AzureWorkloadIdentityProvider(self.settings)._credential(
                tenant_id=credentials.tenant_id,
                client_id=credentials.client_id,
                token_file=credentials.token_file_path,
            )
            token = credential.get_token("https://management.azure.com/.default").token
            if stack.template_key == "secure_azure_storage_account":
                name = outputs["storage_account_name"]
                provider_path = f"providers/Microsoft.Storage/storageAccounts/{name}"
                api_version = "2023-05-01"
            elif stack.template_key == "azure_container_registry":
                name = outputs["registry_name"]
                provider_path = f"providers/Microsoft.ContainerRegistry/registries/{name}"
                api_version = "2023-07-01"
            else:
                raise TerraformError("TEMPLATE_NOT_SUPPORTED", "Azure resource verification is not implemented for this template")
            url = f"https://management.azure.com/subscriptions/{target.account_id}/resourceGroups/{target.resource_group_name}/{provider_path}?api-version={api_version}"
            response = httpx.get(url, headers={"Authorization": f"Bearer {token}"}, timeout=20.0)
            response.raise_for_status()
            resource = response.json()
            properties = resource.get("properties", {})
            if stack.template_key == "secure_azure_storage_account":
                if properties.get("allowBlobPublicAccess") is not False:
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Storage allows anonymous blob access")
                if properties.get("supportsHttpsTrafficOnly") is not True or properties.get("minimumTlsVersion") != "TLS1_2":
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Storage HTTPS/TLS requirements were not confirmed")
                if properties.get("allowSharedKeyAccess") is not False:
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Storage shared-key access is enabled")
                if properties.get("publicNetworkAccess") != "Disabled":
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Storage public network access must be disabled")
            else:
                if properties.get("adminUserEnabled") is not False:
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Container Registry admin account must be disabled")
                if properties.get("publicNetworkAccess") != "Disabled":
                    raise TerraformError("AZURE_RESOURCE_POLICY_FAILED", "Azure Container Registry public network access must be disabled")
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError("AZURE_POST_APPLY_VERIFICATION_FAILED", "Azure Resource Manager did not confirm the approved resource security configuration") from exc
        finally:
            if credential is not None:
                try:
                    credential.close()
                except Exception:
                    pass

    def _azure_apply(self, target: CloudTarget, stack: ProvisioningStack, credentials: AzureWorkloadCredentials, encrypted_plan: str, cipher: ArtifactCipher, timeout: int, expected_sha256: str) -> dict[str, Any]:
        workdir, env = self._prepare_azure(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            plan_bytes = cipher.decrypt(encrypted_plan)
            if not secrets.compare_digest(hashlib.sha256(plan_bytes).hexdigest(), expected_sha256):
                raise TerraformError("PLAN_HASH_MISMATCH", "Decrypted Azure saved plan does not match the approved SHA-256 digest")
            (workdir / "approved.tfplan").write_bytes(plan_bytes)
            self._run(["apply", "-input=false", "-no-color", "-lock-timeout=5m", "approved.tfplan"], workdir, env, timeout)
            outputs = self._azure_safe_outputs(workdir, env, stack, timeout)
            self._verify_azure_resource(target, stack, credentials, outputs)
            return {"verified": True, "outputs": outputs}
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _gcp_environment(self, target: CloudTarget, credentials: GCPWorkloadCredentials, workdir: Path) -> dict[str, str]:
        home = workdir / ".home"
        tmp = workdir / ".tmp"
        home.mkdir(mode=0o700)
        tmp.mkdir(mode=0o700)
        env = {
            "PATH": os.getenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
            "HOME": str(home), "TMPDIR": str(tmp), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "GOOGLE_APPLICATION_CREDENTIALS": self.settings.gcp_credentials_file,
            "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "TF_CLI_ARGS": "", "TF_LOG": "off", "CHECKPOINT_DISABLE": "1",
        }
        return env

    def _prepare_gcp(self, target: CloudTarget, stack: ProvisioningStack, credentials: GCPWorkloadCredentials) -> tuple[Path, dict[str, str]]:
        root = Path(self.settings.terraform_work_root)
        root.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix=f"{stack.id}-", dir=str(root)))
        spec = TEMPLATES[stack.template_key]
        template_text = (Path(__file__).parent / "templates" / spec["file"]).read_text(encoding="utf-8")
        (workdir / "main.tf").write_text(template_text, encoding="utf-8")
        backend = {
            "bucket": target.state_bucket,
            # GCS stores the default workspace at <prefix>/default.tfstate.
            # Use the stack's tenant-scoped parent path, not an arbitrary object key.
            "prefix": stack.state_key.rsplit("/", 1)[0],
            "impersonate_service_account": credentials.state_service_account_email,
        }
        (workdir / "backend.hcl").write_text(
            "\n".join(f"{key} = {json.dumps(value)}" for key, value in backend.items()) + "\n",
            encoding="utf-8",
        )
        values = {
            **stack.inputs_json,
            "project_id": target.account_id,
            "region": target.region,
            "target_service_account_email": credentials.target_service_account_email,
            "platform_labels": {
                "managed-by": "byoc-platform",
                "byoc-organization-id": hashlib.sha256(target.organization_id.encode()).hexdigest()[:16],
                "byoc-stack-id": stack.id,
                "byoc-template-version": stack.template_version,
            },
        }
        (workdir / "terraform.tfvars.json").write_text(json.dumps(values, sort_keys=True), encoding="utf-8")
        return workdir, self._gcp_environment(target, credentials, workdir)

    def _gcp_plan(self, target: CloudTarget, stack: ProvisioningStack, credentials: GCPWorkloadCredentials, timeout: int) -> tuple[bytes, dict[str, Any]]:
        workdir, env = self._prepare_gcp(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            self._run(["plan", "-input=false", "-no-color", "-lock-timeout=5m", "-out=tfplan"], workdir, env, timeout)
            plan_bytes = (workdir / "tfplan").read_bytes()
            parsed = json.loads(self._run(["show", "-json", "tfplan"], workdir, env, timeout))
            changes, blocked = [], []
            for item in parsed.get("resource_changes", []):
                actions = item.get("change", {}).get("actions", [])
                address = str(item.get("address", ""))[:255]
                changes.append({"address": address, "actions": actions})
                if actions not in ([], ["no-op"], ["create"]):
                    blocked.append(address)
            summary = {
                "provider": "gcp", "project_id": target.account_id,
                "resource_changes": changes,
                "create_count": sum(1 for item in changes if item["actions"] == ["create"]),
                "no_op_count": sum(1 for item in changes if item["actions"] in ([], ["no-op"])),
                "blocked_addresses": sorted(set(blocked)),
                "terraform_version": parsed.get("terraform_version", "unknown"),
                "format_version": parsed.get("format_version", "unknown"),
                "applyable": not blocked and any(item["actions"] == ["create"] for item in changes),
            }
            if blocked:
                raise TerraformError("UNSAFE_PLAN", "GCP plan contains updates, replacements or deletions; v0.16 only permits create-only plans")
            if not summary["applyable"]:
                raise TerraformError("EMPTY_PLAN", "GCP plan contains no new resources to create")
            return plan_bytes, summary
        except json.JSONDecodeError as exc:
            raise TerraformError("INVALID_TERRAFORM_PLAN", "Terraform returned an unreadable GCP plan summary") from exc
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _gcp_safe_outputs(self, workdir: Path, env: dict[str, str], stack: ProvisioningStack, timeout: int) -> dict[str, str]:
        try:
            payload = json.loads(self._run(["output", "-json"], workdir, env, timeout) or "{}")
        except json.JSONDecodeError as exc:
            raise TerraformError("TERRAFORM_OUTPUT_INVALID", "Terraform returned an invalid GCP output document") from exc
        result = {}
        for key in TEMPLATES[stack.template_key]["output_keys"]:
            item = payload.get(key)
            if not isinstance(item, dict) or item.get("sensitive") is True or not isinstance(item.get("value"), str) or not item.get("value"):
                raise TerraformError("TERRAFORM_OUTPUT_MISSING", "A required non-sensitive GCP output is missing")
            result[key] = item["value"]
        return result

    def _verify_gcp_resource(self, target: CloudTarget, stack: ProvisioningStack, credentials: GCPWorkloadCredentials, outputs: dict[str, str]) -> None:
        session = None
        try:
            from google.auth.transport.requests import AuthorizedSession
            session = AuthorizedSession(credentials.target_credentials)
            if stack.template_key == "secure_gcp_storage_bucket":
                name = outputs["bucket_name"]
                response = session.get(
                    f"https://storage.googleapis.com/storage/v1/b/{name}?fields=name,location,versioning,iamConfiguration,publicAccessPrevention",
                    timeout=20,
                )
                response.raise_for_status()
                bucket = response.json()
                if bucket.get("versioning", {}).get("enabled") is not True:
                    raise TerraformError("GCP_RESOURCE_POLICY_FAILED", "GCS object versioning is not enabled")
                if bucket.get("iamConfiguration", {}).get("uniformBucketLevelAccess", {}).get("enabled") is not True:
                    raise TerraformError("GCP_RESOURCE_POLICY_FAILED", "GCS uniform bucket-level access is not enabled")
                if bucket.get("publicAccessPrevention") != "enforced":
                    raise TerraformError("GCP_RESOURCE_POLICY_FAILED", "GCS public access prevention is not enforced")
            elif stack.template_key == "gcp_artifact_registry":
                name = outputs["repository_id"]
                response = session.get(
                    f"https://artifactregistry.googleapis.com/v1/projects/{target.account_id}/locations/{target.region}/repositories/{name}",
                    timeout=20,
                )
                response.raise_for_status()
                repository = response.json()
                if repository.get("format") != "DOCKER":
                    raise TerraformError("GCP_RESOURCE_POLICY_FAILED", "Artifact Registry repository format is not Docker")
                if repository.get("dockerConfig", {}).get("immutableTags") is not True:
                    raise TerraformError("GCP_RESOURCE_POLICY_FAILED", "Artifact Registry immutable tags are not enabled")
            else:
                raise TerraformError("TEMPLATE_NOT_SUPPORTED", "GCP resource verification is not implemented for this template")
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError("GCP_POST_APPLY_VERIFICATION_FAILED", "Google Cloud APIs did not confirm the provisioned resource security configuration") from exc
        finally:
            if session is not None:
                try:
                    session.close()
                except Exception:
                    pass

    def _gcp_apply(self, target: CloudTarget, stack: ProvisioningStack, credentials: GCPWorkloadCredentials, encrypted_plan: str, cipher: ArtifactCipher, timeout: int, expected_sha256: str) -> dict[str, Any]:
        workdir, env = self._prepare_gcp(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            plan_bytes = cipher.decrypt(encrypted_plan)
            if not secrets.compare_digest(hashlib.sha256(plan_bytes).hexdigest(), expected_sha256):
                raise TerraformError("PLAN_HASH_MISMATCH", "Decrypted GCP saved plan does not match the approved SHA-256 digest")
            (workdir / "approved.tfplan").write_bytes(plan_bytes)
            self._run(["apply", "-input=false", "-no-color", "-lock-timeout=5m", "approved.tfplan"], workdir, env, timeout)
            outputs = self._gcp_safe_outputs(workdir, env, stack, timeout)
            self._verify_gcp_resource(target, stack, credentials, outputs)
            return {"verified": True, "outputs": outputs}
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _run(self, args: list[str], cwd: Path, env: dict[str, str], timeout: int) -> str:
        binary = shutil.which(self.settings.terraform_bin)
        if not binary:
            raise TerraformError("TERRAFORM_NOT_INSTALLED", "Terraform CLI is not installed in the provisioning worker")
        process = None
        try:
            process = subprocess.Popen(
                [binary, *args], cwd=str(cwd), env=env, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                # Terraform may start provider-plugin child processes. Kill the
                # whole job process group so timed-out plugins cannot outlive it.
                try:
                    if os.name == "posix":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except ProcessLookupError:
                    pass
                process.communicate()
                raise TerraformError("TERRAFORM_TIMEOUT", "Terraform operation exceeded its configured time limit") from exc
        except TerraformError:
            raise
        except OSError as exc:
            raise TerraformError("TERRAFORM_EXECUTION_FAILED", "Terraform could not be started") from exc
        if process.returncode != 0:
            raise TerraformError("TERRAFORM_COMMAND_FAILED", _redact(output or "Terraform command failed"))
        return output or ""

    def _environment(self, target: CloudTarget, credentials: AssumedCredentials, workdir: Path) -> dict[str, str]:
        # Do not inherit platform environment variables (DATABASE_URL, internal
        # service keys, encryption keys, or host AWS profiles) into Terraform.
        home = workdir / ".home"
        tmp = workdir / ".tmp"
        home.mkdir(mode=0o700)
        tmp.mkdir(mode=0o700)
        return {
            "PATH": os.getenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"),
            "HOME": str(home),
            "TMPDIR": str(tmp),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "AWS_ACCESS_KEY_ID": credentials.access_key,
            "AWS_SECRET_ACCESS_KEY": credentials.secret_key,
            "AWS_SESSION_TOKEN": credentials.session_token,
            "AWS_DEFAULT_REGION": target.region,
            "AWS_REGION": target.region,
            "AWS_EC2_METADATA_DISABLED": "true",
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "TF_CLI_ARGS": "",
            "TF_LOG": "off",
            "CHECKPOINT_DISABLE": "1",
        }

    def _prepare(self, target: CloudTarget, stack: ProvisioningStack, credentials: AssumedCredentials) -> tuple[Path, dict[str, str]]:
        root = Path(self.settings.terraform_work_root)
        root.mkdir(parents=True, exist_ok=True)
        workdir = Path(tempfile.mkdtemp(prefix=f"{stack.id}-", dir=str(root)))
        template = TEMPLATES[stack.template_key]
        source = Path(__file__).parent / "templates" / template["file"]
        shutil.copyfile(source, workdir / "main.tf")
        state_key = stack.state_key
        (workdir / "backend.hcl").write_text(
            "bucket = " + json.dumps(target.state_bucket) + "\n"
            "key = " + json.dumps(state_key) + "\n"
            "region = " + json.dumps(target.region) + "\n"
            "encrypt = true\n"
            "use_lockfile = true\n",
            encoding="utf-8",
        )
        values = {
            **stack.inputs_json,
            "aws_region": target.region,
            "platform_tags": {
                "managed-by": "byoc-platform",
                "byoc-organization-id": hashlib.sha256(target.organization_id.encode()).hexdigest()[:16],
                "byoc-stack-id": stack.id,
                "byoc-template-version": stack.template_version,
            },
        }
        (workdir / "terraform.tfvars.json").write_text(json.dumps(values, sort_keys=True), encoding="utf-8")
        return workdir, self._environment(target, credentials, workdir)

    def _init(self, workdir: Path, env: dict[str, str], timeout: int) -> None:
        self._run(["init", "-input=false", "-no-color", "-backend-config=backend.hcl"], workdir, env, timeout)
        self._run(["validate", "-no-color"], workdir, env, timeout)

    def plan(self, target: CloudTarget, stack: ProvisioningStack, credentials, timeout: int) -> tuple[bytes, dict[str, Any]]:
        if target.provider == "azure":
            return self._azure_plan(target, stack, credentials, timeout)
        if target.provider == "gcp":
            return self._gcp_plan(target, stack, credentials, timeout)
        if target.provider != "aws":
            raise TerraformError("PROVIDER_NOT_SUPPORTED", "Provider is not enabled for managed provisioning")
        workdir, env = self._prepare(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            self._run(["plan", "-input=false", "-no-color", "-lock-timeout=5m", "-out=tfplan"], workdir, env, timeout)
            plan_bytes = (workdir / "tfplan").read_bytes()
            show = self._run(["show", "-json", "tfplan"], workdir, env, timeout)
            try:
                parsed = json.loads(show)
            except json.JSONDecodeError as exc:
                raise TerraformError("INVALID_TERRAFORM_PLAN", "Terraform returned an unreadable plan summary") from exc
            changes = []
            blocked = []
            for item in parsed.get("resource_changes", []):
                actions = item.get("change", {}).get("actions", [])
                changes.append({"address": str(item.get("address", ""))[:255], "actions": actions})
                if any(action in {"delete", "update", "replace", "forget", "create_before_destroy"} for action in actions):
                    blocked.append(item.get("address", "unknown"))
                if actions not in ([], ["no-op"], ["create"]):
                    blocked.append(item.get("address", "unknown"))
            summary = {
                "resource_changes": changes,
                "create_count": sum(1 for x in changes if x["actions"] == ["create"]),
                "no_op_count": sum(1 for x in changes if x["actions"] in ([], ["no-op"])),
                "blocked_addresses": sorted(set(blocked)),
                "terraform_version": parsed.get("terraform_version", "unknown"),
                "format_version": parsed.get("format_version", "unknown"),
                "applyable": not blocked and any(x["actions"] == ["create"] for x in changes),
            }
            if blocked:
                raise TerraformError("UNSAFE_PLAN", "The generated plan includes updates, replacements or deletions; v0.9 only permits create-only plans")
            if not summary["applyable"]:
                raise TerraformError("EMPTY_PLAN", "The generated plan contains no new resources to create")
            return plan_bytes, summary
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def drift_scan(self, target: CloudTarget, stack: ProvisioningStack, credentials, timeout: int) -> dict[str, Any]:
        """Run a Terraform refresh-only plan. This reads provider state and does not apply or persist remote state."""
        if target.provider == "azure":
            workdir, env = self._prepare_azure(target, stack, credentials)
        elif target.provider == "gcp":
            workdir, env = self._prepare_gcp(target, stack, credentials)
        elif target.provider == "aws":
            workdir, env = self._prepare(target, stack, credentials)
        else:
            raise TerraformError("PROVIDER_NOT_SUPPORTED", "Drift assessment is not enabled for this cloud provider")
        binary = shutil.which(self.settings.terraform_bin)
        if not binary:
            shutil.rmtree(workdir, ignore_errors=True)
            raise TerraformError("TERRAFORM_NOT_INSTALLED", "Terraform CLI is not installed in the provisioning worker")
        try:
            self._init(workdir, env, timeout)
            command = [binary, "plan", "-refresh-only", "-detailed-exitcode", "-input=false", "-no-color", "-lock-timeout=5m", "-out=drift.tfplan"]
            process = None
            try:
                process = subprocess.Popen(
                    command, cwd=str(workdir), env=env, text=True,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    start_new_session=(os.name == "posix"),
                )
                try:
                    output, _ = process.communicate(timeout=timeout)
                except subprocess.TimeoutExpired as exc:
                    try:
                        if os.name == "posix":
                            os.killpg(process.pid, signal.SIGKILL)
                        else:
                            process.kill()
                    except ProcessLookupError:
                        pass
                    process.communicate()
                    raise TerraformError("DRIFT_SCAN_TIMEOUT", "Terraform drift assessment exceeded its configured time limit") from exc
            except TerraformError:
                raise
            except OSError as exc:
                raise TerraformError("TERRAFORM_EXECUTION_FAILED", "Terraform drift assessment could not be started") from exc
            # detailed-exitcode: 0=no diff, 2=diff, 1=error. Other codes are failures.
            if process.returncode not in {0, 2}:
                raise TerraformError("DRIFT_SCAN_FAILED", _redact(output or "Terraform refresh-only plan failed"))
            shown = self._run(["show", "-json", "drift.tfplan"], workdir, env, timeout)
            try:
                parsed = json.loads(shown)
            except json.JSONDecodeError as exc:
                raise TerraformError("DRIFT_PLAN_INVALID", "Terraform returned an unreadable refresh-only plan") from exc
            from app.governance import safe_drift_items
            items = safe_drift_items(parsed)
            return {
                "status": "drift_detected" if items else "no_drift",
                "drift_count": len(items),
                "resource_drift": items[:1000],
                "terraform_version": str(parsed.get("terraform_version", "unknown"))[:32],
                "format_version": str(parsed.get("format_version", "unknown"))[:32],
                "refresh_only": True,
                "read_only": True,
            }
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _read_safe_outputs(self, workdir: Path, env: dict[str, str], stack: ProvisioningStack, timeout: int) -> dict[str, str]:
        raw = self._run(["output", "-json"], workdir, env, timeout)
        try:
            payload = json.loads(raw or "{}")
        except json.JSONDecodeError as exc:
            raise TerraformError("TERRAFORM_OUTPUT_INVALID", "Terraform returned an invalid output document") from exc
        safe: dict[str, str] = {}
        for key in TEMPLATES[stack.template_key]["output_keys"]:
            item = payload.get(key)
            if not isinstance(item, dict) or item.get("sensitive") is True:
                raise TerraformError("TERRAFORM_OUTPUT_MISSING", "A required non-sensitive Terraform output is missing")
            value = item.get("value")
            if not isinstance(value, str) or not value:
                raise TerraformError("TERRAFORM_OUTPUT_INVALID", "A required Terraform output has an invalid value")
            safe[key] = value
        return safe

    def _verify_created_resource(
        self, target: CloudTarget, stack: ProvisioningStack,
        credentials: AssumedCredentials, outputs: dict[str, str],
    ) -> None:
        session = boto3.Session(
            aws_access_key_id=credentials.access_key,
            aws_secret_access_key=credentials.secret_key,
            aws_session_token=credentials.session_token,
            region_name=target.region,
        )
        try:
            if stack.template_key == "private_s3_bucket":
                bucket = outputs["bucket_name"]
                s3 = session.client("s3", region_name=target.region)
                s3.head_bucket(Bucket=bucket)
                pab = s3.get_public_access_block(Bucket=bucket).get("PublicAccessBlockConfiguration", {})
                required = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
                if not all(pab.get(key) is True for key in required):
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "S3 bucket public-access controls do not match the approved template")
                if s3.get_bucket_versioning(Bucket=bucket).get("Status") != "Enabled":
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "S3 bucket versioning is not enabled")
                encryption = s3.get_bucket_encryption(Bucket=bucket).get("ServerSideEncryptionConfiguration", {}).get("Rules", [])
                algorithms = {r.get("ApplyServerSideEncryptionByDefault", {}).get("SSEAlgorithm") for r in encryption}
                if "AES256" not in algorithms and "aws:kms" not in algorithms:
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "S3 bucket default encryption was not confirmed")
                ownership = s3.get_bucket_ownership_controls(Bucket=bucket).get("OwnershipControls", {}).get("Rules", [])
                if not any(r.get("ObjectOwnership") == "BucketOwnerEnforced" for r in ownership):
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "S3 bucket ownership controls were not confirmed")
            elif stack.template_key == "private_ecr_repository":
                repository_name = stack.inputs_json["repository_name"]
                ecr = session.client("ecr", region_name=target.region)
                items = ecr.describe_repositories(repositoryNames=[repository_name]).get("repositories", [])
                if len(items) != 1:
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "ECR repository was not found after apply")
                repository = items[0]
                if repository.get("imageTagMutability") != "IMMUTABLE":
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "ECR image tags are not immutable")
                if repository.get("imageScanningConfiguration", {}).get("scanOnPush") is not True:
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "ECR scan-on-push is not enabled")
                if repository.get("encryptionConfiguration", {}).get("encryptionType") != "AES256":
                    raise TerraformError("RESOURCE_VERIFICATION_FAILED", "ECR repository encryption was not confirmed")
            else:
                raise TerraformError("TEMPLATE_NOT_SUPPORTED", "Post-apply verification is not implemented for this template")
        except TerraformError:
            raise
        except Exception as exc:
            raise TerraformError(
                "POST_APPLY_VERIFICATION_FAILED",
                "AWS did not confirm that the created resource matches the approved security configuration",
            ) from exc

    def apply(self, target: CloudTarget, stack: ProvisioningStack, credentials, encrypted_plan: str, cipher: ArtifactCipher, timeout: int, expected_sha256: str) -> dict[str, Any]:
        if target.provider == "azure":
            return self._azure_apply(target, stack, credentials, encrypted_plan, cipher, timeout, expected_sha256)
        if target.provider == "gcp":
            return self._gcp_apply(target, stack, credentials, encrypted_plan, cipher, timeout, expected_sha256)
        if target.provider != "aws":
            raise TerraformError("PROVIDER_NOT_SUPPORTED", "Provider is not enabled for managed provisioning")
        workdir, env = self._prepare(target, stack, credentials)
        try:
            self._init(workdir, env, timeout)
            plan_bytes = cipher.decrypt(encrypted_plan)
            actual_sha256 = hashlib.sha256(plan_bytes).hexdigest()
            if not secrets.compare_digest(actual_sha256, expected_sha256):
                raise TerraformError("PLAN_HASH_MISMATCH", "Decrypted saved plan does not match the approved SHA-256 digest")
            (workdir / "approved.tfplan").write_bytes(plan_bytes)
            self._run(["apply", "-input=false", "-no-color", "-lock-timeout=5m", "approved.tfplan"], workdir, env, timeout)
            outputs = self._read_safe_outputs(workdir, env, stack, timeout)
            # Do not mark the stack deployed until AWS APIs confirm the actual
            # resource and its required security controls. Any uncertainty is
            # routed to manual reconciliation by the worker.
            self._verify_created_resource(target, stack, credentials, outputs)
            return {"verified": True, "outputs": outputs}
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
