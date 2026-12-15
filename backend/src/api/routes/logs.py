"""Loki connector status and log query endpoints."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from src.config.settings import Settings, get_settings
from src.connectors.errors import ConnectorError
from src.connectors.loki import (
    LokiAPIError,
    LokiConnector,
    LokiQueryError,
    LokiUnavailableError,
)
from src.schemas.logs import (
    LokiHealthResponse,
    LokiLabelValuesResponse,
    LokiLabelsResponse,
    LokiQueryRequest,
    LokiQueryResponse,
)
from src.api.deps import require_admin

router = APIRouter(prefix="/api/v1", tags=["logs"], dependencies=[Depends(require_admin)])


def get_loki_connector(settings: Settings = Depends(get_settings)) -> LokiConnector:
    """Dependency: build a Loki connector from settings."""
    return LokiConnector(
        base_url=settings.loki_url,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def _map_connector_error(exc: ConnectorError) -> JSONResponse:
    """Map connector exceptions to safe HTTP responses."""
    if isinstance(exc, LokiQueryError):
        return _error(400, "INVALID_QUERY", str(exc))
    if isinstance(exc, LokiAPIError):
        if 400 <= exc.status_code < 500:
            return _error(exc.status_code, "LOKI_API_ERROR", str(exc))
        return _error(502, "LOKI_API_ERROR", "Loki returned an error")
    if isinstance(exc, LokiUnavailableError):
        return _error(502, "LOKI_UNAVAILABLE", "Loki is unreachable")
    return _error(502, "CONNECTOR_ERROR", "Connector request failed")


@router.get("/connectors/loki/health")
async def loki_connector_health(
    connector: LokiConnector = Depends(get_loki_connector),
) -> LokiHealthResponse:
    """Check whether the configured Loki instance is ready."""
    try:
        result = await connector.health_check()
        return LokiHealthResponse(connector="loki", **result)
    finally:
        await connector.aclose()


@router.get("/logs/labels", response_model=None)
async def loki_labels(
    connector: LokiConnector = Depends(get_loki_connector),
) -> LokiLabelsResponse | JSONResponse:
    """List all available Loki label names."""
    try:
        labels = await connector.get_labels()
        return LokiLabelsResponse(status="success", labels=labels)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/logs/labels/{label_name}/values", response_model=None)
async def loki_label_values(
    label_name: str,
    connector: LokiConnector = Depends(get_loki_connector),
) -> LokiLabelValuesResponse | JSONResponse:
    """List values for a specific Loki label."""
    try:
        values = await connector.get_label_values(label_name)
        return LokiLabelValuesResponse(status="success", label=label_name, values=values)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.post("/logs/query", response_model=None)
async def loki_query(
    body: LokiQueryRequest,
    connector: LokiConnector = Depends(get_loki_connector),
) -> LokiQueryResponse | JSONResponse:
    """Run a LogQL range query against Loki."""
    try:
        payload = await connector.query_range(
            query=body.query,
            start=body.start,
            end=body.end,
            limit=body.limit,
            direction=body.direction,
        )
        return LokiQueryResponse.model_validate(payload)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.post("/logs/errors", response_model=None)
async def loki_errors(
    container: Annotated[
        str, Query(description="Container name filter, e.g. shoppulse-api")
    ] = "shoppulse-api",
    start: Annotated[float | None, Query(description="Unix seconds")] = None,
    end: Annotated[float | None, Query(description="Unix seconds")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    direction: Annotated[str, Query(pattern="^(forward|backward)$")] = "backward",
    connector: LokiConnector = Depends(get_loki_connector),
) -> LokiQueryResponse | JSONResponse:
    """Convenience endpoint: error-level logs for a container."""
    try:
        payload = await connector.search_errors(
            container=container,
            start=start,
            end=end,
            limit=limit,
            direction=direction,  # type: ignore[arg-type]
        )
        return LokiQueryResponse.model_validate(payload)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()
