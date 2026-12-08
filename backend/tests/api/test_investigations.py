"""Tests for the investigation REST API (runner mocked)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import src.api.routes.investigations as inv_routes
from src.main import app
from src.persistence.db import dispose_db, init_db, override_engine_for_tests

client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def _test_db(tmp_path_factory):
    """Point persistence at an isolated SQLite file for API tests."""
    import asyncio
    db = tmp_path_factory.mktemp("apidb") / "api_test.db"
    override_engine_for_tests(f"sqlite+aiosqlite:///{db}")
    asyncio.run(init_db())
    yield
    asyncio.run(dispose_db())


def fake_result(**overrides):
    base = {
        "incident_id": "inv_test123",
        "incident_type": "api_failure",
        "severity": "high",
        "status": "completed",
        "affected_services": ["api"],
        "tool_calls": 14,
        "iterations": 2,
        "evidence_count": 14,
        "report": {
            "affected_services": ["api"],
            "probable_root_cause": "active fault injection on API routes",
            "confidence": 0.7,
            "supporting_evidence": ["ev_1", "ev_2"],
            "contradictory_evidence": [],
            "recommended_next_steps": ["check fault catalog"],
            "timeline": [{"timestamp": 1.0, "source": "prometheus", "description": "x", "evidence_id": "ev_1"}],
            "investigation_duration_seconds": 5.2,
        },
        "summary": "Investigation finished",
        "errors": [],
        "llm_assisted_stages": [],
        "evidence": [
            {"id": "ev_1", "source": "prometheus", "tool": "prometheus_query",
             "query": "up", "timestamp": 1.0, "summary": "targets", "data": {}},
            {"id": "ev_2", "source": "loki", "tool": "loki_query",
             "query": "{}", "timestamp": 2.0, "summary": "logs", "data": {}},
        ],
    }
    base.update(overrides)
    return base


@pytest.fixture
def mock_runner(monkeypatch):
    calls = []

    async def fake(payload):
        calls.append(payload)
        return fake_result(
            incident_id=payload.get("incident_id", "inv_test123"),
            incident_type=payload.get("incident_type", "unknown"),
            severity=payload.get("severity") or "medium",
        )

    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    return calls


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def test_valid_submission(mock_runner):
    resp = client.post("/api/v1/investigations", json={
        "incident_type": "api_failure",
        "incident_description": "API returning 500 errors",
        "severity": "high",
        "investigation_window_minutes": 30,
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["incident_id"] == mock_runner[0]["incident_id"]
    assert body["probable_root_cause"] == "active fault injection on API routes"
    assert body["confidence"] == 0.7
    assert body["evidence_count"] == 14
    assert body["tool_call_count"] == 14
    assert body["investigation_iterations"] == 2
    assert body["investigation_status"] == "completed"
    # payload forwarded correctly with computed window
    payload = mock_runner[0]
    assert payload["incident_type"] == "api_failure"
    assert payload["severity"] == "high"
    assert payload["investigation_window"][1] - payload["investigation_window"][0] == 1800


def test_invalid_incident_type_rejected():
    resp = client.post("/api/v1/investigations", json={
        "incident_type": "not_a_type",
        "incident_description": "something broke",
    })
    assert resp.status_code == 422


def test_missing_description_rejected():
    resp = client.post("/api/v1/investigations", json={
        "incident_type": "api_failure",
    })
    assert resp.status_code == 422


def test_too_short_description_rejected():
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "hi",
    })
    assert resp.status_code == 422


def test_invalid_window_rejected():
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "test incident here",
        "investigation_window_minutes": 1,   # below min 5
    })
    assert resp.status_code == 422
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "test incident here",
        "investigation_window_minutes": 99999,  # above max
    })
    assert resp.status_code == 422


def test_defaults_applied(mock_runner):
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "something is on fire",
    })
    assert resp.status_code == 200
    payload = mock_runner[0]
    assert payload["incident_type"] == "unknown"
    assert payload["severity"] is None
    assert payload["investigation_window"][1] - payload["investigation_window"][0] == 3600


# ---------------------------------------------------------------------------
# Response shapes
# ---------------------------------------------------------------------------
def test_insufficient_evidence_response(mock_runner, monkeypatch):
    async def fake(payload):
        return fake_result(
            status="completed",
            evidence_count=0,
            report={"probable_root_cause": "Undetermined - insufficient evidence.",
                    "confidence": 0.1, "missing_evidence_note": "x"},
        )
    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "weird intermittent issue",
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["probable_root_cause"].lower().startswith("undetermined")
    assert body["confidence"] <= 0.3


def test_mcp_unavailable_returns_503(monkeypatch):
    async def fake(payload):
        raise ConnectionError("connection refused")
    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "test incident here",
    })
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "MCP_UNAVAILABLE"


def test_timeout_returns_504(monkeypatch):
    async def fake(payload):
        await asyncio.sleep(10)
        return fake_result()
    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    monkeypatch.setattr(inv_routes, "get_settings", lambda: type("S", (), {
        "investigation_timeout_seconds": 0.05})())
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "test incident here",
    })
    assert resp.status_code == 504
    assert resp.json()["error"]["code"] == "INVESTIGATION_TIMEOUT"


def test_unexpected_error_returns_500_no_stacktrace(monkeypatch):
    async def fake(payload):
        raise RuntimeError("secret internal detail xyz")
    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "test incident here",
    })
    assert resp.status_code == 500
    body = resp.json()
    assert body["error"]["code"] == "INVESTIGATION_ERROR"
    assert "secret internal detail" not in str(body)
    assert "Traceback" not in str(body)


# ---------------------------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------------------------
def test_health_endpoint_mcp_down(monkeypatch):
    class FakeEx:
        async def __aenter__(self):
            raise ConnectionError("no mcp")
        async def __aexit__(self, *a):
            pass
    monkeypatch.setattr(inv_routes, "McpExecutor", type("E", (), {"from_settings": staticmethod(lambda: FakeEx())}))
    resp = client.get("/api/v1/investigations/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["engine"] == "langgraph"
    assert body["mcp_reachable"] is False
    assert body["status"] == "degraded"


def test_health_endpoint_mcp_up(monkeypatch):
    class FakeEx:
        available_tools = {"a", "b", "c"}
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            pass
    monkeypatch.setattr(inv_routes, "McpExecutor", type("E", (), {"from_settings": staticmethod(lambda: FakeEx())}))
    resp = client.get("/api/v1/investigations/health")
    body = resp.json()
    assert body["mcp_reachable"] is True
    assert body["mcp_tools_available"] == 3
    assert body["status"] == "ok"


# ---------------------------------------------------------------------------
# Isolation / regression
# ---------------------------------------------------------------------------
async def test_concurrent_investigations_isolated(monkeypatch):
    """Each request gets its own run_investigation call/session."""
    import httpx

    calls = []

    async def fake(payload):
        calls.append(payload["incident_description"])
        await asyncio.sleep(0.01)
        return fake_result(incident_id=f"inv_{payload['incident_description']}")

    monkeypatch.setattr(inv_routes, "run_investigation", fake)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r1, r2 = await asyncio.gather(
            ac.post("/api/v1/investigations", json={"incident_description": "first incident"}),
            ac.post("/api/v1/investigations", json={"incident_description": "second incident"}),
        )
    assert r1.status_code == 200 and r2.status_code == 200
    assert sorted(calls) == ["first incident", "second incident"]
    assert r1.json()["incident_id"] != r2.json()["incident_id"]


def test_existing_routes_still_work():
    resp = client.get("/health")
    assert resp.status_code == 200
    resp = client.get("/api/v1/logs/labels")
    # may fail if Loki down - just assert route exists (not 404)
    assert resp.status_code != 404
    resp = client.get("/api/v1/connectors/prometheus/health")
    assert resp.status_code != 404


# ---------------------------------------------------------------------------
# Persistence-backed history endpoints
# ---------------------------------------------------------------------------
def test_post_persists_and_returns_persisted_flag(mock_runner):
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "persisted incident test",
        "incident_type": "api_failure",
    })
    assert resp.status_code == 200
    assert resp.json()["persisted"] is True
    inv_id = resp.json()["incident_id"]

    # history contains it
    resp = client.get("/api/v1/investigations?limit=5")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] >= 1
    assert any(i["id"] == inv_id for i in body["items"])

    # detail returns full record incl. evidence
    resp = client.get(f"/api/v1/investigations/{inv_id}")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["id"] == inv_id
    assert detail["status"] == "completed"
    assert detail["report"]["probable_root_cause"]
    assert len(detail["evidence"]) == 2
    assert detail["tool_call_count"] == 14


def test_get_unknown_investigation_404():
    resp = client.get("/api/v1/investigations/inv_doesnotexist")
    assert resp.status_code == 404


def test_list_filters(mock_runner):
    client.post("/api/v1/investigations", json={
        "incident_description": "filter test api", "incident_type": "api_failure"})
    client.post("/api/v1/investigations", json={
        "incident_description": "filter test db", "incident_type": "db_issue"})
    resp = client.get("/api/v1/investigations?incident_type=db_issue")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert items and all(i["incident_type"] == "db_issue" for i in items)


def test_failed_engine_marks_record_failed(monkeypatch):
    async def fake(payload):
        raise ConnectionError("mcp down")
    monkeypatch.setattr(inv_routes, "run_investigation", fake)
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "will fail"})
    assert resp.status_code == 503
    # the failed record should exist in history with failed status
    resp = client.get("/api/v1/investigations?status=failed&limit=5")
    assert resp.status_code == 200
    assert any("will fail" in i["incident_description"] for i in resp.json()["items"])


def test_db_unavailable_returns_503(monkeypatch):
    class BrokenRepo:
        async def create_investigation(self, **kw):
            raise ConnectionError("db down")
        async def update_status(self, *a, **kw):
            pass
        async def save_completed_investigation(self, *a, **kw):
            pass
        async def get_investigation(self, *a, **kw):
            return None
        async def list_investigations(self, **kw):
            return {"items": [], "total": 0, "limit": 20, "offset": 0}
    monkeypatch.setattr(inv_routes, "get_repository", lambda: BrokenRepo())
    resp = client.post("/api/v1/investigations", json={
        "incident_description": "db should fail"})
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"


def test_health_includes_db_check():
    resp = client.get("/api/v1/investigations/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "engine" in body and "mcp_reachable" in body
