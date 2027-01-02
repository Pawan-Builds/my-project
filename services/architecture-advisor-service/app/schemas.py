from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

CloudProvider = Literal["aws", "azure", "gcp"]
Runtime = Literal["docker", "compose", "managed-containers", "kubernetes", "helm"]
Database = Literal["postgresql", "mysql", "mongodb", "none"]
Environment = Literal["development", "staging", "production"]


class RecommendationRequest(BaseModel):
    org_id: str = Field(min_length=3, max_length=128)
    project_name: str = Field(min_length=2, max_length=80)
    application_description: str = Field(min_length=20, max_length=8000)
    cloud_provider: CloudProvider = "aws"
    region: str = Field(default="ap-south-1", min_length=2, max_length=64)
    environment: Environment = "production"
    expected_monthly_users: int = Field(default=1000, ge=1, le=100_000_000)
    monthly_budget_usd: float | None = Field(default=None, gt=0, le=10_000_000)
    database: Database = "postgresql"
    preferred_runtime: Runtime | None = None
    needs_high_availability: bool = False
    existing_infrastructure: bool = False


class CustomizeRequest(BaseModel):
    org_id: str = Field(min_length=3, max_length=128)
    project_name: str = Field(min_length=2, max_length=80)
    cloud_provider: CloudProvider
    region: str = Field(min_length=2, max_length=64)
    runtime: Runtime
    database: Database = "postgresql"
    environment: Environment = "production"
    replicas: int = Field(default=2, ge=1, le=100)
    needs_high_availability: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class ArchitectureDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: str = Field(min_length=3, max_length=128)
    project_name: str = Field(min_length=2, max_length=120)
    application_description: str = Field(min_length=20, max_length=8000)
    cloud_provider: CloudProvider
    region: str = Field(min_length=2, max_length=64)
    runtime: Runtime
    database: Database = "postgresql"
    environment: Environment = "production"
    expected_monthly_users: int = Field(default=1000, ge=1, le=100_000_000)
    monthly_budget: float | None = Field(default=None, gt=0, le=10_000_000)
    replicas: int = Field(default=2, ge=1, le=50)
    needs_high_availability: bool = False
    compute_vcpu: float = Field(default=1, gt=0, le=512)
    memory_gb: float = Field(default=2, gt=0, le=4096)
    storage_gb: float = Field(default=20, ge=0, le=10_000_000)
    monthly_egress_gb: float = Field(default=10, ge=0, le=10_000_000)
    backup_gb: float = Field(default=20, ge=0, le=10_000_000)
    source_catalog_item_id: str | None = Field(default=None, max_length=100)
    design_notes: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_runtime_capacity(self):
        if self.runtime in {"docker", "compose"} and self.replicas != 1:
            raise ValueError("Docker and Docker Compose starter designs must use one host replica")
        if self.needs_high_availability and self.replicas < 2:
            raise ValueError("High availability requires at least two replicas")
        return self


class CostEstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: str = Field(min_length=3, max_length=128)
    cloud_provider: CloudProvider
    region: str = Field(min_length=2, max_length=64)
    runtime: Runtime
    database: Database = "postgresql"
    environment: Environment = "production"
    replicas: int = Field(default=2, ge=1, le=50)
    compute_vcpu: float = Field(default=1, gt=0, le=512)
    memory_gb: float = Field(default=2, gt=0, le=4096)
    monthly_hours: int = Field(default=730, ge=1, le=744)
    storage_gb: float = Field(default=20, ge=0, le=10_000_000)
    monthly_egress_gb: float = Field(default=10, ge=0, le=10_000_000)
    backup_gb: float = Field(default=20, ge=0, le=10_000_000)

    @model_validator(mode="after")
    def validate_runtime_capacity(self):
        if self.runtime in {"docker", "compose"} and self.replicas != 1:
            raise ValueError("Docker and Docker Compose estimates must use one host replica")
        return self


class PricingRateInput(BaseModel):
    service_code: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9_.-]+$")
    unit: str = Field(min_length=2, max_length=40)
    amount: float = Field(ge=0, le=1_000_000_000)


class PricingSnapshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: CloudProvider
    region: str = Field(min_length=2, max_length=64)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    source_name: str = Field(min_length=2, max_length=120)
    source_url: HttpUrl
    effective_at: datetime
    rates: list[PricingRateInput] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_snapshot_metadata(self):
        keys = [(rate.service_code, rate.unit) for rate in self.rates]
        if len(keys) != len(set(keys)):
            raise ValueError("Pricing snapshot contains duplicate service_code/unit pairs")
        if self.source_url.scheme != "https":
            raise ValueError("Pricing source URL must use HTTPS")
        effective = self.effective_at
        if effective.tzinfo is None:
            effective = effective.replace(tzinfo=timezone.utc)
        if effective > datetime.now(effective.tzinfo):
            raise ValueError("Pricing snapshot effective_at cannot be in the future")
        return self


class ArchitectureVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    payload: ArchitectureDraftRequest
    change_note: str = Field(default="Updated architecture design", min_length=2, max_length=500)


class FinOpsBudgetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    name: str = Field(min_length=2, max_length=120)
    provider: CloudProvider
    account_id: str | None = Field(default=None, min_length=3, max_length=128)
    region: str | None = Field(default=None, min_length=2, max_length=64)
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    monthly_limit: Decimal = Field(gt=0, le=Decimal("1000000000000"))
    thresholds_pct: list[int] = Field(default_factory=lambda: [50, 80, 100], min_length=1, max_length=5)

    @model_validator(mode="after")
    def validate_thresholds(self):
        if any(value < 1 or value > 100 for value in self.thresholds_pct):
            raise ValueError("Budget thresholds must be between 1 and 100 percent")
        if len(set(self.thresholds_pct)) != len(self.thresholds_pct):
            raise ValueError("Budget thresholds must be unique")
        self.thresholds_pct = sorted(self.thresholds_pct)
        return self


class FinOpsBudgetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    monthly_limit: Decimal | None = Field(default=None, gt=0, le=Decimal("1000000000000"))
    thresholds_pct: list[int] | None = Field(default=None, min_length=1, max_length=5)
    active: bool | None = None

    @model_validator(mode="after")
    def validate_thresholds(self):
        if self.thresholds_pct is not None:
            if any(value < 1 or value > 100 for value in self.thresholds_pct):
                raise ValueError("Budget thresholds must be between 1 and 100 percent")
            if len(set(self.thresholds_pct)) != len(self.thresholds_pct):
                raise ValueError("Budget thresholds must be unique")
            self.thresholds_pct = sorted(self.thresholds_pct)
        return self


class FinOpsSpendLineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_code: str = Field(min_length=2, max_length=120, pattern=r"^[A-Za-z0-9_.:/ -]+$")
    amount: Decimal = Field(ge=Decimal("-1000000000000"), le=Decimal("1000000000000"))
    usage_quantity: Decimal | None = Field(default=None, ge=0, le=Decimal("1000000000000"))
    usage_unit: str | None = Field(default=None, max_length=64)
    tags: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def validate_tag_dimensions(self):
        for key, value in self.tags.items():
            if not key or len(key) > 64 or key != key.strip():
                raise ValueError("Spend tag keys must contain 1 to 64 characters without surrounding whitespace")
            if any(ord(char) < 32 or ord(char) == 127 for char in key):
                raise ValueError("Spend tag keys cannot contain control characters")
            if len(value) > 256:
                raise ValueError("Spend tag values cannot exceed 256 characters")
            if any(ord(char) < 32 or ord(char) == 127 for char in value):
                raise ValueError("Spend tag values cannot contain control characters")
        return self


class FinOpsDailySpendImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    provider: CloudProvider
    account_id: str = Field(min_length=3, max_length=128)
    region: str = Field(default="all", min_length=2, max_length=64)
    observed_on: date
    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    total_amount: Decimal = Field(ge=Decimal("-1000000000000"), le=Decimal("1000000000000"))
    source_name: str = Field(min_length=2, max_length=120)
    source_reference: str | None = Field(default=None, max_length=1000)
    line_items: list[FinOpsSpendLineInput] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_import(self):
        if self.observed_on > date.today():
            raise ValueError("Spend observation date cannot be in the future")
        if len({item.service_code for item in self.line_items}) != len(self.line_items):
            raise ValueError("Spend import contains duplicate service codes")
        # Line items must reconcile to the imported total within one cent.
        total = sum((item.amount for item in self.line_items), Decimal("0"))
        if abs(total - self.total_amount) > Decimal("0.01"):
            raise ValueError("Spend line items must reconcile to total_amount within 0.01")
        if self.source_reference is not None and self.source_reference and not self.source_reference.startswith("https://"):
            raise ValueError("source_reference must use HTTPS when provided")
        if self.provider == "aws" and not (self.account_id.isdigit() and len(self.account_id) == 12):
            raise ValueError("AWS account_id must contain exactly 12 digits")
        if self.provider == "azure":
            import re
            if not re.fullmatch(r"[0-9a-fA-F-]{36}", self.account_id):
                raise ValueError("Azure account_id must be a subscription UUID")
        if self.provider == "gcp":
            import re
            if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", self.account_id):
                raise ValueError("GCP account_id must be a valid project ID")
        return self


class FinOpsChangeImpactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    org_id: str = Field(min_length=3, max_length=128)
    provider: Literal["aws", "azure", "gcp"]
    account_id: str = Field(min_length=2, max_length=128)
    region: str = Field(min_length=2, max_length=64)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    monthly_cost_delta: Decimal = Field(gt=0, max_digits=18, decimal_places=4)
