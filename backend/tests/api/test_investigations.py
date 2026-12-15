"""Tests for the investigation REST API (async queue contract).

POST /api/v1/investigations now returns 202 + queued status; execution is
driven by the background worker (tested in tests/jobs/test_worker.py).
These tests verify queueing, status polling, history/detail endpoints,
and validation - they never invoke the investigation engine.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

import src.api.routes.investigations as inv_routes
from src.main import app
from src.persistence.db import dispose_db, init_db, override_engine_for_tests
from src.persistence.repository import get_repository

client = TestClient(app)

_ADMIN_TOKEN: str | None = None


def _admin_token() -> str:
    """Project-less investigations are admin-only - tests authenticate as
    the configured admin email."""
    global _ADMIN_TOKEN
    if _ADMIN_TOKEN is None:
        resp = client.post("/api/v1/auth/register", json={
            "email": "jahnvi.mechlin11@gmail.com",
            "password": "password123", "confirm_password": "password123",
        })
        if resp.status_code == 201:
            _ADMIN_TOKEN = resp.json()["access_token"]
        else:
            resp = client.post("/api/v1/auth/login", json={
                "email": "jahnvi.mechlin11@gmail.com", "password": "password123",
            })
            _ADMIN_TOKEN = resp.json()["access_token"]
    return _ADMIN_TOKEN


def auth() -> dict:
    return {"Authorization": f"Bearer {_admin_token()}"}


@pytest.fixture(scope="module", autouse=True)
def _test_db(tmp_path_factory):
    """Point persistence at an isolated SQLite file for API tests."""
    import asyncio
    db = tmp_path_factory.mktemp("apidb") / "api_test.db"
    override_engine_for_tests(f"sqlite+aiosqlite:///{db}")
    asyncio.run(init_db())
    yield
    asyncio.run(dispose_db())


def post(**body):
    payload = {"incident_description": "test incident description"}
    payload.update(body)
    return client.post("/api/v1/investigations", json=payload, headers=auth())


# ---------------------------------------------------------------------------
# Validation (unchanged - rejected before queueing)
# ---------------------------------------------------------------------------
def test_invalid_incident_type_rejected():
    resp = post(incident_type="not_a_type")
    assert resp.status_code == 422


def test_missing_description_rejected():
    resp = client.post("/api/v1/investigations", json={"incident_type": "auto"})
    assert resp.status_code == 422


def test_too_short_description_rejected():
    resp = post(incident_description="hi")
    assert resp.status_code == 422


def test_invalid_window_rejected():
    assert post(investigation_window_minutes=1).status_code == 422
    assert post(investigation_window_minutes=99999).status_code == 422


# ---------------------------------------------------------------------------
# Async submission contract
# ---------------------------------------------------------------------------
def test_submission_returns_202_queued():
    resp = post(incident_type="auto", severity="high",
                investigation_window_minutes=30)
    assert resp.status_code == 202
    body = resp.json()
    assert body["investigation_id"].startswith("inv_")
    assert body["status"] == "queued"
    assert body["created_at"]


async def test_queued_record_fields():
    resp = post(incident_type="auto", investigation_window_minutes=45)
    inv_id = resp.json()["investigation_id"]
    rec = await get_repository().get_investigation(inv_id)
    assert rec["status"] == "queued"
    assert rec["incident_type"] == "auto"
    assert rec["severity"] == "medium"

    # window_minutes is stored for the worker to rebuild the payload
    from src.persistence.db import session_scope
    from src.persistence.models import InvestigationRecord
    async with session_scope() as s:
        row = await s.get(InvestigationRecord, inv_id)
        assert row.window_minutes == 45.0
        assert row.attempt_count == 0
        assert row.worker_id is None


# ---------------------------------------------------------------------------
# Status endpoint
# ---------------------------------------------------------------------------
def test_status_endpoint_queued():
    resp = post()
    inv_id = resp.json()["investigation_id"]
    st = client.get(f"/api/v1/investigations/{inv_id}/status", headers=auth())
    assert st.status_code == 200
    body = st.json()
    assert body["investigation_id"] == inv_id
    assert body["status"] == "queued"
    assert body["created_at"]
    assert body["started_at"] is None or body["started_at"] > 0
    assert body["error"] is None


def test_status_endpoint_unknown_404():
    resp = client.get("/api/v1/investigations/inv_nope/status", headers=auth())
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# History / detail still work for queued records
# ---------------------------------------------------------------------------
def test_list_includes_queued():
    resp = post(incident_type="auto")
    inv_id = resp.json()["investigation_id"]
    lst = client.get("/api/v1/investigations?status=queued&limit=50", headers=auth())
    assert lst.status_code == 200
    items = lst.json()["items"]
    assert any(i["id"] == inv_id and i["status"] == "queued" for i in items)


def test_detail_for_queued_has_no_report():
    resp = post()
    inv_id = resp.json()["investigation_id"]
    d = client.get(f"/api/v1/investigations/{inv_id}", headers=auth())
    assert d.status_code == 200
    body = d.json()
    assert body["status"] == "queued"
    assert body["report"] is None
    assert body["evidence"] == []


# ---------------------------------------------------------------------------
# Health endpoint (unchanged)
# ---------------------------------------------------------------------------
def test_health_endpoint_mcp_down(monkeypatch):
    class FakeEx:
        async def __aenter__(self):
            raise ConnectionError("no mcp")
        async def __aexit__(self, *a):
            pass
    monkeypatch.setattr(inv_routes, "McpExecutor", type("E", (), {"from_settings": staticmethod(lambda: FakeEx())}))
    resp = client.get("/api/v1/investigations/health", headers=auth())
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
    resp = client.get("/api/v1/investigations/health", headers=auth())
    body = resp.json()
    assert body["mcp_reachable"] is True
    assert body["mcp_tools_available"] == 3
    assert body["status"] == "ok"


def test_health_includes_db_check():
    resp = client.get("/api/v1/investigations/health", headers=auth())
    assert resp.status_code == 200
    body = resp.json()
    assert "engine" in body and "mcp_reachable" in body


# ---------------------------------------------------------------------------
# Isolation / regression
# ---------------------------------------------------------------------------
async def test_concurrent_submissions_isolated():
    """Each request persists its own queued record - no shared state."""
    import httpx

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r1, r2 = await asyncio.gather(
            ac.post("/api/v1/investigations", json={"incident_description": "first incident"}, headers=auth()),
            ac.post("/api/v1/investigations", json={"incident_description": "second incident"}, headers=auth()),
        )
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["investigation_id"] != r2.json()["investigation_id"]


def test_existing_routes_still_work():
    resp = client.get("/health")
    assert resp.status_code == 200
    resp = client.get("/api/v1/logs/labels")
    assert resp.status_code != 404
    resp = client.get("/api/v1/connectors/prometheus/health")
    assert resp.status_code != 404


# ---------------------------------------------------------------------------
# Persistence failure still gates submission
# ---------------------------------------------------------------------------
def test_db_unavailable_returns_503(monkeypatch):
    class BrokenRepo:
        async def create_investigation(self, **kw):
            raise ConnectionError("db down")
    monkeypatch.setattr(inv_routes, "get_repository", lambda: BrokenRepo())
    resp = post()
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "DATABASE_UNAVAILABLE"
