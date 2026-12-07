"""Tests for the Prometheus connector using mocked HTTP transports."""

import httpx
import pytest

from src.connectors.prometheus import (
    PrometheusAPIError,
    PrometheusConnector,
    PrometheusQueryError,
    PrometheusUnavailableError,
)

BASE = "http://prometheus.test"


def make_connector(handler) -> PrometheusConnector:
    transport = httpx.MockTransport(handler)
    return PrometheusConnector(BASE, timeout_seconds=2.0, transport=transport)


# ---------------------------------------------------------------------------
# health_check
# ---------------------------------------------------------------------------
async def test_health_check_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/-/healthy"
        return httpx.Response(200, text="Prometheus is Healthy.")

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is True
    assert result["status_code"] == 200
    assert result["latency_ms"] is not None


async def test_health_check_connection_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is False
    assert result["status_code"] is None


# ---------------------------------------------------------------------------
# instant query
# ---------------------------------------------------------------------------
async def test_instant_query_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/query"
        assert request.url.params["query"] == "up"
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [{"metric": {"job": "api"}, "value": [1, "1"]}],
                },
            },
        )

    async with make_connector(handler) as conn:
        payload = await conn.query("up")

    assert payload["status"] == "success"
    assert payload["data"]["resultType"] == "vector"
    assert payload["data"]["result"][0]["value"][1] == "1"


async def test_instant_query_empty_rejected():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(PrometheusQueryError):
            await conn.query("   ")


async def test_instant_query_connection_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(PrometheusUnavailableError):
            await conn.query("up")


async def test_instant_query_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(PrometheusUnavailableError):
            await conn.query("up")


async def test_instant_query_api_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"status": "error", "errorType": "bad_data", "error": "parse error"})

    async with make_connector(handler) as conn:
        with pytest.raises(PrometheusAPIError) as exc_info:
            await conn.query("up{")

    assert exc_info.value.status_code == 400


async def test_instant_query_invalid_json():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    async with make_connector(handler) as conn:
        with pytest.raises(PrometheusAPIError):
            await conn.query("up")


# ---------------------------------------------------------------------------
# range query
# ---------------------------------------------------------------------------
async def test_range_query_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/query_range"
        params = request.url.params
        assert params["query"] == "up"
        assert params["start"] == "1000"
        assert params["end"] == "1060"
        assert params["step"] == "15s"
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [{"metric": {"job": "api"}, "values": [[1000, "1"], [1015, "1"]]}],
                },
            },
        )

    async with make_connector(handler) as conn:
        payload = await conn.query_range("up", start=1000, end=1060, step="15s")

    assert payload["status"] == "success"
    assert payload["data"]["resultType"] == "matrix"


async def test_range_query_invalid_range():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(PrometheusQueryError):
            await conn.query_range("up", start=2000, end=1000, step="15s")

        with pytest.raises(PrometheusQueryError):
            await conn.query_range("up", start=-5, end=100, step="15s")

        with pytest.raises(PrometheusQueryError):
            await conn.query_range("", start=0, end=100, step="15s")
