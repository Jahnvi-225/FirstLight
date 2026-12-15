"""Prometheus MCP tools - read-only PromQL queries."""

from __future__ import annotations

from typing import Any

from src.config.settings import get_settings
from src.connectors.errors import ConnectorError
from src.connectors.prometheus import (
    PrometheusAPIError,
    PrometheusConnector,
    PrometheusQueryError,
    PrometheusUnavailableError,
)
from src.mcp_server.server import mcp

_MAX_RANGE_SECONDS = 7 * 24 * 3600  # 7 days


def _make_connector() -> PrometheusConnector:
    from src.mcp_server.context import current_project

    cfg = current_project()
    settings = get_settings()
    return PrometheusConnector(
        base_url=(cfg.prometheus_url if cfg else "") or settings.prometheus_url,
        timeout_seconds=settings.http_timeout_seconds,
        token=(cfg.prometheus_token if cfg else "") or "",
    )


def _err(exc: ConnectorError) -> dict[str, Any]:
    if isinstance(exc, PrometheusQueryError):
        code = "INVALID_QUERY"
    elif isinstance(exc, PrometheusUnavailableError):
        code = "PROMETHEUS_UNAVAILABLE"
    elif isinstance(exc, PrometheusAPIError):
        code = "PROMETHEUS_API_ERROR"
    else:
        code = "CONNECTOR_ERROR"
    return {"status": "error", "error": {"code": code, "message": str(exc)}}


@mcp.tool(
    name="prometheus_query",
    description=(
        "Run an instant PromQL query against Prometheus. Returns the raw "
        "Prometheus API response (status, resultType, result vector/scalar). "
        "Read-only. Example: 'up' or 'sum(rate(shoppulse_http_requests_total[5m]))'."
    ),
)
async def prometheus_query(query: str) -> dict[str, Any]:
    """Instant PromQL query."""
    if not query or not query.strip():
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "query must not be empty"}}
    try:
        async with _make_connector() as conn:
            payload = await conn.query(query)
    except ConnectorError as exc:
        return _err(exc)
    if payload.get("status") == "error":
        return {"status": "error", "error": {"code": "PROMQL_ERROR", "message": str(payload.get("error", "query failed"))}}
    return payload


@mcp.tool(
    name="prometheus_range_query",
    description=(
        "Run a range PromQL query against Prometheus. start/end are unix "
        "seconds; step is a duration string like '60s' or seconds. Range is "
        "limited to 7 days. Read-only."
    ),
)
async def prometheus_range_query(query: str, start: float, end: float, step: str | float = "60s") -> dict[str, Any]:
    """Range PromQL query."""
    if not query or not query.strip():
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "query must not be empty"}}
    if end < start:
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "end must be >= start"}}
    if end - start > _MAX_RANGE_SECONDS:
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "range exceeds 7 days"}}
    try:
        async with _make_connector() as conn:
            payload = await conn.query_range(query, start=start, end=end, step=step)
    except ConnectorError as exc:
        return _err(exc)
    if payload.get("status") == "error":
        return {"status": "error", "error": {"code": "PROMQL_ERROR", "message": str(payload.get("error", "query failed"))}}
    return payload
