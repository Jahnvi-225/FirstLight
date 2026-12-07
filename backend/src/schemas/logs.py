"""Pydantic schemas for Loki log connector requests/responses."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class LogEntry(BaseModel):
    """A single parsed log line with its stream labels and extracted fields."""

    timestamp: str | None = None
    line: str
    labels: dict[str, str] = Field(default_factory=dict)
    parsed_fields: dict[str, Any] | None = None


class LokiQueryRequest(BaseModel):
    """Validated request body for a Loki range query."""

    query: str = Field(min_length=1, description="LogQL expression")
    start: float = Field(description="Range start, unix seconds")
    end: float = Field(description="Range end, unix seconds")
    limit: int = Field(default=100, ge=1, le=1000, description="Max log lines to return")
    direction: Literal["forward", "backward"] = Field(
        default="backward", description="forward=oldest first, backward=newest first"
    )


class LokiQueryResponse(BaseModel):
    """Structured result of a Loki range query."""

    status: Literal["success", "error"]
    result_type: str | None = None
    entries: list[LogEntry] = Field(default_factory=list)
    stats: dict[str, Any] | None = None
    error: str | None = None
    error_type: str | None = None


class LokiHealthResponse(BaseModel):
    """Health report for the Loki connector."""

    connector: str
    reachable: bool
    status_code: int | None = None
    latency_ms: float | None = None
    detail: str | None = None


class LokiLabelsResponse(BaseModel):
    """Available Loki label names."""

    status: Literal["success", "error"]
    labels: list[str] = Field(default_factory=list)
    error: str | None = None


class LokiLabelValuesResponse(BaseModel):
    """Values for a single Loki label."""

    status: Literal["success", "error"]
    label: str
    values: list[str] = Field(default_factory=list)
    error: str | None = None
