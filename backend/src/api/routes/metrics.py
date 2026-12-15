"""Connector status and PromQL query endpoints."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from src.config.settings import Settings, get_settings
from src.connectors.prometheus import (
    ConnectorError,
    PrometheusAPIError,
    PrometheusConnector,
    PrometheusQueryError,
    PrometheusUnavailableError,
)
from src.schemas.monitoring import (
    ConnectorErrorResponse,
    ConnectorHealthResponse,
    PrometheusRangeQueryRequest,
    PrometheusRangeQueryResponse,
)
from src.api.deps import require_admin

router = APIRouter(prefix="/api/v1", tags=["monitoring"], dependencies=[Depends(require_admin)])


def get_connector(settings: Settings = Depends(get_settings)) -> PrometheusConnector:
    """Dependency: build a Prometheus connector from settings."""
    return PrometheusConnector(
        base_url=settings.prometheus_url,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    """Build a consistent connector error response."""
    return JSONResponse(
        status_code=status_code,
        content=ConnectorErrorResponse(
            error={"code": code, "message": message}
        ).model_dump(),
    )


def _map_connector_error(exc: ConnectorError) -> JSONResponse:
    """Map connector exceptions to safe HTTP responses."""
    if isinstance(exc, PrometheusQueryError):
        return _error(400, "INVALID_QUERY", str(exc))
    if isinstance(exc, PrometheusAPIError):
        # Pass through 4xx from Prometheus (bad query etc.), else 502
        if 400 <= exc.status_code < 500:
            return _error(exc.status_code, "PROMETHEUS_API_ERROR", str(exc))
        return _error(502, "PROMETHEUS_API_ERROR", "Prometheus returned an error")
    if isinstance(exc, PrometheusUnavailableError):
        return _error(502, "PROMETHEUS_UNAVAILABLE", "Prometheus is unreachable")
    return _error(502, "CONNECTOR_ERROR", "Connector request failed")


@router.get(
    "/connectors/prometheus/health",
    response_model=ConnectorHealthResponse,
)
async def prometheus_connector_health(
    connector: PrometheusConnector = Depends(get_connector),
) -> ConnectorHealthResponse | JSONResponse:
    """Check whether the configured Prometheus instance is reachable."""
    try:
        result = await connector.health_check()
        return ConnectorHealthResponse(connector="prometheus", **result)
    finally:
        await connector.aclose()


@router.get("/metrics/query", response_model=None)
async def prometheus_instant_query(
    query: Annotated[str, Query(min_length=1, description="PromQL expression")],
    connector: PrometheusConnector = Depends(get_connector),
) -> dict[str, Any] | JSONResponse:
    """Run an instant PromQL query against Prometheus."""
    try:
        payload = await connector.query(query)
        if payload.get("status") == "error":
            return _error(
                400,
                "PROMQL_ERROR",
                str(payload.get("error", "query failed")),
            )
        return payload
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.post("/metrics/query-range", response_model=None)
async def prometheus_range_query(
    body: PrometheusRangeQueryRequest,
    connector: PrometheusConnector = Depends(get_connector),
) -> dict[str, Any] | JSONResponse:
    """Run a range PromQL query against Prometheus."""
    try:
        payload = await connector.query_range(
            promql=body.query,
            start=body.start,
            end=body.end,
            step=body.step,
        )
        if payload.get("status") == "error":
            return _error(
                400,
                "PROMQL_ERROR",
                str(payload.get("error", "query failed")),
            )
        return payload
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()
