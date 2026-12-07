"""Tests for the Loki connector using mocked HTTP transports."""

import json

import httpx
import pytest

from src.connectors.loki import (
    LokiAPIError,
    LokiConnector,
    LokiQueryError,
    LokiUnavailableError,
)

BASE = "http://loki.test"


def make_connector(handler) -> LokiConnector:
    transport = httpx.MockTransport(handler)
    return LokiConnector(BASE, timeout_seconds=2.0, transport=transport)


def _stream_response(lines: list[tuple[str, str]], labels: dict | None = None):
    """Build a Loki query_range payload."""
    return {
        "status": "success",
        "data": {
            "resultType": "streams",
            "result": [
                {
                    "stream": labels or {"container": "shoppulse-api", "service": "api", "level": "info"},
                    "values": [[ts, line] for ts, line in lines],
                }
            ],
        },
        "stats": {"summary": {"bytesProcessedPerSecond": 1}},
    }


# ---------------------------------------------------------------------------
# health_check
# ---------------------------------------------------------------------------
async def test_health_check_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/ready"
        return httpx.Response(200, text="ready")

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
    assert result["status_code"] is None


async def test_health_check_not_ready():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="not ready")

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is False
    assert result["status_code"] == 503


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------
async def test_get_labels():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/loki/api/v1/labels"
        return httpx.Response(200, json={"status": "success", "data": ["container", "service", "level"]})

    async with make_connector(handler) as conn:
        labels = await conn.get_labels()

    assert labels == ["container", "service", "level"]


async def test_get_label_values():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/loki/api/v1/label/container/values"
        return httpx.Response(200, json={"status": "success", "data": ["shoppulse-api", "shoppulse-db"]})

    async with make_connector(handler) as conn:
        values = await conn.get_label_values("container")

    assert "shoppulse-api" in values


async def test_get_label_values_invalid_name():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(LokiQueryError):
            await conn.get_label_values("bad name!")
        with pytest.raises(LokiQueryError):
            await conn.get_label_values("1starts_with_digit")


# ---------------------------------------------------------------------------
# query_range
# ---------------------------------------------------------------------------
async def test_query_range_success_backward():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json=_stream_response([("1700000000000000000", '{"level":"info","message":"hello"}')]),
        )

    async with make_connector(handler) as conn:
        payload = await conn.query_range(
            '{container="shoppulse-api"}', start=1000.0, end=2000.0, limit=50, direction="backward"
        )

    assert captured["params"]["direction"] == "backward"
    assert captured["params"]["limit"] == "50"
    assert payload["status"] == "success"
    assert payload["result_type"] == "streams"
    entry = payload["entries"][0]
    assert entry["labels"]["container"] == "shoppulse-api"
    assert entry["parsed_fields"]["level"] == "info"
    assert entry["timestamp"] is not None


async def test_query_range_forward_direction():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json=_stream_response([("1700000000000000000", "plain text log")]))

    async with make_connector(handler) as conn:
        payload = await conn.query_range("{job=\"x\"}", 1000.0, 2000.0, direction="forward")

    assert captured["params"]["direction"] == "forward"
    assert payload["entries"][0]["parsed_fields"] is None  # non-JSON line
    assert payload["entries"][0]["line"] == "plain text log"


async def test_query_range_empty_query():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(LokiQueryError):
            await conn.query_range("  ", 0, 100)


async def test_query_range_invalid_time_range():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(LokiQueryError):
            await conn.query_range("{a=\"b\"}", start=2000, end=1000)
        with pytest.raises(LokiQueryError):
            await conn.query_range("{a=\"b\"}", start=-1, end=100)


async def test_query_range_limit_validation():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(LokiQueryError):
            await conn.query_range("{a=\"b\"}", 0, 100, limit=0)
        with pytest.raises(LokiQueryError):
            await conn.query_range("{a=\"b\"}", 0, 100, limit=1001)


async def test_query_range_loki_api_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"status": "error", "errorType": "parse_error", "error": "syntax error"})

    async with make_connector(handler) as conn:
        with pytest.raises(LokiQueryError) as exc_info:
            await conn.query_range("{bad", 0, 100)

    assert exc_info.value.error_type == "parse_error"


async def test_query_range_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(LokiUnavailableError):
            await conn.query_range("{a=\"b\"}", 0, 100)


async def test_query_range_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(LokiUnavailableError):
            await conn.query_range("{a=\"b\"}", 0, 100)


async def test_query_range_malformed_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "success", "data": {"unexpected": True}})

    async with make_connector(handler) as conn:
        with pytest.raises(LokiAPIError):
            await conn.query_range("{a=\"b\"}", 0, 100)


async def test_query_range_mixed_json_and_text():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_stream_response(
                [
                    ("1700000000000000001", json.dumps({"level": "error", "message": "boom", "requestId": "r1"})),
                    ("1700000000000000002", "plain startup line"),
                ]
            ),
        )

    async with make_connector(handler) as conn:
        payload = await conn.query_range("{container=\"shoppulse-api\"}", 0, 2000)

    assert len(payload["entries"]) == 2
    assert payload["entries"][0]["parsed_fields"]["requestId"] == "r1"
    assert payload["entries"][1]["parsed_fields"] is None


# ---------------------------------------------------------------------------
# search_errors helper
# ---------------------------------------------------------------------------
async def test_search_errors_builds_logql():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = request.url.params.get("query")
        return httpx.Response(200, json=_stream_response([]))

    async with make_connector(handler) as conn:
        await conn.search_errors(container="shoppulse-payment", start=1000.0, end=2000.0)

    assert captured["query"] == '{container="shoppulse-payment"} | json | level="error"'


async def test_search_errors_defaults():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = request.url.params.get("query")
        return httpx.Response(200, json=_stream_response([]))

    async with make_connector(handler) as conn:
        await conn.search_errors(start=1000.0, end=2000.0)

    assert 'container="shoppulse-api"' in captured["query"]
