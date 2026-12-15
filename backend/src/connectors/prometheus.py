"""Async Prometheus HTTP connector.

Read-only client for the Prometheus HTTP API. Reusable for any Prometheus
instance - it knows nothing about specific monitored applications.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from src.connectors.errors import ConnectorError


class PrometheusUnavailableError(ConnectorError):
    """Prometheus cannot be reached (connect error or timeout)."""


class PrometheusAPIError(ConnectorError):
    """Prometheus returned an unsuccessful HTTP response."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        super().__init__(f"Prometheus API returned HTTP {status_code}")
        self.status_code = status_code
        self.detail = detail


class PrometheusQueryError(ConnectorError):
    """Prometheus accepted the request but reported a query error."""

    def __init__(self, message: str, error_type: str | None = None) -> None:
        super().__init__(message)
        self.error_type = error_type


class PrometheusConnector:
    """Async client for Prometheus instant and range queries."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 10.0,
        token: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def __aenter__(self) -> "PrometheusConnector":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    async def health_check(self) -> dict[str, Any]:
        """Check whether Prometheus is reachable via its /-/healthy endpoint.

        Returns a dict with reachable/status_code/latency_ms/detail.
        Never raises - connectivity problems are reported, not thrown.
        """
        started = time.perf_counter()
        try:
            resp = await self._client.get("/-/healthy")
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            reachable = resp.status_code == 200
            return {
                "reachable": reachable,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "detail": "ok" if reachable else f"unexpected status {resp.status_code}",
            }
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException) as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": type(exc).__name__,
            }
        except httpx.HTTPError as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": type(exc).__name__,
            }

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    async def query(self, promql: str) -> dict[str, Any]:
        """Run an instant PromQL query (GET /api/v1/query).

        Returns the parsed Prometheus JSON response body.
        Raises ConnectorError subclasses on transport/API failures.
        """
        self._validate_query(promql)
        payload = await self._get("/api/v1/query", params={"query": promql})
        return self._unwrap(payload)

    async def query_range(
        self,
        promql: str,
        start: float,
        end: float,
        step: str | float,
    ) -> dict[str, Any]:
        """Run a range PromQL query (GET /api/v1/query_range).

        Args:
            promql: PromQL expression.
            start: Range start as unix seconds.
            end: Range end as unix seconds (must be >= start).
            step: Resolution step - e.g. ``"15s"`` or a number of seconds.

        Returns the parsed Prometheus JSON response body.
        """
        self._validate_query(promql)
        if end < start:
            raise PrometheusQueryError("end must be greater than or equal to start")
        if start < 0:
            raise PrometheusQueryError("start must be a non-negative unix timestamp")
        payload = await self._get(
            "/api/v1/query_range",
            params={"query": promql, "start": start, "end": end, "step": step},
        )
        return self._unwrap(payload)

    async def metric_names(self) -> list[str]:
        """All metric names known to Prometheus (__name__ label values)."""
        payload = await self._get("/api/v1/label/__name__/values", {})
        return [str(n) for n in (payload.get("data") or [])]

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _validate_query(promql: str) -> None:
        if not promql or not promql.strip():
            raise PrometheusQueryError("query must not be empty")

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            resp = await self._client.get(path, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException) as exc:
            raise PrometheusUnavailableError(
                "Prometheus is unreachable or timed out"
            ) from exc
        except httpx.HTTPError as exc:
            raise PrometheusUnavailableError(
                "Prometheus request failed"
            ) from exc

        if resp.status_code != 200:
            detail = ""
            try:
                detail = str(resp.json().get("error", ""))[:200]
            except Exception:
                detail = resp.text[:200]
            raise PrometheusAPIError(resp.status_code, detail)

        try:
            return resp.json()
        except ValueError as exc:
            raise PrometheusAPIError(resp.status_code, "invalid JSON response") from exc

    @staticmethod
    def _unwrap(payload: dict[str, Any]) -> dict[str, Any]:
        """Return the payload as-is; Prometheus-level errors stay visible."""
        return payload
