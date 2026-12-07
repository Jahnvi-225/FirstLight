"""Async ShopPulse application connector.

Read-only client for ShopPulse's HTTP API: liveness, readiness, build info,
and fault-scenario metadata. Never activates or modifies faults.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from src.connectors.errors import ConnectorError


class ShopPulseUnavailableError(ConnectorError):
    """ShopPulse cannot be reached (connect error or timeout)."""


class ShopPulseAPIError(ConnectorError):
    """ShopPulse returned an unsuccessful/unexpected HTTP response."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        super().__init__(f"ShopPulse API returned HTTP {status_code}")
        self.status_code = status_code
        self.detail = detail


class ShopPulseAuthError(ConnectorError):
    """Demo/admin token missing or rejected."""


class ShopPulseConnector:
    """Async read-only client for the ShopPulse API."""

    def __init__(
        self,
        base_url: str,
        demo_token: str = "",
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._demo_token = demo_token
        headers = {"authorization": f"Bearer {demo_token}"} if demo_token else {}
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "ShopPulseConnector":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------
    # Health probes
    # ------------------------------------------------------------------
    async def health_check(self) -> dict[str, Any]:
        """Connector health: GET /health/live. Reports reachability honestly."""
        started = time.perf_counter()
        try:
            resp = await self._client.get("/health/live")
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            reachable = resp.status_code == 200
            return {
                "reachable": reachable,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "detail": "ok" if reachable else f"unexpected status {resp.status_code}",
            }
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException, httpx.HTTPError) as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": type(exc).__name__,
            }

    async def health_live(self) -> dict[str, Any]:
        """GET /health/live - process liveness + build identity."""
        return await self._get_json("/health/live")

    async def health_ready(self) -> dict[str, Any]:
        """GET /health/ready - readiness incl. DB check.

        Returns the payload plus ``http_status``; a 503 means 'not ready'
        (a valid, honest answer), not a connector failure.
        """
        return await self._get_json("/health/ready", tolerate_statuses={503})

    async def get_health(self) -> dict[str, Any]:
        """GET /api/health - full health + build info. Tolerates 503."""
        return await self._get_json("/api/health", tolerate_statuses={503})

    async def get_fault_catalog(self) -> dict[str, Any]:
        """GET /__demo/faults - read-only fault scenario catalog + active faults.

        Requires SHOPPULSE_DEMO_TOKEN. Raises ShopPulseAuthError on 401/403,
        ShopPulseAPIError(404) when fault endpoints are disabled (production).
        """
        if not self._demo_token:
            raise ShopPulseAuthError("SHOPPULSE_DEMO_TOKEN is not configured")
        return await self._get_json("/__demo/faults", tolerate_statuses=set())

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    async def _get_json(
        self, path: str, tolerate_statuses: set[int] | None = None
    ) -> dict[str, Any]:
        tolerate = tolerate_statuses or set()
        try:
            resp = await self._client.get(path)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException) as exc:
            raise ShopPulseUnavailableError("ShopPulse is unreachable or timed out") from exc
        except httpx.HTTPError as exc:
            raise ShopPulseUnavailableError("ShopPulse request failed") from exc

        if resp.status_code in (401, 403):
            raise ShopPulseAuthError("ShopPulse rejected the demo token")

        if resp.status_code != 200 and resp.status_code not in tolerate:
            detail = ""
            try:
                detail = str(resp.json().get("error", {}).get("message", ""))[:200]
            except Exception:
                detail = resp.text[:200]
            raise ShopPulseAPIError(resp.status_code, detail)

        try:
            payload = resp.json()
        except ValueError as exc:
            raise ShopPulseAPIError(resp.status_code, "invalid JSON response") from exc

        if not isinstance(payload, dict):
            raise ShopPulseAPIError(resp.status_code, "malformed ShopPulse response")

        payload["http_status"] = resp.status_code
        return payload
