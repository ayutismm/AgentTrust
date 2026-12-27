"""Strict Pydantic v2 request/response schemas (extra='forbid' on inputs)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionStartRequest(StrictModel):
    code: str = Field(min_length=4, max_length=128)
    operator_label: str = Field(default="local-operator", min_length=1, max_length=64)


class AgentRegisterRequest(StrictModel):
    owner_id: str = Field(min_length=1, max_length=64)
    role_template: Literal["analyst", "verifier", "reporter"]
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    capabilities: list[str] | None = None
    allowed_operations: list[str] | None = None
    denied_operations: list[str] | None = None
    availability: Literal["available", "busy"] = "available"


class AgentDisableRequest(StrictModel):
    reason: str = Field(default="Disabled by operator.", min_length=1, max_length=256)


class WeightsInput(StrictModel):
    cost: int = Field(ge=0, le=100)
    quality: int = Field(ge=0, le=100)
    speed: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def sum_to_100(self) -> "WeightsInput":
        total = self.cost + self.quality + self.speed
        if total != 100:
            raise ValueError(f"Weights must sum to 100 (got {total}).")
        return self


class TaskCreateRequest(StrictModel):
    dataset_id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=5, max_length=1000)
    weights: WeightsInput
    quality_floor: int = Field(default=0, ge=0, le=100)
    mode: Literal["mock", "live"] = "mock"
    creation_key: str | None = Field(default=None, min_length=1, max_length=128)


class TaskRevisionRequest(StrictModel):
    expected_revision: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=256)


class TaskCancelRequest(StrictModel):
    reason: str = Field(default="Cancelled by operator.", min_length=1, max_length=256)


class DiscoveryPreviewRequest(StrictModel):
    target_role: Literal["analyst", "verifier", "reporter"]
    task_id: str | None = Field(default=None, max_length=64)
    min_reputation: int = Field(default=40, ge=0, le=100)
    mandatory_capabilities: list[str] | None = None
    preferred_capabilities: list[str] | None = None
    required_operations: list[str] | None = None
    exclude_agent_ids: list[str] = Field(default_factory=list)


class LabRunRequest(StrictModel):
    scenario: Literal["impersonation", "fake-reviews", "bad-work"]


class SystemStopRequest(StrictModel):
    reason: str = Field(default="Emergency stop triggered by operator.", min_length=1, max_length=256)


class SystemResumeRequest(StrictModel):
    confirm: bool
    expected_epoch: int = Field(ge=1)
    reason: str = Field(default="Explicit human resume.", min_length=1, max_length=256)

    @field_validator("confirm")
    @classmethod
    def must_confirm(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Explicit confirmation (confirm=true) is required to resume.")
        return value


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str
    retryable: bool
    field_errors: dict[str, str] = Field(default_factory=dict)
    event_ref: str | None = None


class HealthResponse(BaseModel):
    status: str
    database: dict[str, Any]
    default_mode: str
    live_available: bool
    lab_enabled: bool
    stopped: bool
    epoch: int
    policy_version: str
