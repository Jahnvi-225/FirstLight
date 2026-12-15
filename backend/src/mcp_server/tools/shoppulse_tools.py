"""ShopPulse MCP tools - read-only application observability."""

from __future__ import annotations

from typing import Any

from src.config.settings import get_settings
from src.connectors.errors import ConnectorError
from src.connectors.shoppulse import (
    ShopPulseAPIError,
    ShopPulseAuthError,
    ShopPulseConnector,
    ShopPulseUnavailableError,
)
from src.mcp_server.server import mcp


def _make_connector() -> ShopPulseConnector:
    from src.mcp_server.context import current_project

    cfg = current_project()
    settings = get_settings()
    if cfg is not None:
        # Project-scoped: only ShopPulse-profile projects get these tools.
        if cfg.profile != "shoppulse" or not cfg.app_health_url:
            raise ShopPulseUnavailableError(
                "ShopPulse tools are not configured for this project"
            )
        return ShopPulseConnector(
            base_url=cfg.app_health_url,
            demo_token=cfg.app_health_token,
            timeout_seconds=settings.http_timeout_seconds,
        )
    return ShopPulseConnector(
        base_url=settings.shoppulse_api_url,
        demo_token=settings.shoppulse_demo_token,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _err(exc: ConnectorError) -> dict[str, Any]:
    if isinstance(exc, ShopPulseAuthError):
        code = "AUTH_ERROR"
    elif isinstance(exc, ShopPulseUnavailableError):
        code = "SHOPPULSE_UNAVAILABLE"
    elif isinstance(exc, ShopPulseAPIError):
        code = "SHOPPULSE_API_ERROR"
    else:
        code = "CONNECTOR_ERROR"
    return {"status": "error", "error": {"code": code, "message": str(exc)}}


def _strip_http(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in payload.items() if k != "http_status"}


@mcp.tool(
    name="shoppulse_health",
    description=(
        "Get ShopPulse application health: liveness, readiness (incl. database "
        "check), service name and version. Read-only."
    ),
)
async def shoppulse_health() -> dict[str, Any]:
    """ShopPulse health details."""
    try:
        async with _make_connector() as conn:
            payload = await conn.get_health()
        return {"status": "success", "health": _strip_http(payload)}
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="shoppulse_build_info",
    description=(
        "Get ShopPulse deployment identity: app version, build ID and git SHA. "
        "Use to correlate incidents with deployments/commits. Read-only."
    ),
)
async def shoppulse_build_info() -> dict[str, Any]:
    """ShopPulse build/deployment metadata."""
    try:
        async with _make_connector() as conn:
            payload = await conn.get_health()
        return {
            "status": "success",
            "build": {
                "version": payload.get("version"),
                "build_id": payload.get("buildId"),
                "git_sha": payload.get("gitSha"),
            },
        }
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="shoppulse_fault_catalog",
    description=(
        "Get the ShopPulse fault-simulation catalog: available scenarios with "
        "config schemas/examples, plus currently ACTIVE faults. Metadata only - "
        "this tool CANNOT activate or deactivate faults. Read-only."
    ),
)
async def shoppulse_fault_catalog() -> dict[str, Any]:
    """Fault scenario catalog + active faults."""
    try:
        async with _make_connector() as conn:
            payload = await conn.get_fault_catalog()
        data = payload.get("data") or {}
        return {
            "status": "success",
            "active_faults": data.get("active") or [],
            "scenarios": data.get("scenarios") or [],
            "notes": data.get("notes") or {},
        }
    except ConnectorError as exc:
        return _err(exc)
