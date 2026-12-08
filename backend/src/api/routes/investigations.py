"""Investigation REST API - exposes the LangGraph engine over HTTP.

POST /api/v1/investigations       - run an investigation, return report
GET  /api/v1/investigations/health - engine + MCP connectivity (no investigation)

All logic lives in src.agent.runner.run_investigation; this module only
validates input, enforces timeouts, and maps errors to HTTP statuses.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from src.agent.runner import run_investigation
from src.agent.tools.executor import McpExecutor
from src.config.settings import get_settings
from src.schemas.investigation import (
    InvestigationHealthResponse,
    InvestigationRequest,
    InvestigationResponse,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _to_response(result: dict[str, Any]) -> InvestigationResponse:
    report = result.get("report") or {}
    return InvestigationResponse(
        incident_id=result.get("incident_id") or "",
        incident_type=result.get("incident_type") or "unknown",
        severity=result.get("severity") or "medium",
        investigation_status=result.get("status") or "unknown",
        affected_services=report.get("affected_services") or [],
        evidence_count=result.get("evidence_count") or 0,
        tool_call_count=result.get("tool_calls") or 0,
        investigation_iterations=result.get("iterations") or 0,
        probable_root_cause=report.get("probable_root_cause") or "",
        confidence=report.get("confidence") or 0.0,
        supporting_evidence=report.get("supporting_evidence") or [],
        contradictory_evidence=report.get("contradictory_evidence") or [],
        recommendations=report.get("recommended_next_steps") or [],
        investigation_timeline=report.get("timeline") or [],
        investigation_errors=result.get("errors") or [],
        investigation_summary=result.get("summary") or "",
        execution_duration_seconds=report.get("investigation_duration_seconds") or 0.0,
    )


@router.post("", response_model=InvestigationResponse)
async def create_investigation(request: InvestigationRequest):
    """Run a read-only incident investigation and return the RCA report."""
    settings = get_settings()
    end = time.time()
    window_minutes = request.investigation_window_minutes
    payload = {
        "incident_type": request.incident_type,
        "incident_description": request.incident_description,
        "severity": request.severity,
        "affected_services": request.affected_services,
        "detected_at": end,
        "investigation_window": (end - window_minutes * 60, end),
    }

    try:
        result = await asyncio.wait_for(
            run_investigation(payload),
            timeout=settings.investigation_timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.warning("investigation timed out after %ss", settings.investigation_timeout_seconds)
        return _error(504, "INVESTIGATION_TIMEOUT",
                      f"Investigation exceeded {settings.investigation_timeout_seconds}s limit")
    except (ConnectionError, OSError) as exc:
        logger.warning("MCP unavailable for investigation: %s", exc)
        return _error(503, "MCP_UNAVAILABLE",
                      "OpsPilot MCP server is unreachable; cannot collect evidence")
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("unexpected investigation error")
        return _error(500, "INVESTIGATION_ERROR", f"Investigation failed: {type(exc).__name__}")

    return _to_response(result)


@router.get("/health", response_model=InvestigationHealthResponse)
async def investigation_health():
    """Report investigation-engine and MCP connectivity. Runs no investigation."""
    settings = get_settings()
    reachable = False
    tools = 0
    detail = None
    try:
        async with McpExecutor.from_settings() as ex:
            reachable = True
            tools = len(ex.available_tools)
    except Exception as exc:
        detail = f"{type(exc).__name__}: MCP endpoint unreachable"
        logger.warning("investigation health check failed: %s", exc)

    return InvestigationHealthResponse(
        engine="langgraph",
        status="ok" if reachable else "degraded",
        mcp_reachable=reachable,
        mcp_tools_available=tools,
        detail=detail,
    )
