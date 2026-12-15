"""Generic application health MCP tool.

Unlike the ShopPulse-specific shoppulse_* tools, this performs a plain
authenticated GET against the project's configured health endpoint and
returns status, latency and a truncated body - usable for ANY project.
"""

from __future__ import annotations

from typing import Any

import httpx

from src.config.settings import get_settings
from src.mcp_server.server import mcp


@mcp.tool(
    name="app_health_check",
    description=(
        "GET the project's configured application health endpoint. Returns "
        "HTTP status, latency and a truncated response body. Read-only; "
        "works for any project with an app_health integration configured."
    ),
)
async def app_health_check() -> dict[str, Any]:
    """Probe the project health endpoint."""
    from src.mcp_server.context import current_project

    cfg = current_project()
    if cfg is None:
        # No project context: fall back to nothing - there is no global
        # app health endpoint for arbitrary projects.
        return {"status": "error", "error": {"code": "NOT_CONFIGURED",
                "message": "no project context; app_health_check requires a project"}}
    if not cfg.app_health_url:
        return {"status": "error", "error": {"code": "NOT_CONFIGURED",
                "message": "project has no app_health integration configured"}}

    settings = get_settings()
    headers = {}
    if cfg.app_health_token:
        headers["Authorization"] = f"Bearer {cfg.app_health_token}"
    try:
        async with httpx.AsyncClient(
            timeout=settings.http_timeout_seconds, follow_redirects=True
        ) as client:
            resp = await client.get(cfg.app_health_url, headers=headers)
    except httpx.HTTPError as exc:
        return {"status": "error", "error": {"code": "APP_UNREACHABLE",
                "message": type(exc).__name__}}

    body_text = resp.text[:4000]
    try:
        body: Any = resp.json()
    except ValueError:
        body = {"text": body_text[:500]}
    return {
        "status": "success",
        "health": {
            "url": cfg.app_health_url,
            "http_status": resp.status_code,
            "ok": 200 <= resp.status_code < 400,
            "body": body,
        },
    }
