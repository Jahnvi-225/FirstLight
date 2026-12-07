"""Pydantic schemas for the ShopPulse application connector."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class ApplicationHealthResponse(BaseModel):
    """ShopPulse /api/health payload (fields optional - shape may evolve)."""

    status: str | None = None
    service: str | None = None
    version: str | None = None
    build_id: str | None = None
    git_sha: str | None = None
    checks: dict[str, Any] | None = None
    http_status: int | None = None


class ApplicationReadinessResponse(BaseModel):
    """ShopPulse /health/ready payload."""

    status: str | None = None
    checks: dict[str, Any] | None = None
    http_status: int | None = None


class ApplicationLivenessResponse(BaseModel):
    """ShopPulse /health/live payload."""

    status: str | None = None
    version: str | None = None
    build_id: str | None = None
    git_sha: str | None = None
    http_status: int | None = None


class ApplicationBuildInfo(BaseModel):
    """Deployment/build identity extracted from health endpoints."""

    version: str | None = None
    build_id: str | None = None
    git_sha: str | None = None
    app_version_raw: str | None = None


class FaultScenario(BaseModel):
    """A predefined fault scenario from the catalog."""

    name: str
    description: str | None = None
    config_schema: dict[str, Any] = Field(default_factory=dict, alias="configSchema")
    example: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class ActiveFault(BaseModel):
    """An currently-active fault injection."""

    name: str
    config: dict[str, Any] = Field(default_factory=dict)
    activated_at: str | None = Field(default=None, alias="activatedAt")
    activated_by: str | None = Field(default=None, alias="activatedBy")
    expires_at: str | None = Field(default=None, alias="expiresAt")

    model_config = {"populate_by_name": True}


class FaultCatalogResponse(BaseModel):
    """GET /__demo/faults payload."""

    active: list[ActiveFault] = Field(default_factory=list)
    scenarios: list[FaultScenario] = Field(default_factory=list)
    notes: dict[str, Any] = Field(default_factory=dict)
