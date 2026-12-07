"""Pydantic schemas for monitoring connector requests/responses."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class PrometheusInstantQueryResponse(BaseModel):
    """Structured result of a Prometheus instant query."""

    status: Literal["success", "error"]
    data: dict[str, Any] | None = None
    error: str | None = None
    error_type: str | None = None
    warnings: list[str] | None = None


class PrometheusRangeQueryRequest(BaseModel):
    """Validated request body for a Prometheus range query."""

    query: str = Field(min_length=1, description="PromQL expression")
    start: float = Field(description="Range start, unix seconds")
    end: float = Field(description="Range end, unix seconds")
    step: str | float = Field(description="Query resolution step, e.g. '15s' or seconds")


class PrometheusRangeQueryResponse(BaseModel):
    """Structured result of a Prometheus range query."""

    status: Literal["success", "error"]
    data: dict[str, Any] | None = None
    error: str | None = None
    error_type: str | None = None
    warnings: list[str] | None = None


class ConnectorHealthResponse(BaseModel):
    """Health report for an external connector."""

    connector: str
    reachable: bool
    status_code: int | None = None
    latency_ms: float | None = None
    detail: str | None = None


class ConnectorErrorDetail(BaseModel):
    """Standard error envelope."""

    code: str
    message: str


class ConnectorErrorResponse(BaseModel):
    """Standard connector error response."""

    error: ConnectorErrorDetail
