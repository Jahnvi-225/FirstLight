"""Investigation REST API - exposes the LangGraph engine over HTTP.

POST /api/v1/investigations        - run an investigation, persist + return report
GET  /api/v1/investigations        - paginated history w/ filters
GET  /api/v1/investigations/{id}   - full stored investigation (report + evidence)
GET  /api/v1/investigations/health - engine + MCP connectivity (no investigation)

All investigation logic lives in src.agent.runner.run_investigation; this
module only validates input, enforces timeouts, persists results via the
repository layer, and maps errors to HTTP statuses.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import text

from src.agent.llm.factory import get_llm_provider
from src.agent.runner import run_investigation
from src.agent.tools.executor import McpExecutor
from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.repository import get_repository
from src.schemas.investigation import (
    InvestigationDetailResponse,
    InvestigationHealthResponse,
    InvestigationListResponse,
    InvestigationRequest,
    InvestigationResponse,
)
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def _to_response(result: dict[str, Any], persisted: bool = True) -> InvestigationResponse:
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
        persisted=persisted,
    )


@router.post("", response_model=InvestigationResponse)
async def create_investigation(request: InvestigationRequest):
    """Run a read-only incident investigation, persist it, return the report."""
    settings = get_settings()
    repo = get_repository()
    incident_id = f"inv_{uuid.uuid4().hex[:12]}"

    # --- persistence gate: fail fast if DB is unavailable ---
    try:
        llm = get_llm_provider()
        await repo.create_investigation(
            incident_id=incident_id,
            incident_type=request.incident_type,
            description=request.incident_description,
            severity=request.severity or "medium",
            affected_services=request.affected_services,
            mode="llm" if getattr(llm, "name", "") not in ("disabled", "none") else "deterministic",
            llm_provider=getattr(llm, "name", None),
        )
    except Exception as exc:
        logger.error("failed to create investigation record: %s", exc)
        return _error(503, "DATABASE_UNAVAILABLE",
                      "Investigation storage is unavailable; cannot start investigation")

    end = time.time()
    window_minutes = request.investigation_window_minutes
    payload = {
        "incident_id": incident_id,
        "incident_type": request.incident_type,
        "incident_description": request.incident_description,
        "severity": request.severity,
        "affected_services": request.affected_services,
        "detected_at": end,
        "investigation_window": (end - window_minutes * 60, end),
    }

    persisted = True
    try:
        result = await asyncio.wait_for(
            run_investigation(payload),
            timeout=settings.investigation_timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.warning("investigation timed out after %ss", settings.investigation_timeout_seconds)
        await _safe_update_status(repo, incident_id, "failed",
                                  [f"timeout after {settings.investigation_timeout_seconds}s"])
        return _error(504, "INVESTIGATION_TIMEOUT",
                      f"Investigation exceeded {settings.investigation_timeout_seconds}s limit")
    except (ConnectionError, OSError) as exc:
        logger.warning("MCP unavailable for investigation: %s", exc)
        await _safe_update_status(repo, incident_id, "failed", ["MCP unavailable"])
        return _error(503, "MCP_UNAVAILABLE",
                      "OpsPilot MCP server is unreachable; cannot collect evidence")
    except Exception as exc:
        logger.exception("unexpected investigation error")
        await _safe_update_status(repo, incident_id, "failed",
                                  [f"{type(exc).__name__}: {exc}"][:1])
        return _error(500, "INVESTIGATION_ERROR", f"Investigation failed: {type(exc).__name__}")

    # --- persist the completed investigation (best-effort, never fabricates) ---
    try:
        await repo.save_completed_investigation(incident_id, result)
    except Exception as exc:
        persisted = False
        logger.error("failed to persist investigation %s: %s", incident_id, exc)

    return _to_response(result, persisted=persisted)


async def _safe_update_status(repo, investigation_id: str, status: str,
                              errors: list[str]) -> None:
    try:
        await repo.update_status(investigation_id, status, errors)
    except Exception as exc:
        logger.error("failed to update investigation status: %s", exc)


@router.get("", response_model=InvestigationListResponse)
async def list_investigations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    incident_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    since: float | None = Query(default=None),
    until: float | None = Query(default=None),
):
    """Paginated investigation history, newest first."""
    try:
        data = await get_repository().list_investigations(
            limit=limit, offset=offset, incident_type=incident_type,
            status=status, since=since, until=until,
        )
    except Exception as exc:
        logger.error("failed to list investigations: %s", exc)
        return _error(503, "DATABASE_UNAVAILABLE", "Investigation storage is unavailable")
    return InvestigationListResponse(**data)


@router.get("/health", response_model=InvestigationHealthResponse)
async def investigation_health():
    """Report investigation-engine, MCP and database connectivity."""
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

    db_ok = False
    try:
        async with session_scope() as session:
            await session.execute(text("SELECT 1"))
            db_ok = True
    except Exception as exc:
        logger.warning("investigation health DB check failed: %s", exc)

    return InvestigationHealthResponse(
        engine="langgraph",
        status="ok" if (reachable and db_ok) else "degraded",
        mcp_reachable=reachable,
        mcp_tools_available=tools,
        detail=detail or (None if db_ok else "database unreachable"),
    )


@router.get("/{investigation_id}", response_model=InvestigationDetailResponse)
async def get_investigation(investigation_id: str):
    """Retrieve a complete stored investigation incl. report + evidence."""
    try:
        data = await get_repository().get_investigation(investigation_id)
    except Exception as exc:
        logger.error("failed to fetch investigation %s: %s", investigation_id, exc)
        return _error(503, "DATABASE_UNAVAILABLE", "Investigation storage is unavailable")
    if data is None:
        return _error(404, "NOT_FOUND", f"Investigation '{investigation_id}' not found")
    return InvestigationDetailResponse(**data)
