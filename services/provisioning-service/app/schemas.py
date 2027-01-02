from __future__ import annotations

from typing import Any, Literal
from decimal import Decimal
import ipaddress
import re
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TargetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    provider: Literal["aws", "azure", "gcp"] = "aws"
    account_id: str = Field(min_length=6, max_length=64)
    region: str = Field(min_length=2, max_length=32, pattern=r"^[a-z0-9-]+$")
    role_arn: str | None = Field(default=None, max_length=512)
    state_bucket: str = Field(min_length=3, max_length=222)
    state_key_prefix: str = Field(default="byoc", min_length=1, max_length=180, pattern=r"^[A-Za-z0-9/_-]+$")
    tenant_id: str | None = Field(default=None, max_length=64)
    resource_group_name: str | None = Field(default=None, max_length=90)
    state_resource_group: str | None = Field(default=None, max_length=90)
    state_container: str | None = Field(default=None, max_length=63)
    state_tenant_id: str | None = Field(default=None, max_length=64)
    state_subscription_id: str | None = Field(default=None, max_length=64)
    state_client_id: str | None = Field(default=None, max_length=64)
    gcp_service_account_email: str | None = Field(default=None, max_length=320)
    gcp_state_project_id: str | None = Field(default=None, max_length=64)
    gcp_state_service_account_email: str | None = Field(default=None, max_length=320)

    @field_validator("name", "state_bucket", "state_key_prefix")
    @classmethod
    def strip_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

    @model_validator(mode="after")
    def provider_fields(self):
        import uuid
        if self.provider == "aws":
            if not re.fullmatch(r"\d{12}", self.account_id):
                raise ValueError("AWS account_id must contain exactly 12 digits")
            if not self.role_arn or not re.fullmatch(r"arn:aws(?:-us-gov|-cn)?:iam::\d{12}:role/[A-Za-z0-9+=,.@_/-]{1,512}", self.role_arn):
                raise ValueError("AWS role_arn must be a valid IAM role ARN")
            if self.role_arn.split(":")[4] != self.account_id:
                raise ValueError("AWS role_arn account must match account_id")
            if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", self.state_bucket) or ".." in self.state_bucket or ".-" in self.state_bucket or "-." in self.state_bucket:
                raise ValueError("state_bucket must be a valid S3 bucket name")
            try:
                ipaddress.ip_address(self.state_bucket)
            except ValueError:
                pass
            else:
                raise ValueError("S3 bucket name cannot be formatted as an IP address")
        elif self.provider == "azure":
            try:
                uuid.UUID(self.account_id)
                uuid.UUID(self.tenant_id or "")
                uuid.UUID(self.state_tenant_id or "")
                uuid.UUID(self.state_subscription_id or self.account_id)
                if self.state_client_id:
                    uuid.UUID(self.state_client_id)
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError("Azure requires valid subscription_id (account_id), tenant_id, state_tenant_id and optional state identity UUIDs") from exc
            if self.role_arn:
                raise ValueError("Azure targets do not accept role_arn; use Azure Lighthouse delegation")
            if not re.fullmatch(r"[a-z0-9]{3,24}", self.state_bucket):
                raise ValueError("Azure state_bucket must be an Azure Storage Account name (3–24 lowercase letters/digits)")
            for field_name, value in (("resource_group_name", self.resource_group_name), ("state_resource_group", self.state_resource_group)):
                if not value or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._()\-]{0,89}", value):
                    raise ValueError(f"Azure {field_name} is required and must be a valid 1–90 character resource group name")
            if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])", self.state_container or "") or "--" in (self.state_container or ""):
                raise ValueError("Azure state_container must be 3–63 lowercase letters/digits/hyphens, begin/end alphanumeric, and contain no consecutive hyphens")
        elif self.provider == "gcp":
            if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", self.account_id):
                raise ValueError("GCP account_id must be a valid 6–30 character Google Cloud project ID")
            if (not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,220}[a-z0-9]", self.state_bucket)
                    or any(item in self.state_bucket for item in ("..", ".-", "-."))
                    or self.state_bucket.startswith("goog") or "google" in self.state_bucket):
                raise ValueError("state_bucket must be a valid GCS bucket name (3–222 lowercase characters)")
            try:
                ipaddress.ip_address(self.state_bucket)
            except ValueError:
                pass
            else:
                raise ValueError("GCS bucket name cannot be formatted as an IP address")
            project_id = self.gcp_state_project_id or self.account_id
            if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project_id):
                raise ValueError("gcp_state_project_id must be a valid Google Cloud project ID")
            email_pattern = r"[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z][a-z0-9-]{4,28}[a-z0-9]\.iam\.gserviceaccount\.com"
            if not re.fullmatch(email_pattern, self.gcp_service_account_email or ""):
                raise ValueError("GCP requires a valid target gcp_service_account_email")
            if not re.fullmatch(email_pattern, self.gcp_state_service_account_email or ""):
                raise ValueError("GCP requires a separate gcp_state_service_account_email")
            if self.gcp_service_account_email == self.gcp_state_service_account_email:
                raise ValueError("GCP target and state service accounts must be separate identities")
            if self.gcp_service_account_email.rsplit("@", 1)[-1] != f"{self.account_id}.iam.gserviceaccount.com":
                raise ValueError("gcp_service_account_email must belong to the registered target project")
            if self.gcp_state_service_account_email.rsplit("@", 1)[-1] != f"{project_id}.iam.gserviceaccount.com":
                raise ValueError("gcp_state_service_account_email must belong to gcp_state_project_id")
            if any((self.role_arn, self.tenant_id, self.resource_group_name, self.state_resource_group, self.state_container, self.state_tenant_id, self.state_subscription_id, self.state_client_id)):
                raise ValueError("GCP targets cannot contain AWS or Azure-specific fields")
        return self


class StackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_id: str = Field(min_length=8, max_length=64)
    name: str = Field(min_length=2, max_length=120)
    template_key: Literal["private_s3_bucket", "private_ecr_repository", "secure_azure_storage_account", "azure_container_registry", "secure_gcp_storage_bucket", "gcp_artifact_registry"]
    inputs: dict[str, Any] = Field(default_factory=dict)


class PlanApprove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm_resource_actions: bool = Field(default=False)


class IdempotencyResponse(BaseModel):
    id: str
    status: str
    reused: bool = False


class GitHubPullRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository_id: str = Field(min_length=1, max_length=32, pattern=r"^\d+$")
    base_branch: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._/-]+$")


class CustomerDeliveryStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["running", "succeeded", "failed", "cancelled"]
    run_id: str = Field(min_length=1, max_length=20, pattern=r"^\d+$")
    run_attempt: int = Field(default=1, ge=1, le=100)
    run_url: str | None = Field(default=None, max_length=1000)
    commit_sha: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{40,64}$")
    summary: str | None = Field(default=None, max_length=1000)

    @field_validator("run_url")
    @classmethod
    def validate_run_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from urllib.parse import urlparse
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("run_url must be an HTTPS URL without embedded credentials")
        return value


class GovernancePolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: dict[str, Any]


class DriftScanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stack_id: str = Field(min_length=8, max_length=64)


class RemediationProposalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessment_id: str = Field(min_length=8, max_length=64)
    rationale: str = Field(min_length=12, max_length=1000)

    @field_validator("rationale")
    @classmethod
    def clean_rationale(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 12:
            raise ValueError("Rationale must contain at least 12 non-whitespace characters")
        return value


class RemediationProposalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accepted", "dismissed"]
    note: str | None = Field(default=None, max_length=500)


class ComplianceMonitorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stack_id: str = Field(min_length=8, max_length=64)
    interval_minutes: int = Field(default=60, ge=15, le=10080)
    enabled: bool = True


class ComplianceMonitorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interval_minutes: int | None = Field(default=None, ge=15, le=10080)
    enabled: bool | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.interval_minutes is None and self.enabled is None:
            raise ValueError("At least one of interval_minutes or enabled must be supplied")
        return self


class ComplianceAssessmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stack_id: str = Field(min_length=8, max_length=64)


class PlanCostReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    monthly_cost_delta: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    rationale: str = Field(min_length=12, max_length=500)
    confirm_customer_estimate: bool = Field(default=False)

    @field_validator("rationale")
    @classmethod
    def clean_cost_rationale(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 12:
            raise ValueError("Cost rationale must contain at least 12 non-whitespace characters")
        return value
