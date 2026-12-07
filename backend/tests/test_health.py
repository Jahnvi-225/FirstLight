"""Tests for FastAPI health and connector-status endpoints."""

import httpx
import pytest
from fastapi.testclient import TestClient

from src.connectors.prometheus import PrometheusConnector
from src.main import app
from src.api.routes import metrics as metrics_routes


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_app_health(client: TestClient):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["app"] == "OpsPilot"


def _override_connector(handler) -> PrometheusConnector:
    transport = httpx.MockTransport(handler)
    return PrometheusConnector("http://prometheus.test", transport=transport)


def test_prometheus_health_success(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="Prometheus is Healthy.")

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.get("/api/v1/connectors/prometheus/health")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["connector"] == "prometheus"
    assert body["reachable"] is True


def test_prometheus_health_failure(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.get("/api/v1/connectors/prometheus/health")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["reachable"] is False
    assert body["status_code"] is None


def test_instant_query_endpoint_success(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "vector", "result": []},
            },
        )

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.get("/api/v1/metrics/query", params={"query": "up"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_instant_query_endpoint_empty_query(client: TestClient):
    resp = client.get("/api/v1/metrics/query", params={"query": ""})
    assert resp.status_code == 422


def test_range_query_endpoint_success(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"resultType": "matrix", "result": []},
            },
        )

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.post(
            "/api/v1/metrics/query-range",
            json={"query": "up", "start": 1000, "end": 1060, "step": "15s"},
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_range_query_endpoint_invalid_range(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "success", "data": {}})

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.post(
            "/api/v1/metrics/query-range",
            json={"query": "up", "start": 2000, "end": 1000, "step": "15s"},
        )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "INVALID_QUERY"


def test_query_endpoint_prometheus_unavailable(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.get("/api/v1/metrics/query", params={"query": "up"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "PROMETHEUS_UNAVAILABLE"


def test_query_endpoint_prometheus_bad_query(client: TestClient):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"status": "error", "errorType": "bad_data", "error": "parse error"},
        )

    app.dependency_overrides[metrics_routes.get_connector] = lambda: _override_connector(handler)
    try:
        resp = client.get("/api/v1/metrics/query", params={"query": "up{"})
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["code"] == "PROMETHEUS_API_ERROR"
