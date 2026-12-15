"""Async Loki HTTP connector.

Read-only client for Loki's HTTP API (labels, label values, log range queries).
Reusable for any Loki instance - it knows nothing about specific services.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Literal

import httpx

from src.connectors.errors import ConnectorError


class LokiUnavailableError(ConnectorError):
    """Loki cannot be reached (connect error or timeout)."""


class LokiAPIError(ConnectorError):
    """Loki returned an unsuccessful HTTP response."""

    def __init__(self, status_code: int, detail: str = "") -> None:
        super().__init__(f"Loki API returned HTTP {status_code}")
        self.status_code = status_code
        self.detail = detail


class LokiQueryError(ConnectorError):
    """Invalid query input or Loki-reported query error."""

    def __init__(self, message: str, error_type: str | None = None) -> None:
        super().__init__(message)
        self.error_type = error_type


# Loki label names: alphanumeric + underscore, must start with letter/underscore
_LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ns_to_iso(ts_ns: str | int) -> str | None:
    """Convert a nanosecond epoch string/int to an ISO-8601 UTC string."""
    try:
        ns = int(ts_ns)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).isoformat()


class LokiConnector:
    """Async read-only client for the Loki HTTP API."""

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
        await self._client.aclose()

    async def __aenter__(self) -> "LokiConnector":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    async def health_check(self) -> dict[str, Any]:
        """Check Loki readiness via GET /ready.

        Returns structured health info; never raises on connectivity issues.
        """
        started = time.perf_counter()
        try:
            resp = await self._client.get("/ready")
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

    # ------------------------------------------------------------------
    # Labels
    # ------------------------------------------------------------------
    async def get_labels(self) -> list[str]:
        """Return all Loki label names (GET /loki/api/v1/labels)."""
        payload = await self._get("/loki/api/v1/labels")
        data = payload.get("data")
        if not isinstance(data, list):
            raise LokiAPIError(200, "malformed labels response")
        return [str(x) for x in data]

    async def get_label_values(self, label_name: str) -> list[str]:
        """Return values for a label (GET /loki/api/v1/label/{name}/values).

        Raises LokiQueryError for invalid label names.
        """
        if not _LABEL_RE.match(label_name):
            raise LokiQueryError(f"invalid label name: {label_name!r}")
        payload = await self._get(f"/loki/api/v1/label/{label_name}/values")
        data = payload.get("data")
        if not isinstance(data, list):
            raise LokiAPIError(200, "malformed label values response")
        return [str(x) for x in data]

    # ------------------------------------------------------------------
    # Log queries
    # ------------------------------------------------------------------
    async def query_range(
        self,
        query: str,
        start: float,
        end: float,
        limit: int = 100,
        direction: Literal["forward", "backward"] = "backward",
    ) -> dict[str, Any]:
        """Search logs over a time range (GET /loki/api/v1/query_range).

        Args:
            query: LogQL expression (e.g. ``{container="shoppulse-api"}``).
            start: Range start, unix seconds.
            end: Range end, unix seconds (must be >= start).
            limit: Max entries, 1-1000.
            direction: ``backward`` = newest first, ``forward`` = oldest first.

        Returns parsed entries plus raw stats. Raises ConnectorError subclasses.
        """
        self._validate(query, start, end, limit)
        payload = await self._get(
            "/loki/api/v1/query_range",
            params={
                "query": query,
                "start": int(start * 1e9),
                "end": int(end * 1e9),
                "limit": limit,
                "direction": direction,
            },
        )
        return self._parse_streams(payload)

    async def search_errors(
        self,
        container: str = "shoppulse-api",
        start: float | None = None,
        end: float | None = None,
        limit: int = 100,
        direction: Literal["forward", "backward"] = "backward",
    ) -> dict[str, Any]:
        """Convenience helper: error-level logs for a container.

        Uses ``{container="<name>"} | json | level="error"`` and additionally
        keeps non-JSON error lines via a fallback ``|= "error"`` is NOT applied -
        callers wanting raw substring search should use query_range directly.
        """
        now = time.time()
        s = start if start is not None else now - 3600
        e = end if end is not None else now
        logql = f'{{container="{container}"}} | json | level="error"'
        return await self.query_range(logql, s, e, limit, direction)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @staticmethod
    def _validate(query: str, start: float, end: float, limit: int) -> None:
        if not query or not query.strip():
            raise LokiQueryError("query must not be empty")
        if end < start:
            raise LokiQueryError("end must be greater than or equal to start")
        if start < 0:
            raise LokiQueryError("start must be a non-negative unix timestamp")
        if not (1 <= limit <= 1000):
            raise LokiQueryError("limit must be between 1 and 1000")

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            resp = await self._client.get(path, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException) as exc:
            raise LokiUnavailableError("Loki is unreachable or timed out") from exc
        except httpx.HTTPError as exc:
            raise LokiUnavailableError("Loki request failed") from exc

        try:
            payload = resp.json()
        except ValueError:
            payload = None

        # Loki reports query errors in the body even on HTTP 400
        if isinstance(payload, dict) and payload.get("status") == "error":
            raise LokiQueryError(
                str(payload.get("error", "query failed")),
                error_type=payload.get("errorType"),
            )

        if resp.status_code != 200:
            detail = ""
            try:
                detail = str((payload or {}).get("error", ""))[:200] if isinstance(payload, dict) else ""
            except Exception:
                detail = ""
            if not detail:
                detail = resp.text[:200]
            raise LokiAPIError(resp.status_code, detail)

        if not isinstance(payload, dict):
            raise LokiAPIError(resp.status_code, "malformed Loki response")
        return payload

    @staticmethod
    def _parse_streams(payload: dict[str, Any]) -> dict[str, Any]:
        """Convert Loki stream result into flat log entries."""
        data = payload.get("data") or {}
        streams = data.get("result")
        if streams is None:
            raise LokiAPIError(200, "malformed query_range response")

        entries: list[dict[str, Any]] = []
        for stream in streams:
            if not isinstance(stream, dict):
                continue
            labels = {k: v for k, v in (stream.get("stream") or {}).items()}
            values = stream.get("values") or []
            for ts_ns, line in values:
                parsed: dict[str, Any] | None = None
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        parsed = obj
                except (ValueError, TypeError):
                    parsed = None
                entries.append(
                    {
                        "timestamp": _ns_to_iso(ts_ns),
                        "line": line,
                        "labels": labels,
                        "parsed_fields": parsed,
                    }
                )

        return {
            "status": "success",
            "result_type": data.get("resultType"),
            "entries": entries,
            "stats": payload.get("stats"),
        }
