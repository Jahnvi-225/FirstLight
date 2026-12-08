"""Tests for the MCP executor (mocked session, no live MCP server)."""

import asyncio

import pytest

from src.agent.tools.executor import (
    ALLOWED_TOOLS,
    McpExecutor,
    TOOL_BUDGET,
)


class FakeContent:
    def __init__(self, text):
        self.text = text


class FakeResult:
    def __init__(self, payload=None, text=None, structured=None):
        self.structured_content = structured
        self.content = [FakeContent(text)] if text is not None else []
        self._payload = payload


class FakeSession:
    """Stand-in for mcp.ClientSession."""

    def __init__(self, tools=None, responses=None, delay=0.0, fail_init=False):
        self._tools = tools if tools is not None else list(ALLOWED_TOOLS)
        self._responses = responses or {}
        self._delay = delay
        self._fail_init = fail_init
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def initialize(self):
        if self._fail_init:
            raise ConnectionError("init failed")

    async def list_tools(self):
        class T:
            def __init__(self, n):
                self.name = n
        return type("Tools", (), {"tools": [T(n) for n in self._tools]})()

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if self._delay:
            await asyncio.sleep(self._delay)
        if name in self._responses:
            r = self._responses[name]
            if isinstance(r, Exception):
                raise r
            return r
        import json
        return FakeResult(text=json.dumps({"status": "success", "echo": {"tool": name, "args": args}}))


def make_executor(session=None, **kw) -> McpExecutor:
    ex = McpExecutor(mcp_url="http://fake/mcp/", timeout_seconds=kw.pop("timeout_seconds", 5.0), **kw)
    ex._session = session or FakeSession()
    ex._available_tools = set(ex._session._tools)
    return ex


# ---------------------------------------------------------------------------
# allowlist / validation
# ---------------------------------------------------------------------------
async def test_tool_not_in_allowlist_rejected():
    ex = make_executor()
    result = await ex.call("docker_restart", {})
    assert result.ok is False
    assert result.error_code == "TOOL_NOT_ALLOWED"


async def test_tool_not_offered_by_server_rejected():
    ex = make_executor(FakeSession(tools=["prometheus_query"]))
    result = await ex.call("loki_query", {"query": "x", "start": 0, "end": 1})
    assert result.ok is False
    assert result.error_code == "TOOL_UNAVAILABLE"


# ---------------------------------------------------------------------------
# invocation + parsing
# ---------------------------------------------------------------------------
async def test_call_success_parses_json():
    ex = make_executor()
    result = await ex.call("prometheus_query", {"query": "up"})
    assert result.ok is True
    assert result.result["echo"]["tool"] == "prometheus_query"
    assert result.result["echo"]["args"] == {"query": "up"}
    assert result.duration_ms >= 0


async def test_call_non_json_text():
    ex = make_executor(FakeSession(responses={"loki_get_labels": FakeResult(text="plain text result")}))
    result = await ex.call("loki_get_labels", {})
    assert result.ok is True
    assert result.result == {"text": "plain text result"}


async def test_call_structured_content():
    ex = make_executor(FakeSession(responses={"shoppulse_health": FakeResult(structured={"status": "ok", "health": {}})}))
    result = await ex.call("shoppulse_health", {})
    assert result.ok is True
    assert result.result["status"] == "ok"


async def test_call_empty_content():
    ex = make_executor(FakeSession(responses={"github_get_repository": FakeResult()}))
    result = await ex.call("github_get_repository", {})
    assert result.ok is False
    assert result.error_code == "EMPTY_RESULT"


# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------
async def test_call_timeout():
    ex = make_executor(FakeSession(delay=0.2), timeout_seconds=0.05)
    result = await ex.call("prometheus_query", {"query": "up"})
    assert result.ok is False
    assert result.error_code == "TIMEOUT"


async def test_call_mcp_error():
    ex = make_executor(FakeSession(responses={"prometheus_query": RuntimeError("boom")}))
    result = await ex.call("prometheus_query", {"query": "up"})
    assert result.ok is False
    assert result.error_code == "MCP_ERROR"
    assert "boom" not in (result.error or "")  # no internal details leaked


async def test_aenter_failure_propagates():
    ex = McpExecutor(mcp_url="http://127.0.0.1:1/mcp/", timeout_seconds=0.5)
    with pytest.raises(Exception):
        async with ex:
            pass


# ---------------------------------------------------------------------------
# budget + cache
# ---------------------------------------------------------------------------
async def test_budget_enforcement():
    ex = make_executor(tool_budget=2)
    r1 = await ex.call("prometheus_query", {"query": "a"})
    r2 = await ex.call("prometheus_query", {"query": "b"})
    r3 = await ex.call("prometheus_query", {"query": "c"})
    assert r1.ok and r2.ok
    assert r3.ok is False
    assert r3.error_code == "BUDGET_EXCEEDED"
    assert ex.calls_made == 2


async def test_cache_hit_does_not_consume_budget():
    ex = make_executor(tool_budget=1)
    r1 = await ex.call("prometheus_query", {"query": "up"})
    r2 = await ex.call("prometheus_query", {"query": "up"})
    assert r1.ok and r2.ok
    assert r2.cached is True
    assert ex.calls_made == 1
    assert len(ex._session.calls) == 1


async def test_different_args_not_cached():
    ex = make_executor()
    await ex.call("prometheus_query", {"query": "up"})
    await ex.call("prometheus_query", {"query": "up{job=\"api\"}"})
    assert len(ex._session.calls) == 2


async def test_audit_trail_records_calls():
    ex = make_executor()
    await ex.call("prometheus_query", {"query": "up"})
    await ex.call("bad_tool", {})
    trail = ex.audit_trail
    assert len(trail) == 2
    assert trail[0].tool == "prometheus_query"
    assert trail[0].ok is True
    assert trail[1].ok is False


async def test_all_allowed_tools_are_read_only_names():
    # Guard: no mutation-ish tool may ever enter the allowlist
    banned = ("restart", "stop", "delete", "write", "deploy", "activate", "deactivate", "push", "create", "update", "execute", "shell", "docker")
    for name in ALLOWED_TOOLS:
        assert not any(b in name for b in banned), name
    assert len(ALLOWED_TOOLS) == 11
    assert TOOL_BUDGET == 40
