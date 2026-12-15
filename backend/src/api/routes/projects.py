"""Project CRUD + integration management routes.

All endpoints are scoped to the authenticated user - a user can only ever
see/modify their own projects (enforced by user_id filters everywhere).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
import logging
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_user
from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.models import Project, ProjectIntegration, User
from src.schemas.projects import (
    IntegrationResponse,
    IntegrationTestRequest,
    IntegrationUpsert,
    ProjectCreate,
    ProjectResponse,
    ProjectUpdate,
)
from src.services import crypto

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _integration_response(i: ProjectIntegration) -> IntegrationResponse:
    return IntegrationResponse(
        id=i.id,
        integration_type=i.integration_type,
        endpoint_url=i.endpoint_url,
        auth_type=i.auth_type,
        connection_status=i.connection_status,
        last_tested_at=i.last_tested_at,
        created_at=i.created_at,
        updated_at=i.updated_at,
    )


def _project_response(p: Project) -> ProjectResponse:
    return ProjectResponse(
        id=p.id,
        name=p.name,
        environment=p.environment,
        description=p.description,
        profile=getattr(p, "profile", "generic") or "generic",
        context=getattr(p, "context", None) or {},
        created_at=p.created_at,
        updated_at=p.updated_at,
        integrations=[_integration_response(i) for i in (p.integrations or [])],
    )


async def _get_owned_project(session: AsyncSession, project_id: str, user: User) -> Project:
    result = await session.execute(
        select(Project)
        .options(selectinload(Project.integrations))
        .where(Project.id == project_id, Project.user_id == user.id)
    )
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return project


@router.get("", response_model=list[ProjectResponse])
async def list_projects(user: User = Depends(get_current_user)) -> list[ProjectResponse]:
    async with session_scope() as session:
        result = await session.execute(
            select(Project)
            .options(selectinload(Project.integrations))
            .where(Project.user_id == user.id)
            .order_by(Project.created_at.desc())
        )
        return [_project_response(p) for p in result.scalars().all()]


@router.post("", response_model=ProjectResponse, status_code=201)
async def create_project(body: ProjectCreate, user: User = Depends(get_current_user)) -> ProjectResponse:
    async with session_scope() as session:
        project = Project(
            user_id=user.id,
            name=body.name,
            environment=body.environment,
            description=body.description,
            profile=body.profile,
            context=body.context,
        )
        session.add(project)
        await session.flush()
        result = await session.execute(
            select(Project)
            .options(selectinload(Project.integrations))
            .where(Project.id == project.id)
        )
        return _project_response(result.scalar_one())


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(project_id: str, user: User = Depends(get_current_user)) -> ProjectResponse:
    async with session_scope() as session:
        return _project_response(await _get_owned_project(session, project_id, user))


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str, body: ProjectUpdate, user: User = Depends(get_current_user)
) -> ProjectResponse:
    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)
        if body.name is not None:
            project.name = body.name.strip()
        if body.environment is not None:
            project.environment = body.environment
        if body.description is not None:
            project.description = body.description
        if body.profile is not None:
            project.profile = body.profile
        if body.context is not None:
            project.context = body.context
        await session.flush()
        result = await session.execute(
            select(Project)
            .options(selectinload(Project.integrations))
            .where(Project.id == project.id)
        )
        return _project_response(result.scalar_one())


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str, user: User = Depends(get_current_user)) -> None:
    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)
        await session.delete(project)


# ---------------------------------------------------------------------------
# Integrations
# ---------------------------------------------------------------------------

@router.put("/{project_id}/integrations/{integration_type}", response_model=IntegrationResponse)
async def upsert_integration(
    project_id: str,
    integration_type: str,
    body: IntegrationUpsert,
    user: User = Depends(get_current_user),
) -> IntegrationResponse:
    if integration_type not in {"prometheus", "loki", "app_health", "github"}:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown integration_type")

    encrypted = None
    if body.credentials:
        try:
            encrypted = crypto.encrypt_json(body.credentials)
        except crypto.CryptoNotConfiguredError as exc:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))

    async with session_scope() as session:
        await _get_owned_project(session, project_id, user)  # ownership check
        result = await session.execute(
            select(ProjectIntegration).where(
                ProjectIntegration.project_id == project_id,
                ProjectIntegration.integration_type == integration_type,
            )
        )
        integration = result.scalar_one_or_none()
        if integration is None:
            integration = ProjectIntegration(
                project_id=project_id, integration_type=integration_type
            )
            session.add(integration)
        integration.endpoint_url = body.endpoint_url
        integration.auth_type = body.auth_type
        if encrypted is not None:
            integration.encrypted_credentials = encrypted
        await session.flush()

    # Probe the saved config immediately - connection_status always reflects
    # a real check, never just "a URL was saved". If credentials weren't
    # re-submitted, reuse the stored (encrypted) ones for the probe.
    probe_creds = body.credentials
    if probe_creds is None:
        async with session_scope() as session:
            await _get_owned_project(session, project_id, user)
            result = await session.execute(
                select(ProjectIntegration).where(
                    ProjectIntegration.project_id == project_id,
                    ProjectIntegration.integration_type == integration_type,
                )
            )
            saved_row = result.scalar_one_or_none()
            if saved_row is not None and saved_row.encrypted_credentials:
                try:
                    probe_creds = crypto.decrypt_json(saved_row.encrypted_credentials)
                except Exception:
                    probe_creds = None
    outcome = await _probe_saved(integration_type, body.endpoint_url, body.auth_type, probe_creds)
    async with session_scope() as session:
        await _get_owned_project(session, project_id, user)
        result = await session.execute(
            select(ProjectIntegration).where(
                ProjectIntegration.project_id == project_id,
                ProjectIntegration.integration_type == integration_type,
            )
        )
        saved = result.scalar_one()
        saved.connection_status = outcome["status"]
        saved.last_tested_at = time.time()
        return _integration_response(saved)


def _auth_headers(auth_type: str, credentials: dict[str, Any] | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    creds = credentials or {}
    if auth_type == "bearer" and creds.get("token"):
        headers["Authorization"] = f"Bearer {creds['token']}"
    elif auth_type == "basic" and creds.get("username"):
        import base64
        raw = f"{creds['username']}:{creds.get('password', '')}"
        headers["Authorization"] = "Basic " + base64.b64encode(raw.encode()).decode()
    elif auth_type == "header" and creds.get("header_name") and creds.get("header_value"):
        headers[creds["header_name"]] = creds["header_value"]
    return headers


async def _probe(url: str, headers: dict[str, str]) -> dict[str, Any]:
    """Actually hit the endpoint - status is only 'connected' on a real response."""
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
    except httpx.InvalidURL:
        return {"status": "invalid_url", "detail": "URL could not be parsed"}
    except httpx.ConnectError:
        return {"status": "connection_failed", "detail": "could not connect to host"}
    except httpx.TimeoutException:
        return {"status": "connection_failed", "detail": "request timed out"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "connection_failed", "detail": type(exc).__name__}

    if resp.status_code in (401, 403):
        return {"status": "auth_failed", "detail": f"HTTP {resp.status_code}"}
    if 200 <= resp.status_code < 400:
        return {"status": "connected", "detail": f"HTTP {resp.status_code}"}
    return {"status": "connection_failed", "detail": f"HTTP {resp.status_code}"}


def _health_path(integration_type: str) -> str:
    return {
        "prometheus": "/-/healthy",
        "loki": "/ready",
        "app_health": "",
        "github": "",
    }[integration_type]


async def _probe_saved(
    integration_type: str, endpoint_url: str, auth_type: str,
    credentials: dict[str, Any] | None,
) -> dict[str, Any]:
    """Probe a saved integration config. app_health may be an API base URL,
    so common health paths are tried before declaring failure."""
    base = endpoint_url.rstrip("/")
    candidates = [base + _health_path(integration_type)]
    if integration_type == "app_health":
        candidates = [
            base,
            f"{base}/health",
            f"{base}/health/live",
            f"{base}/health/ready",
            f"{base}/api/health",
        ]
    headers = _auth_headers(auth_type, credentials)
    outcome = {"status": "connection_failed", "detail": "no candidate responded"}
    for url in candidates:
        outcome = await _probe(url, headers)
        if outcome["status"] in ("connected", "auth_failed"):
            break
    return outcome


@router.post("/{project_id}/integrations/{integration_type}/test")
async def test_integration(
    project_id: str,
    integration_type: str,
    body: IntegrationTestRequest | None = None,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Probe an integration for real. Uses saved config unless overridden."""
    body = body or IntegrationTestRequest()

    endpoint_url = body.endpoint_url
    auth_type = body.auth_type or "none"
    credentials = body.credentials

    if endpoint_url is None:
        async with session_scope() as session:
            await _get_owned_project(session, project_id, user)
            result = await session.execute(
                select(ProjectIntegration).where(
                    ProjectIntegration.project_id == project_id,
                    ProjectIntegration.integration_type == integration_type,
                )
            )
            saved = result.scalar_one_or_none()
            if saved is None:
                return {"status": "not_configured", "detail": "no saved integration"}
            endpoint_url = saved.endpoint_url
            auth_type = saved.auth_type
            if credentials is None and saved.encrypted_credentials:
                try:
                    credentials = crypto.decrypt_json(saved.encrypted_credentials)
                except Exception:
                    credentials = None
    else:
        async with session_scope() as session:
            await _get_owned_project(session, project_id, user)

    if not endpoint_url:
        return {"status": "not_configured", "detail": "endpoint_url is empty"}

    outcome = await _probe_saved(integration_type, endpoint_url, auth_type, credentials)

    # persist the result on the saved row (if one exists)
    async with session_scope() as session:
        await _get_owned_project(session, project_id, user)
        result = await session.execute(
            select(ProjectIntegration).where(
                ProjectIntegration.project_id == project_id,
                ProjectIntegration.integration_type == integration_type,
            )
        )
        saved = result.scalar_one_or_none()
        if saved is not None:
            saved.connection_status = outcome["status"]
            saved.last_tested_at = time.time()

    return {"integration_type": integration_type, **outcome}


@router.delete("/{project_id}/integrations/{integration_type}", status_code=204)
async def delete_integration(
    project_id: str,
    integration_type: str,
    user: User = Depends(get_current_user),
) -> None:
    """Remove one integration config from a project."""
    async with session_scope() as session:
        await _get_owned_project(session, project_id, user)
        result = await session.execute(
            select(ProjectIntegration).where(
                ProjectIntegration.project_id == project_id,
                ProjectIntegration.integration_type == integration_type,
            )
        )
        integration = result.scalar_one_or_none()
        if integration is not None:
            await session.delete(integration)


@router.get("/{project_id}/integrations", response_model=list[IntegrationResponse])
async def list_integrations(
    project_id: str, user: User = Depends(get_current_user)
) -> list[IntegrationResponse]:
    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)
        return [_integration_response(i) for i in (project.integrations or [])]


# ---------------------------------------------------------------------------
# Project status - live probe of the project's resolved integrations
# ---------------------------------------------------------------------------

async def _probe_integration(cfg_type: str, url: str, token: str) -> dict[str, Any]:
    """Real connectivity probe for one resolved integration config."""
    path = {
        "prometheus": "/-/healthy",
        "loki": "/ready",
    }.get(cfg_type, "")
    return await _probe_url(cfg_type, url.rstrip("/") + path, token)


async def _probe_url(cfg_type: str, target: str, token: str) -> dict[str, Any]:
    settings = get_settings()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=settings.http_timeout_seconds, follow_redirects=True
        ) as client:
            resp = await client.get(target, headers=headers)
    except httpx.InvalidURL:
        return {"type": cfg_type, "status": "invalid_url", "detail": "URL could not be parsed"}
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException):
        return {"type": cfg_type, "status": "connection_failed", "detail": "unreachable or timed out"}
    except Exception as exc:  # noqa: BLE001
        return {"type": cfg_type, "status": "connection_failed", "detail": type(exc).__name__}
    latency = round((time.perf_counter() - started) * 1000, 2)
    if resp.status_code in (401, 403):
        return {"type": cfg_type, "status": "auth_failed", "detail": f"HTTP {resp.status_code}", "latency_ms": latency}
    if 200 <= resp.status_code < 400:
        return {"type": cfg_type, "status": "connected", "detail": f"HTTP {resp.status_code}", "latency_ms": latency}
    return {"type": cfg_type, "status": "connection_failed", "detail": f"HTTP {resp.status_code}", "latency_ms": latency}


@router.get("/{project_id}/status")
async def project_status(project_id: str, user: User = Depends(get_current_user)) -> dict[str, Any]:
    """Live status of a project's resolved integrations (real probes only)."""
    from src.services.project_config import resolve_project_config

    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)

    cfg = await resolve_project_config(project_id)
    if cfg is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")

    probes = []
    if cfg.prometheus_url:
        probes.append(_probe_integration("prometheus", cfg.prometheus_url, cfg.prometheus_token))
    if cfg.loki_url:
        probes.append(_probe_integration("loki", cfg.loki_url, cfg.loki_token))
    if cfg.app_health_url:
        # ShopPulse profile stores the API base URL - probe its liveness
        # endpoint. Generic projects store a full health URL - probe as-is.
        app_url = cfg.app_health_url
        app_probe_url = (
            app_url.rstrip("/") + "/health/live"
            if cfg.profile == "shoppulse" else app_url
        )
        probes.append(_probe_url("app_health", app_probe_url, cfg.app_health_token))
    if cfg.github_owner and cfg.github_repo:
        gh_url = f"https://github.com/{cfg.github_owner}/{cfg.github_repo}"
        api_base = (cfg.github_api_url or "https://api.github.com").rstrip("/")
        probes.append(_probe_github(api_base, cfg.github_owner, cfg.github_repo, cfg.github_token))

    results = await asyncio.gather(*probes) if probes else []
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "environment": project.environment,
            "profile": getattr(project, "profile", "generic") or "generic",
        },
        "integrations": list(results),
    }


async def _probe_github(api_base: str, owner: str, repo: str, token: str) -> dict[str, Any]:
    settings = get_settings()
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "FirstLight/0.1",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=settings.http_timeout_seconds) as client:
            resp = await client.get(f"{api_base}/repos/{owner}/{repo}", headers=headers)
    except httpx.HTTPError:
        return {"type": "github", "status": "connection_failed", "detail": "unreachable"}
    latency = round((time.perf_counter() - started) * 1000, 2)
    if resp.status_code in (401, 403):
        return {"type": "github", "status": "auth_failed", "detail": f"HTTP {resp.status_code}", "latency_ms": latency}
    if resp.status_code == 200:
        return {"type": "github", "status": "connected", "detail": f"{owner}/{repo}", "latency_ms": latency}
    if resp.status_code == 404:
        return {"type": "github", "status": "connection_failed", "detail": "repository not found", "latency_ms": latency}
    return {"type": "github", "status": "connection_failed", "detail": f"HTTP {resp.status_code}", "latency_ms": latency}


# ---------------------------------------------------------------------------
# Metric capability auto-detection
# ---------------------------------------------------------------------------

@router.post("/{project_id}/detect-metrics")
async def detect_metrics(project_id: str, user: User = Depends(get_current_user)) -> dict[str, Any]:
    """Auto-detect metric capability mappings from the project's Prometheus.

    Reads the project's Prometheus metric catalog, classifies metric names
    into standard capabilities, generates PromQL, and merges the result
    into ``context.metrics.mappings`` (user-supplied mappings always win).
    """
    from src.connectors.errors import ConnectorError
    from src.services.metric_discovery import discover_metric_mappings
    from src.services.project_config import resolve_project_config

    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)

    cfg = await resolve_project_config(project_id)
    if cfg is None or not cfg.prometheus_url:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "NO_PROMETHEUS",
                               "message": "project has no Prometheus integration configured"}},
        )
    try:
        result = await discover_metric_mappings(cfg.prometheus_url, cfg.prometheus_token)
    except ConnectorError as exc:
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "PROMETHEUS_UNREACHABLE",
                               "message": str(exc)[:300]}},
        )
    except Exception as exc:
        logger.exception("metric discovery failed for project %s", project_id)
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "DISCOVERY_FAILED",
                               "message": f"{type(exc).__name__}: {exc}"[:300]}},
        )

    async with session_scope() as session:
        project = await _get_owned_project(session, project_id, user)
        ctx = dict(project.context or {})
        metrics_ctx = dict(ctx.get("metrics") or {})
        existing = dict(metrics_ctx.get("mappings") or {})
        # detected mappings fill gaps; explicit user mappings always win
        metrics_ctx["mappings"] = {**result["mappings"], **existing}
        ctx["metrics"] = metrics_ctx
        project.context = ctx
        await session.flush()

    return {
        "detected": result["capabilities"],
        "metric_count": result["metric_count"],
        "mappings": result["mappings"],
        "merged": len(metrics_ctx["mappings"]),
    }


@router.get("/{project_id}/metrics/query-range")
async def project_metrics_query_range(
    project_id: str,
    query: str = Query(..., min_length=1, max_length=4000),
    start: float = Query(...),
    end: float = Query(...),
    step: str = Query(default="60s"),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Project-scoped Prometheus range query for dashboard charts.

    Runs the caller-supplied PromQL against THIS project's Prometheus
    integration only - the same isolation rules as investigations apply.
    """
    from src.connectors.errors import ConnectorError
    from src.connectors.prometheus import PrometheusConnector
    from src.services.project_config import resolve_project_config

    async with session_scope() as session:
        await _get_owned_project(session, project_id, user)

    cfg = await resolve_project_config(project_id)
    if cfg is None or not cfg.prometheus_url:
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "NO_PROMETHEUS",
                               "message": "project has no Prometheus integration configured"}},
        )
    connector = PrometheusConnector(
        base_url=cfg.prometheus_url, token=cfg.prometheus_token,
        timeout_seconds=get_settings().http_timeout_seconds,
    )
    try:
        return await connector.query_range(query, start, end, step)
    except ConnectorError as exc:
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "PROMETHEUS_ERROR", "message": str(exc)[:300]}},
        )
    finally:
        await connector.aclose()
