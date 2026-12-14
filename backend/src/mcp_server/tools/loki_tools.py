"""Loki MCP tools - read-only log queries."""

from __future__ import annotations

from typing import Any, Literal

from src.config.settings import get_settings
from src.connectors.errors import ConnectorError
from src.connectors.loki import (
    LokiAPIError,
    LokiConnector,
    LokiQueryError,
    LokiUnavailableError,
)
from src.mcp_server.server import mcp

_MAX_RANGE_SECONDS = 7 * 24 * 3600


def _make_connector() -> LokiConnector:
    from src.mcp_server.context import current_project

    cfg = current_project()
    settings = get_settings()
    return LokiConnector(
        base_url=(cfg.loki_url if cfg else "") or settings.loki_url,
        timeout_seconds=settings.http_timeout_seconds,
        token=(cfg.loki_token if cfg else "") or "",
    )


def _err(exc: ConnectorError) -> dict[str, Any]:
    if isinstance(exc, LokiQueryError):
        code = "INVALID_QUERY"
    elif isinstance(exc, LokiUnavailableError):
        code = "LOKI_UNAVAILABLE"
    elif isinstance(exc, LokiAPIError):
        code = "LOKI_API_ERROR"
    else:
        code = "CONNECTOR_ERROR"
    return {"status": "error", "error": {"code": code, "message": str(exc)}}


@mcp.tool(
    name="loki_query",
    description=(
        "Run a LogQL range query against Loki. start/end are unix seconds; "
        "limit 1-1000; direction 'backward' (newest first) or 'forward'. "
        "Returns parsed log entries with stream labels and parsed_fields for "
        "JSON log lines. Read-only."
    ),
)
async def loki_query(
    query: str,
    start: float,
    end: float,
    limit: int = 100,
    direction: Literal["forward", "backward"] = "backward",
) -> dict[str, Any]:
    """LogQL range query."""
    if not query or not query.strip():
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "query must not be empty"}}
    if end < start:
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "end must be >= start"}}
    if end - start > _MAX_RANGE_SECONDS:
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "range exceeds 7 days"}}
    try:
        async with _make_connector() as conn:
            return await conn.query_range(query, start=start, end=end, limit=limit, direction=direction)
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="loki_search_errors",
    description=(
        "Search error-level logs for a container (default shoppulse-api). "
        "Uses LogQL: {container=\"<name>\"} | json | level=\"error\". "
        "start/end unix seconds; defaults to last hour. Read-only."
    ),
)
async def loki_search_errors(
    container: str = "shoppulse-api",
    start: float | None = None,
    end: float | None = None,
    limit: int = 100,
    direction: Literal["forward", "backward"] = "backward",
) -> dict[str, Any]:
    """Error-level log search for a container."""
    if not container or not container.strip():
        return {"status": "error", "error": {"code": "INVALID_QUERY", "message": "container must not be empty"}}
    try:
        async with _make_connector() as conn:
            return await conn.search_errors(
                container=container.strip(),
                start=start,
                end=end,
                limit=limit,
                direction=direction,
            )
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="loki_get_labels",
    description=(
        "List all available Loki label names (e.g. container, service, level). "
        "Labels are indexed metadata; JSON fields like requestId are NOT labels "
        "and must be extracted via '| json' in queries. Read-only."
    ),
)
async def loki_get_labels() -> dict[str, Any]:
    """List Loki label names."""
    try:
        async with _make_connector() as conn:
            labels = await conn.get_labels()
        return {"status": "success", "labels": labels}
    except ConnectorError as exc:
        return _err(exc)
