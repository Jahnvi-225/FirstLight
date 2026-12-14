"""Schemas for project + integration endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, HttpUrl

Environment = Literal["production", "staging", "development", "other"]
IntegrationType = Literal["prometheus", "loki", "app_health", "github"]
AuthType = Literal["none", "bearer", "basic", "header"]
Profile = Literal["generic", "shoppulse"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    environment: Environment = "other"
    description: str = Field(default="", max_length=2000)
    profile: Profile = "generic"
    # Optional rich context: architecture, metrics.mappings, logs,
    # investigation. Missing sections are treated as unknown.
    context: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name is required")
        return v


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    environment: Environment | None = None
    description: str | None = Field(default=None, max_length=2000)
    profile: Profile | None = None
    context: dict[str, Any] | None = None


class IntegrationUpsert(BaseModel):
    """Create/update one integration for a project.

    credentials is an arbitrary dict (e.g. {"token": "..."} or
    {"username": "...", "password": "..."}); it is encrypted at rest and
    never returned by the API.
    """

    endpoint_url: str = Field(min_length=1, max_length=2000)
    auth_type: AuthType = "none"
    credentials: dict[str, Any] | None = None

    @field_validator("endpoint_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith(("http://", "https://")):
            raise ValueError("endpoint_url must start with http:// or https://")
        return v


class IntegrationTestRequest(BaseModel):
    endpoint_url: str | None = None  # if omitted, test the saved config
    auth_type: AuthType | None = None
    credentials: dict[str, Any] | None = None


class IntegrationResponse(BaseModel):
    id: int
    integration_type: str
    endpoint_url: str
    auth_type: str
    connection_status: str
    last_tested_at: float | None
    created_at: float
    updated_at: float
    # credentials intentionally absent - write-only


class ProjectResponse(BaseModel):
    id: str
    name: str
    environment: str
    description: str
    profile: str = "generic"
    context: dict[str, Any] = Field(default_factory=dict)
    created_at: float
    updated_at: float
    integrations: list[IntegrationResponse] = []
