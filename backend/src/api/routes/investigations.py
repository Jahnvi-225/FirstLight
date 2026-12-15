"""Investigation REST API - queues investigations for background workers.

POST /api/v1/investigations        - queue + return 202 (id, status)
GET  /api/v1/investigations        - paginated history w/ filters
GET  /api/v1/investigations/{id}   - full stored investigation (report + evidence)
GET  /api/v1/investigations/{id}/status - lightweight job status for polling
GET  /api/v1/investigations/health - engine + MCP connectivity (no investigation)

Execution happens in the separate worker process (src.jobs.worker) which
claims QUEUED rows and runs run_investigation(); this module only validates
input, persists the queued record, and maps errors to HTTP statuses.
"""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text

from src.agent.llm.factory import get_llm_provider
from src.agent.tools.executor import McpExecutor
from src.api.deps import get_optional_user, is_admin_user
from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.models import Project, User
from src.persistence.repository import get_repository
from src.schemas.investigation import (
    InvestigationAcceptedResponse,
    InvestigationDetailResponse,
    InvestigationHealthResponse,
    InvestigationListResponse,
    InvestigationRequest,
    InvestigationStatusResponse,
)
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


@router.post("", response_model=InvestigationAcceptedResponse, status_code=202)
async def create_investigation(
    request: InvestigationRequest,
    user: User | None = Depends(get_optional_user),
):
    """Queue a read-only incident investigation for a background worker.

    Persists the request as QUEUED and returns immediately; the worker
    process (src.jobs.worker) claims and executes it asynchronously.

    When `project_id` is supplied the investigation is scoped to that
    project's integrations; the caller must own the project.
    """
    project_id = request.project_id
    if project_id:
        if user is None:
            return _error(401, "UNAUTHORIZED",
                          "project-scoped investigations require authentication")
        async with session_scope() as session:
            owned = await session.scalar(
                select(Project.id).where(
                    Project.id == project_id, Project.user_id == user.id
                )
            )
        if owned is None:
            return _error(404, "NOT_FOUND", "project not found")
    elif user is None or not is_admin_user(user):
        # the project-less path targets the legacy env-global ShopPulse
        # demo - admin accounts only.
        return _error(403, "FORBIDDEN",
                      "project-less investigations are admin-only; select a project")

    repo = get_repository()
    incident_id = f"inv_{uuid.uuid4().hex[:12]}"

    try:
        llm = get_llm_provider()
        record = await repo.create_investigation(
            incident_id=incident_id,
            incident_type=request.incident_type,
            description=request.incident_description,
            severity=request.severity or "medium",
            affected_services=request.affected_services,
            mode="llm" if getattr(llm, "name", "") not in ("disabled", "none") else "deterministic",
            llm_provider=getattr(llm, "name", None),
            status="queued",
            window_minutes=float(request.investigation_window_minutes),
            project_id=project_id,
        )
    except Exception as exc:
        logger.error("failed to create investigation record: %s", exc)
        return _error(503, "DATABASE_UNAVAILABLE",
                      "Investigation storage is unavailable; cannot queue investigation")

    return JSONResponse(
        status_code=202,
        content=InvestigationAcceptedResponse(
            investigation_id=record.id,
            status=record.status,
            created_at=record.created_at,
        ).model_dump(),
    )


async def _can_access(user: User | None, project_id: str | None) -> bool:
    """Ownership gate: admins see everything; users see only investigations
    belonging to their own projects; project-less rows are admin-only."""
    if user is None:
        return False
    if is_admin_user(user):
        return True
    if project_id is None:
        return False
    async with session_scope() as session:
        owned = await session.scalar(
            select(Project.id).where(
                Project.id == project_id, Project.user_id == user.id
            )
        )
    return owned is not None


@router.get("/{investigation_id}/status", response_model=InvestigationStatusResponse)
async def get_investigation_status(
    investigation_id: str,
    user: User | None = Depends(get_optional_user),
):
    """Lightweight polling endpoint for queued/running investigations."""
    try:
        data = await get_repository().get_job_status(investigation_id)
    except Exception as exc:
        logger.error("failed to fetch investigation status: %s", exc)
        return _error(503, "DATABASE_UNAVAILABLE", "Investigation storage is unavailable")
    if data is None:
        return _error(404, "NOT_FOUND", f"Investigation '{investigation_id}' not found")
    if not await _can_access(user, data.get("project_id")):
        return _error(404, "NOT_FOUND", f"Investigation '{investigation_id}' not found")
    return InvestigationStatusResponse(**data)


@router.get("", response_model=InvestigationListResponse)
async def list_investigations(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    incident_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    since: float | None = Query(default=None),
    until: float | None = Query(default=None),
    project_id: str | None = Query(default=None),
    user: User | None = Depends(get_optional_user),
):
    """Paginated investigation history, newest first.

    Non-admin users only see investigations belonging to their own
    projects; the project-less legacy target is admin-only.
    """
    if user is None:
        return InvestigationListResponse(items=[], total=0, limit=limit, offset=offset)
    owner_user_id = None if is_admin_user(user) else user.id
    try:
        data = await get_repository().list_investigations(
            limit=limit, offset=offset, incident_type=incident_type,
            status=status, since=since, until=until, project_id=project_id,
            owner_user_id=owner_user_id,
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
async def get_investigation(
    investigation_id: str,
    user: User | None = Depends(get_optional_user),
):
    """Retrieve a complete stored investigation incl. report + evidence."""
    try:
        data = await get_repository().get_investigation(investigation_id)
    except Exception as exc:
        logger.error("failed to fetch investigation %s: %s", investigation_id, exc)
        return _error(503, "DATABASE_UNAVAILABLE", "Investigation storage is unavailable")
    if data is None:
        return _error(404, "NOT_FOUND", f"Investigation '{investigation_id}' not found")
    if not await _can_access(user, data.get("project_id")):
        return _error(404, "NOT_FOUND", f"Investigation '{investigation_id}' not found")
    return InvestigationDetailResponse(**data)
