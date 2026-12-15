"""ShopPulse application connector endpoints (read-only)."""

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from src.config.settings import Settings, get_settings
from src.connectors.errors import ConnectorError
from src.connectors.shoppulse import (
    ShopPulseAPIError,
    ShopPulseAuthError,
    ShopPulseConnector,
    ShopPulseUnavailableError,
)
from src.schemas.monitoring import ConnectorHealthResponse
from src.schemas.shoppulse import (
    ApplicationBuildInfo,
    ApplicationHealthResponse,
    ApplicationLivenessResponse,
    ApplicationReadinessResponse,
    FaultCatalogResponse,
)
from src.api.deps import require_admin

router = APIRouter(prefix="/api/v1", tags=["shoppulse"], dependencies=[Depends(require_admin)])


def get_shoppulse_connector(settings: Settings = Depends(get_settings)) -> ShopPulseConnector:
    """Dependency: build a ShopPulse connector from settings."""
    return ShopPulseConnector(
        base_url=settings.shoppulse_api_url,
        demo_token=settings.shoppulse_demo_token,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def _map_connector_error(exc: ConnectorError) -> JSONResponse:
    if isinstance(exc, ShopPulseAuthError):
        return _error(401, "AUTH_ERROR", str(exc))
    if isinstance(exc, ShopPulseAPIError):
        if 400 <= exc.status_code < 500:
            return _error(exc.status_code, "SHOPPULSE_API_ERROR", str(exc))
        return _error(502, "SHOPPULSE_API_ERROR", "ShopPulse returned an error")
    if isinstance(exc, ShopPulseUnavailableError):
        return _error(502, "SHOPPULSE_UNAVAILABLE", "ShopPulse is unreachable")
    return _error(502, "CONNECTOR_ERROR", "Connector request failed")


def _health_body(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize ShopPulse health payloads (camelCase -> snake_case keys kept raw too)."""
    return {
        "status": payload.get("status"),
        "service": payload.get("service"),
        "version": payload.get("version"),
        "build_id": payload.get("buildId"),
        "git_sha": payload.get("gitSha"),
        "checks": payload.get("checks"),
        "http_status": payload.get("http_status"),
    }


@router.get("/connectors/shoppulse/health", response_model=ConnectorHealthResponse)
async def shoppulse_connector_health(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> ConnectorHealthResponse:
    """Check whether the ShopPulse API is reachable."""
    try:
        result = await connector.health_check()
        return ConnectorHealthResponse(connector="shoppulse", **result)
    finally:
        await connector.aclose()


@router.get("/shoppulse/health/live", response_model=None)
async def shoppulse_live(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> ApplicationLivenessResponse | JSONResponse:
    """ShopPulse liveness probe."""
    try:
        payload = await connector.health_live()
        return ApplicationLivenessResponse(
            status=payload.get("status"),
            version=payload.get("version"),
            build_id=payload.get("buildId"),
            git_sha=payload.get("gitSha"),
            http_status=payload.get("http_status"),
        )
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/shoppulse/health/ready", response_model=None)
async def shoppulse_ready(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> ApplicationReadinessResponse | JSONResponse:
    """ShopPulse readiness probe. Mirrors upstream 503 as honest 'not ready'."""
    try:
        payload = await connector.health_ready()
        body = ApplicationReadinessResponse(
            status=payload.get("status"),
            checks=payload.get("checks"),
            http_status=payload.get("http_status"),
        )
        if payload.get("http_status") == 503:
            return JSONResponse(status_code=503, content=body.model_dump())
        return body
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/shoppulse/health/details", response_model=None)
async def shoppulse_health_details(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> ApplicationHealthResponse | JSONResponse:
    """Full ShopPulse health incl. build info and DB check."""
    try:
        payload = await connector.get_health()
        return ApplicationHealthResponse(**_health_body(payload))
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/shoppulse/build", response_model=None)
async def shoppulse_build(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> ApplicationBuildInfo | JSONResponse:
    """Deployment identity: version, build ID, git SHA."""
    try:
        payload = await connector.get_health()
        return ApplicationBuildInfo(
            version=payload.get("version"),
            build_id=payload.get("buildId"),
            git_sha=payload.get("gitSha"),
            app_version_raw=payload.get("appVersion"),
        )
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/shoppulse/faults", response_model=None)
async def shoppulse_faults(
    connector: ShopPulseConnector = Depends(get_shoppulse_connector),
) -> FaultCatalogResponse | JSONResponse:
    """Read-only fault scenario catalog + currently active faults.

    Requires SHOPPULSE_DEMO_TOKEN configured. Never activates faults.
    """
    try:
        payload = await connector.get_fault_catalog()
        data = payload.get("data") or {}
        return FaultCatalogResponse(
            active=data.get("active") or [],
            scenarios=data.get("scenarios") or [],
            notes=data.get("notes") or {},
        )
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()
