"""Tests for the ShopPulse connector using mocked HTTP transports."""

import httpx
import pytest

from src.connectors.shoppulse import (
    ShopPulseAPIError,
    ShopPulseAuthError,
    ShopPulseConnector,
    ShopPulseUnavailableError,
)

BASE = "http://shoppulse.test"
TOKEN = "demo-token-123"


def make_connector(handler, token: str = TOKEN) -> ShopPulseConnector:
    transport = httpx.MockTransport(handler)
    return ShopPulseConnector(BASE, demo_token=token, timeout_seconds=2.0, transport=transport)


LIVE = {"status": "ok", "version": "1.0.0", "buildId": "b1", "gitSha": "abc123"}
READY_OK = {"status": "ready", "checks": {"database": {"ok": True, "latencyMs": 3}}}
READY_FAIL = {"status": "not_ready", "checks": {"database": {"ok": False, "latencyMs": 2, "error": "down"}}}
HEALTH = {"status": "ok", "service": "shoppulse-api", "version": "1.0.0", "buildId": "b1", "gitSha": "abc123", "checks": {"database": {"ok": True, "latencyMs": 2}}}
FAULTS = {
    "data": {
        "active": [{"name": "apiFailure", "config": {"routes": ["/api/orders"]}, "activatedAt": "2026-01-01T00:00:00Z", "activatedBy": "demo-admin", "expiresAt": None}],
        "scenarios": [{"name": "apiFailure", "description": "500s", "configSchema": {"routes": "string[]"}, "example": {"routes": ["/api/orders"]}}],
        "notes": {"containerFailure": "docker compose stop api"},
    }
}


# ---------------------------------------------------------------------------
# health_check
# ---------------------------------------------------------------------------
async def test_health_check_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/health/live"
        return httpx.Response(200, json=LIVE)

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is True
    assert result["status_code"] == 200


async def test_health_check_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is False


# ---------------------------------------------------------------------------
# probes
# ---------------------------------------------------------------------------
async def test_health_live():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=LIVE)

    async with make_connector(handler) as conn:
        payload = await conn.health_live()

    assert payload["status"] == "ok"
    assert payload["gitSha"] == "abc123"
    assert payload["http_status"] == 200


async def test_health_ready_ok():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=READY_OK)

    async with make_connector(handler) as conn:
        payload = await conn.health_ready()

    assert payload["status"] == "ready"
    assert payload["checks"]["database"]["ok"] is True


async def test_health_ready_not_ready_503_tolerated():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=READY_FAIL)

    async with make_connector(handler) as conn:
        payload = await conn.health_ready()  # must NOT raise

    assert payload["status"] == "not_ready"
    assert payload["http_status"] == 503


async def test_get_health():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/health"
        return httpx.Response(200, json=HEALTH)

    async with make_connector(handler) as conn:
        payload = await conn.get_health()

    assert payload["service"] == "shoppulse-api"
    assert payload["buildId"] == "b1"


async def test_unexpected_status_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "boom"}})

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseAPIError) as exc_info:
            await conn.health_live()

    assert exc_info.value.status_code == 500


async def test_malformed_json_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>oops</html>")

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseAPIError):
            await conn.health_live()


async def test_unavailable_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseUnavailableError):
            await conn.health_live()


async def test_timeout_raises_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseUnavailableError):
            await conn.health_live()


# ---------------------------------------------------------------------------
# fault catalog
# ---------------------------------------------------------------------------
async def test_fault_catalog_success():
    seen_auth = {}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/__demo/faults"
        seen_auth["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=FAULTS)

    async with make_connector(handler) as conn:
        payload = await conn.get_fault_catalog()

    assert seen_auth["auth"] == f"Bearer {TOKEN}"
    assert payload["data"]["active"][0]["name"] == "apiFailure"
    assert payload["data"]["scenarios"][0]["configSchema"]


async def test_fault_catalog_no_token_configured():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=FAULTS)

    async with make_connector(handler, token="") as conn:
        with pytest.raises(ShopPulseAuthError):
            await conn.get_fault_catalog()


async def test_fault_catalog_401():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid demo admin token"}})

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseAuthError):
            await conn.get_fault_catalog()


async def test_fault_catalog_404_disabled():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Not found"}})

    async with make_connector(handler) as conn:
        with pytest.raises(ShopPulseAPIError) as exc_info:
            await conn.get_fault_catalog()

    assert exc_info.value.status_code == 404
