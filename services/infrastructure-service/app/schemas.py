from __future__ import annotations

import re
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator


Provider = Literal["aws", "azure", "gcp"]
AgentType = Literal["docker_host", "kubernetes", "on_prem", "vm"]


class ConnectionCreate(BaseModel):
    provider: Provider
    name: str = Field(min_length=2, max_length=120)
    scope_id: str = Field(min_length=3, max_length=255)
    tenant_id: str | None = Field(default=None, max_length=128)
    role_arn: str | None = Field(default=None, max_length=512)
    regions: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Connection name is required")
        return value

    @field_validator("scope_id")
    @classmethod
    def clean_scope(cls, value: str) -> str:
        value = value.strip()
        if "\x00" in value:
            raise ValueError("Invalid scope")
        return value

    @model_validator(mode="after")
    def provider_fields(self):
        if self.provider == "aws":
            if not re.fullmatch(r"\d{12}", self.scope_id):
                raise ValueError("AWS scope_id must be the 12-digit account ID")
            if not self.role_arn or not re.fullmatch(r"arn:(aws|aws-us-gov|aws-cn):iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}", self.role_arn):
                raise ValueError("A valid customer IAM role ARN is required")
            if self.role_arn.split(":")[4] != self.scope_id:
                raise ValueError("The account ID in role_arn must match scope_id")
            for region in self.regions:
                if not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+-\d", region):
                    raise ValueError(f"Invalid AWS region: {region}")
        elif self.provider == "azure":
            if not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", self.scope_id):
                raise ValueError("Azure scope_id must be a subscription UUID")
            if not self.tenant_id or not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", self.tenant_id):
                raise ValueError("Azure tenant_id must be a tenant UUID")
            if self.role_arn is not None:
                raise ValueError("Azure does not use role_arn")
            if self.regions:
                raise ValueError("Azure Resource Graph query is subscription scoped; omit regions")
        elif self.provider == "gcp":
            if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", self.scope_id):
                raise ValueError("GCP scope_id must be a valid project ID")
            if self.tenant_id is not None or self.role_arn is not None:
                raise ValueError("GCP does not use tenant_id or role_arn in this integration")
            if self.regions:
                raise ValueError("Cloud Asset Inventory discovers project resources across locations; omit regions")
        return self


class DiscoveryRequest(BaseModel):
    refresh: bool = True


class AgentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    agent_type: AgentType

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Agent name is required")
        return value


class AgentEnroll(BaseModel):
    agent_id: str = Field(min_length=4, max_length=64)
    enrollment_token: str = Field(min_length=32, max_length=256)
    agent_version: str = Field(default="0.7.0", max_length=64)
    capabilities: list[str] = Field(default_factory=list, max_length=32)


class AgentHeartbeat(BaseModel):
    agent_version: str = Field(max_length=64)
    capabilities: list[str] = Field(default_factory=list, max_length=32)


class DiscoveredItem(BaseModel):
    provider: Literal["docker", "kubernetes", "onprem"] | None = None
    resource_type: str = Field(min_length=2, max_length=160)
    resource_id: str = Field(min_length=2, max_length=1024)
    name: str = Field(min_length=1, max_length=255)
    region: str | None = Field(default=None, max_length=128)
    location: str | None = Field(default=None, max_length=255)
    lifecycle_state: str | None = Field(default=None, max_length=64)
    tags: dict[str, str] = Field(default_factory=dict, max_length=40)
    metadata: dict[str, Any] = Field(default_factory=dict, max_length=24)

    @field_validator("resource_type", "resource_id", "name")
    @classmethod
    def no_control_chars(cls, value: str) -> str:
        if "\x00" in value or "\n" in value and len(value) < 3:
            raise ValueError("Invalid inventory value")
        return value.strip()


class AgentDiscoveryResult(BaseModel):
    succeeded: bool
    items: list[DiscoveredItem] = Field(default_factory=list, max_length=5000)
    capabilities: list[str] = Field(default_factory=list, max_length=32)
    agent_version: str = Field(default="0.7.0", max_length=64)
    error_code: str | None = Field(default=None, max_length=64)
    error_summary: str | None = Field(default=None, max_length=500)


class DiscoveryAgentJobClaim(BaseModel):
    wait_seconds: int = Field(default=0, ge=0, le=20)


class AdoptionAssessRequest(BaseModel):
    inventory_resource_ids: list[str] = Field(min_length=1, max_length=25)

    @field_validator("inventory_resource_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item or len(item) > 64 for item in normalized):
            raise ValueError("Inventory resource IDs must be non-empty and at most 64 characters")
        if len(set(normalized)) != len(normalized):
            raise ValueError("Duplicate inventory resource IDs are not allowed")
        return normalized


class AdoptionBundleCreate(AdoptionAssessRequest):
    state_backend_mode: Literal["existing", "s3"] = "existing"
    backend_bucket: str | None = Field(default=None, max_length=63)
    backend_key: str | None = Field(default=None, max_length=512)
    backend_region: str | None = Field(default=None, max_length=64)
    backend_kms_key_id: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def validate_backend(self):
        if self.state_backend_mode == "s3":
            bucket = self.backend_bucket or ""
            bucket_valid = (
                bool(re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket))
                and ".." not in bucket and ".-" not in bucket and "-." not in bucket
                and not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", bucket)
            )
            if not bucket_valid:
                raise ValueError("A valid S3 bucket name is required for S3 state mode")
            key = self.backend_key or ""
            segments = key.split("/")
            if (not key or key.startswith("/") or "\\" in key
                    or any(part in {"", ".", ".."} for part in segments)
                    or any(ord(char) < 32 or ord(char) == 127 for char in key)):
                raise ValueError("A safe, relative S3 state key is required")
            if not self.backend_region or not re.fullmatch(r"[a-z]{2}(?:-gov)?-[a-z]+-\d", self.backend_region):
                raise ValueError("A valid AWS region is required for the S3 state backend")
            if self.backend_kms_key_id:
                match = re.fullmatch(r"arn:(aws|aws-us-gov|aws-cn):kms:([a-z0-9-]+):(\d{12}):key/([A-Fa-f0-9-]+)", self.backend_kms_key_id)
                if not match:
                    raise ValueError("backend_kms_key_id must be a KMS key ARN")
                if match.group(2) != self.backend_region:
                    raise ValueError("The KMS key region must match the S3 backend region")
        elif any((self.backend_bucket, self.backend_key, self.backend_region, self.backend_kms_key_id)):
            raise ValueError("S3 backend fields must be omitted when using an existing customer backend")
        return self


class AdoptionImportedResource(BaseModel):
    address: str = Field(min_length=3, max_length=255)
    terraform_type: str = Field(min_length=3, max_length=128)
    remote_id: str = Field(min_length=1, max_length=1024)


class AdoptionImportReport(BaseModel):
    state_serial: int = Field(ge=0)
    backend_mode: Literal["existing", "s3"]
    source_commit: str | None = Field(default=None, max_length=64)
    resources: list[AdoptionImportedResource] = Field(min_length=1, max_length=25)

    @field_validator("source_commit")
    @classmethod
    def validate_commit(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[0-9a-fA-F]{7,64}", value):
            raise ValueError("source_commit must be a Git commit SHA")
        return value

    @model_validator(mode="after")
    def no_duplicate_addresses(self):
        addresses = [item.address for item in self.resources]
        if len(set(addresses)) != len(addresses):
            raise ValueError("Duplicate Terraform resource addresses are not allowed")
        return self
