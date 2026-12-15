from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator, model_validator


class PipelineConfigInput(BaseModel):
    enabled: bool = True
    dockerfile_path: str = Field(default="Dockerfile", min_length=1, max_length=512)
    context_path: str = Field(default=".", min_length=1, max_length=512)
    test_target: str | None = Field(default=None, max_length=64)
    branches: list[str] = Field(default_factory=list, max_length=100)
    trigger_push: bool = True
    trigger_pull_request: bool = True
    registry_id: str | None = None

    @field_validator("dockerfile_path", "context_path")
    @classmethod
    def safe_repo_path(cls, value: str) -> str:
        value = value.strip().replace("\\", "/")
        if not value or value.startswith("/") or "\x00" in value:
            raise ValueError("Repository paths must be relative")
        parts = value.split("/")
        if any(part in {"", ".", ".."} for part in parts if value != "."):
            raise ValueError("Repository paths cannot contain empty, dot or parent segments")
        if any(part.startswith("-") for part in parts):
            raise ValueError("Repository paths cannot contain option-like segments")
        return value

    @field_validator("test_target")
    @classmethod
    def safe_test_target(cls, value: str | None) -> str | None:
        if value is None or value.strip() == "":
            return None
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", value):
            raise ValueError("Dockerfile test target must be a valid stage name")
        return value

    @field_validator("branches")
    @classmethod
    def clean_branches(cls, values: list[str]) -> list[str]:
        cleaned = []
        for value in values:
            value = value.strip()
            if not value or len(value) > 255 or value.startswith("-") or ".." in value or "\\" in value:
                raise ValueError("Invalid branch name")
            cleaned.append(value)
        return list(dict.fromkeys(cleaned))

    @model_validator(mode="after")
    def require_trigger(self):
        if self.enabled and not (self.trigger_push or self.trigger_pull_request):
            raise ValueError("At least one pipeline trigger must be enabled")
        return self


class RegistryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    registry_host: str = Field(min_length=3, max_length=255)
    repository_prefix: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=4096)


class ManualRunInput(BaseModel):
    branch: str | None = Field(default=None, min_length=1, max_length=255)


class GitHubBuildEvent(BaseModel):
    delivery_id: str = Field(min_length=1, max_length=128)
    organization_id: str = Field(min_length=3, max_length=128)
    repository_id: str = Field(min_length=1, max_length=32)
    repository_full_name: str = Field(min_length=3, max_length=512)
    event_type: str = Field(pattern="^(push|pull_request)$")
    action: str | None = Field(default=None, max_length=64)
    branch_name: str = Field(min_length=1, max_length=512)
    base_branch: str | None = Field(default=None, max_length=512)
    commit_sha: str = Field(pattern="^[0-9a-fA-F]{40,64}$")
    pull_request_number: int | None = Field(default=None, ge=1)
    head_repository_id: str | None = Field(default=None, max_length=32)
