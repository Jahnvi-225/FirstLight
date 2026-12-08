"""Tests for the investigation REST API (runner mocked)."""

import asyncio

import pytest
from fastapi.testclient import TestClient

import src.api.routes.investigations as inv_routes
from src.main import app

client = TestClient(app)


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
    }
    base.update(overrides)
    return base


@pytest.fixture
def mock_runner(monkeypatch):
    calls = []

    async def fake(payload):
        calls.append(payload)
        return fake_result()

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
    assert body["incident_id"] == "inv_test123"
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
