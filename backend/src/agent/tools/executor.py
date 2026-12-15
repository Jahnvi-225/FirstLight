"""MCP tool executor for the investigation agent.

All operational data flows through the OpsPilot MCP server
(Streamable HTTP). The executor enforces the read-only tool allowlist,
the per-investigation tool budget, a query cache, per-call timeouts,
and produces a full audit trail.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from src.config.settings import get_settings

# The 11 approved read-only MCP tools - nothing else may be invoked.
ALLOWED_TOOLS: frozenset[str] = frozenset({
    "prometheus_query",
    "prometheus_range_query",
    "loki_query",
    "loki_search_errors",
    "loki_get_labels",
    "shoppulse_health",
    "shoppulse_build_info",
    "shoppulse_fault_catalog",
    "app_health_check",
    "github_get_repository",
    "github_get_commits",
    "github_get_commit_details",
})

TOOL_BUDGET = 40
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MCP_URL = "http://localhost:8000/mcp/"


@dataclass
class ToolCallRecord:
    """Audit entry for one tool invocation."""

    tool: str
    arguments: dict[str, Any]
    duration_ms: float
    ok: bool
    cached: bool = False
    error: str | None = None


@dataclass
class ToolResult:
    """Normalized result of an MCP tool call."""

    ok: bool
    tool: str
    arguments: dict[str, Any]
    result: Any = None
    error: str | None = None
    error_code: str | None = None
    duration_ms: float = 0.0
    cached: bool = False


class McpExecutor:
    """Async client for the OpsPilot MCP server.

    Lifecycle::

        async with McpExecutor.from_settings() as ex:
            result = await ex.call("prometheus_query", {"query": "up"})
    """

    def __init__(
        self,
        mcp_url: str = DEFAULT_MCP_URL,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        tool_budget: int = TOOL_BUDGET,
        context_token: str | None = None,
    ) -> None:
        self._url = mcp_url
        self._timeout = timeout_seconds
        self._budget = tool_budget
        self._context_token = context_token
        self._calls_made = 0
        self._cache: dict[str, Any] = {}
        self._audit: list[ToolCallRecord] = []
        self._available_tools: set[str] = set()
        self._http_ctx = None
        self._session: ClientSession | None = None
        self._httpx_client: httpx2.AsyncClient | None = None

    @classmethod
    def from_settings(cls, context_token: str | None = None) -> "McpExecutor":
        settings = get_settings()
        return cls(
            mcp_url=getattr(settings, "mcp_url", DEFAULT_MCP_URL),
            timeout_seconds=settings.http_timeout_seconds * 3,
            context_token=context_token,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def __aenter__(self) -> "McpExecutor":
        if self._context_token:
            self._httpx_client = httpx2.AsyncClient(
                headers={"X-OpsPilot-Context": self._context_token}
            )
        self._http_ctx = streamable_http_client(
            self._url, http_client=self._httpx_client
        )
        read, write = await self._http_ctx.__aenter__()
        self._session = ClientSession(read, write)
        await self._session.__aenter__()
        try:
            await asyncio.wait_for(self._session.initialize(), timeout=self._timeout)
            tools = await asyncio.wait_for(self._session.list_tools(), timeout=self._timeout)
            self._available_tools = {t.name for t in tools.tools}
        except Exception:
            await self._safe_close()
            raise
        return self

    async def __aexit__(self, *args: object) -> None:
        await self._safe_close()

    async def _safe_close(self) -> None:
        try:
            if self._session is not None:
                await self._session.__aexit__(None, None, None)
        except Exception:
            pass
        try:
            if self._http_ctx is not None:
                await self._http_ctx.__aexit__(None, None, None)
        except Exception:
            pass
        try:
            if self._httpx_client is not None:
                await self._httpx_client.aclose()
        except Exception:
            pass
        self._session = None
        self._http_ctx = None
        self._httpx_client = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------
    @property
    def calls_made(self) -> int:
        return self._calls_made

    @property
    def audit_trail(self) -> list[ToolCallRecord]:
        return list(self._audit)

    @property
    def available_tools(self) -> set[str]:
        return set(self._available_tools)

    # ------------------------------------------------------------------
    # Invocation
    # ------------------------------------------------------------------
    async def call(self, tool: str, arguments: dict[str, Any] | None = None) -> ToolResult:
        """Invoke an approved MCP tool. Never raises for tool-level failures."""
        args = arguments or {}
        started = time.perf_counter()

        # --- validation (before any network/budget cost) ---
        if tool not in ALLOWED_TOOLS:
            return self._record(tool, args, started, ok=False,
                                error=f"tool '{tool}' is not in the read-only allowlist",
                                error_code="TOOL_NOT_ALLOWED")
        if self._available_tools and tool not in self._available_tools:
            return self._record(tool, args, started, ok=False,
                                error=f"tool '{tool}' not offered by MCP server",
                                error_code="TOOL_UNAVAILABLE")

        # --- cache (checked before budget: hits are free) ---
        cache_key = json.dumps({"t": tool, "a": args}, sort_keys=True, default=str)
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            self._audit.append(ToolCallRecord(tool, args, 0.0, ok=cached.ok, cached=True,
                                              error=cached.error))
            return ToolResult(ok=cached.ok, tool=tool, arguments=args,
                              result=cached.result, error=cached.error,
                              error_code=cached.error_code, duration_ms=0.0, cached=True)

        if self._calls_made >= self._budget:
            return self._record(tool, args, started, ok=False,
                                error=f"tool budget exhausted ({self._budget})",
                                error_code="BUDGET_EXCEEDED")

        # --- invoke ---
        self._calls_made += 1
        try:
            raw = await asyncio.wait_for(
                self._session.call_tool(tool, args), timeout=self._timeout
            )
            result, error, code = self._parse_result(raw)
            ok = error is None
        except asyncio.TimeoutError:
            result, error, code, ok = None, f"tool call timed out after {self._timeout}s", "TIMEOUT", False
        except Exception as exc:  # MCPError, connection drops, etc.
            result, error, code, ok = None, f"MCP call failed: {type(exc).__name__}", "MCP_ERROR", False

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        tool_result = ToolResult(ok=ok, tool=tool, arguments=args, result=result,
                                 error=error, error_code=code, duration_ms=duration_ms)
        self._cache[cache_key] = tool_result
        self._audit.append(ToolCallRecord(tool, args, duration_ms, ok=ok, error=error))
        return tool_result

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _record(self, tool, args, started, *, ok, error=None, error_code=None) -> ToolResult:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        result = ToolResult(ok=ok, tool=tool, arguments=args, error=error,
                            error_code=error_code, duration_ms=duration_ms)
        self._audit.append(ToolCallRecord(tool, args, duration_ms, ok=ok, error=error))
        return result

    @staticmethod
    def _parse_result(raw: Any) -> tuple[Any, str | None, str | None]:
        """Extract structured content from an MCP CallToolResult.

        Our tools return JSON text in content[0].text; also handles
        structured_content when the SDK provides it.
        """
        # structured content first (SDK may populate it)
        structured = getattr(raw, "structured_content", None)
        if structured:
            return structured, None, None

        content = getattr(raw, "content", None) or []
        texts = [getattr(c, "text", None) for c in content]
        texts = [t for t in texts if t]
        if not texts:
            return None, "tool returned no content", "EMPTY_RESULT"

        combined = "\n".join(texts)
        try:
            return json.loads(combined), None, None
        except ValueError:
            # Non-JSON text is still valid evidence
            return {"text": combined}, None, None
