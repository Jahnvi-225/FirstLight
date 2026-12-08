"""Tests for the MCP server and its tools (mocked connectors)."""

import pytest

from src.connectors.errors import ConnectorError
from src.connectors.loki import LokiQueryError, LokiUnavailableError
from src.connectors.prometheus import (
    PrometheusAPIError,
    PrometheusQueryError,
    PrometheusUnavailableError,
)
from src.connectors.shoppulse import ShopPulseAuthError, ShopPulseUnavailableError
from src.connectors.github import GitHubAPIError, GitHubQueryError, GitHubUnavailableError
from src.mcp_server.server import mcp
from src.mcp_server.tools import github_tools, loki_tools, prometheus_tools, shoppulse_tools


# ---------------------------------------------------------------------------
# Server / registration
# ---------------------------------------------------------------------------
async def test_server_initialized():
    assert mcp.name == "opspilot"


async def test_tools_registered():
    tools = await mcp.list_tools()
    names = {t.name for t in tools}
    expected = {
        "prometheus_query", "prometheus_range_query",
        "loki_query", "loki_search_errors", "loki_get_labels",
        "shoppulse_health", "shoppulse_build_info", "shoppulse_fault_catalog",
        "github_get_repository", "github_get_commits", "github_get_commit_details",
    }
    assert expected <= names


async def test_no_write_or_remediation_tools():
    tools = await mcp.list_tools()
    names = {t.name.lower() for t in await mcp.list_tools()}
    forbidden = [n for n in names if any(w in n for w in ("restart", "stop", "fault_activate", "delete", "write", "execute", "deploy", "rollback", "create_commit", "push"))]
    assert forbidden == [], f"unexpected write-capable tools: {forbidden}"


# ---------------------------------------------------------------------------
# Mock connectors
# ---------------------------------------------------------------------------
class MockPrometheus:
    def __init__(self, payload=None, error=None):
        self._payload = payload or {"status": "success", "data": {"resultType": "vector", "result": []}}
        self._error = error
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def query(self, q):
        self.calls.append(("query", q))
        if self._error:
            raise self._error
        return self._payload

    async def query_range(self, q, start, end, step):
        self.calls.append(("range", q, start, end, step))
        if self._error:
            raise self._error
        return self._payload


class MockLoki(MockPrometheus):
    async def query_range(self, query, start, end, limit=100, direction="backward"):
        self.calls.append(("loki_range", query, start, end, limit, direction))
        if self._error:
            raise self._error
        return self._payload

    async def search_errors(self, container="shoppulse-api", start=None, end=None, limit=100, direction="backward"):
        self.calls.append(("errors", container))
        if self._error:
            raise self._error
        return self._payload

    async def get_labels(self):
        if self._error:
            raise self._error
        return ["container", "service", "level"]


class MockShopPulse(MockPrometheus):
    async def get_health(self):
        if self._error:
            raise self._error
        return {"status": "ok", "service": "shoppulse-api", "version": "1.0.0", "buildId": "b1", "gitSha": "abc", "checks": {}, "http_status": 200}

    async def get_fault_catalog(self):
        if self._error:
            raise self._error
        return {"data": {"active": [], "scenarios": [{"name": "apiFailure"}], "notes": {}}}


class MockGitHub(MockPrometheus):
    async def get_repository(self):
        if self._error:
            raise self._error
        return {"name": "FirstLight", "full_name": "Jahnvi-225/FirstLight", "default_branch": "main", "private": False}

    async def get_commits(self, branch=None, limit=10, since=None, until=None):
        if self._error:
            raise self._error
        return [{"sha": "abc1234", "commit": {"message": "msg\nbody", "author": {"name": "A", "date": "d"}}, "html_url": "u"}]

    async def get_commit_details(self, sha):
        if self._error:
            raise self._error
        return {"sha": sha, "commit": {"message": "m", "author": {}, "committer": {}}, "files": [{"filename": "f.ts", "status": "added", "additions": 1, "deletions": 0, "changes": 1}], "stats": {}, "parents": [], "html_url": "u"}


def patch(mod, conn):
    orig = mod._make_connector
    mod._make_connector = lambda: conn
    return orig


@pytest.fixture(autouse=True)
def restore_connectors():
    originals = {
        "prom": prometheus_tools._make_connector,
        "loki": loki_tools._make_connector,
        "shop": shoppulse_tools._make_connector,
        "gh": github_tools._make_connector,
    }
    yield
    prometheus_tools._make_connector = originals["prom"]
    loki_tools._make_connector = originals["loki"]
    shoppulse_tools._make_connector = originals["shop"]
    github_tools._make_connector = originals["gh"]


# ---------------------------------------------------------------------------
# Prometheus tools
# ---------------------------------------------------------------------------
async def test_prometheus_query_success():
    conn = MockPrometheus()
    patch(prometheus_tools, conn)
    result = await prometheus_tools.prometheus_query("up")
    assert result["status"] == "success"
    assert ("query", "up") in conn.calls


async def test_prometheus_query_empty():
    result = await prometheus_tools.prometheus_query("   ")
    assert result["status"] == "error"
    assert result["error"]["code"] == "INVALID_QUERY"


async def test_prometheus_range_query_success():
    conn = MockPrometheus()
    patch(prometheus_tools, conn)
    result = await prometheus_tools.prometheus_range_query("up", 1000, 2000, "30s")
    assert result["status"] == "success"
    assert ("range", "up", 1000, 2000, "30s") in conn.calls


async def test_prometheus_range_query_bad_range():
    result = await prometheus_tools.prometheus_range_query("up", 2000, 1000)
    assert result["error"]["code"] == "INVALID_QUERY"


async def test_prometheus_range_query_too_large():
    result = await prometheus_tools.prometheus_range_query("up", 0, 8 * 24 * 3600)
    assert result["error"]["code"] == "INVALID_QUERY"


async def test_prometheus_query_unavailable():
    conn = MockPrometheus(error=PrometheusUnavailableError("down"))
    patch(prometheus_tools, conn)
    result = await prometheus_tools.prometheus_query("up")
    assert result["error"]["code"] == "PROMETHEUS_UNAVAILABLE"


async def test_prometheus_query_bad_query():
    conn = MockPrometheus(error=PrometheusQueryError("empty"))
    patch(prometheus_tools, conn)
    result = await prometheus_tools.prometheus_query("")
    assert result["error"]["code"] == "INVALID_QUERY"


# ---------------------------------------------------------------------------
# Loki tools
# ---------------------------------------------------------------------------
async def test_loki_query_success():
    conn = MockLoki(payload={"status": "success", "entries": [{"line": "x"}]})
    patch(loki_tools, conn)
    result = await loki_tools.loki_query("{a=\"b\"}", 1000, 2000, limit=10, direction="forward")
    assert result["status"] == "success"
    assert ("loki_range", "{a=\"b\"}", 1000, 2000, 10, "forward") in conn.calls


async def test_loki_query_invalid():
    result = await loki_tools.loki_query("{a=\"b\"}", 2000, 1000)
    assert result["error"]["code"] == "INVALID_QUERY"


async def test_loki_query_unavailable():
    conn = MockLoki(error=LokiUnavailableError("down"))
    patch(loki_tools, conn)
    result = await loki_tools.loki_query("{a=\"b\"}", 0, 100)
    assert result["error"]["code"] == "LOKI_UNAVAILABLE"


async def test_loki_search_errors_success():
    conn = MockLoki(payload={"status": "success", "entries": []})
    patch(loki_tools, conn)
    result = await loki_tools.loki_search_errors(container="shoppulse-payment")
    assert result["status"] == "success"
    assert conn.calls[0][1] == "shoppulse-payment"


async def test_loki_get_labels_success():
    conn = MockLoki()
    patch(loki_tools, conn)
    result = await loki_tools.loki_get_labels()
    assert result["labels"] == ["container", "service", "level"]


# ---------------------------------------------------------------------------
# ShopPulse tools
# ---------------------------------------------------------------------------
async def test_shoppulse_health_success():
    conn = MockShopPulse()
    patch(shoppulse_tools, conn)
    result = await shoppulse_tools.shoppulse_health()
    assert result["status"] == "success"
    assert result["health"]["service"] == "shoppulse-api"
    assert "http_status" not in result["health"]


async def test_shoppulse_build_info():
    conn = MockShopPulse()
    patch(shoppulse_tools, conn)
    result = await shoppulse_tools.shoppulse_build_info()
    assert result["build"]["git_sha"] == "abc"


async def test_shoppulse_fault_catalog():
    conn = MockShopPulse()
    patch(shoppulse_tools, conn)
    result = await shoppulse_tools.shoppulse_fault_catalog()
    assert result["scenarios"][0]["name"] == "apiFailure"
    assert result["active_faults"] == []


async def test_shoppulse_auth_error():
    conn = MockShopPulse(error=ShopPulseAuthError("no token"))
    patch(shoppulse_tools, conn)
    result = await shoppulse_tools.shoppulse_fault_catalog()
    assert result["error"]["code"] == "AUTH_ERROR"


async def test_shoppulse_unavailable():
    conn = MockShopPulse(error=ShopPulseUnavailableError("down"))
    patch(shoppulse_tools, conn)
    result = await shoppulse_tools.shoppulse_health()
    assert result["error"]["code"] == "SHOPPULSE_UNAVAILABLE"


# ---------------------------------------------------------------------------
# GitHub tools
# ---------------------------------------------------------------------------
async def test_github_repository():
    conn = MockGitHub()
    patch(github_tools, conn)
    result = await github_tools.github_get_repository()
    assert result["repository"]["default_branch"] == "main"


async def test_github_commits():
    conn = MockGitHub()
    patch(github_tools, conn)
    result = await github_tools.github_get_commits(limit=5)
    assert result["count"] == 1
    assert result["commits"][0]["sha"] == "abc1234"


async def test_github_commit_details():
    conn = MockGitHub()
    patch(github_tools, conn)
    result = await github_tools.github_get_commit_details("abc1234")
    assert result["commit"]["files"][0]["filename"] == "f.ts"


async def test_github_invalid_sha():
    conn = MockGitHub(error=GitHubQueryError("invalid SHA"))
    patch(github_tools, conn)
    result = await github_tools.github_get_commit_details("bad!!")
    assert result["error"]["code"] == "INVALID_QUERY"


async def test_github_unavailable():
    conn = MockGitHub(error=GitHubUnavailableError("down"))
    patch(github_tools, conn)
    result = await github_tools.github_get_repository()
    assert result["error"]["code"] == "GITHUB_UNAVAILABLE"


async def test_github_api_error():
    conn = MockGitHub(error=GitHubAPIError(404, "Not Found"))
    patch(github_tools, conn)
    result = await github_tools.github_get_repository()
    assert result["error"]["code"] == "GITHUB_API_ERROR"


async def test_connector_error_base():
    conn = MockPrometheus(error=ConnectorError("generic"))
    patch(prometheus_tools, conn)
    result = await prometheus_tools.prometheus_query("up")
    assert result["error"]["code"] == "CONNECTOR_ERROR"
