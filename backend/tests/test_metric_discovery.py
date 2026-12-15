"""Tests for automatic metric capability detection."""

from src.services.metric_discovery import _build_query, classify_metrics


def test_shoppulse_style_metrics_map_correctly():
    names = [
        "shoppulse_http_requests_total",
        "shoppulse_http_errors_total",
        "shoppulse_http_request_duration_seconds_bucket",
        "shoppulse_http_request_duration_seconds_sum",
        "shoppulse_db_query_duration_seconds_bucket",
        "shoppulse_db_pool_waiting_queries",
        "shoppulse_payment_failures_total",
        "shoppulse_payment_duration_seconds_bucket",
    ]
    m = classify_metrics(names)
    assert m["http_request_rate"]["queries"][0]["instant"] == \
        "sum(rate(shoppulse_http_requests_total[5m]))"
    assert m["http_error_rate"]["queries"][0]["instant"] == \
        "sum(rate(shoppulse_http_errors_total[5m]))"
    lat = m["http_request_latency"]["queries"][0]["instant"]
    assert "histogram_quantile" in lat and "_bucket" in lat
    assert m["database_connection_pressure"]["queries"][0]["instant"] == \
        "sum(shoppulse_db_pool_waiting_queries)"
    assert "payment_failure_rate" in m and "payment_latency" in m


def test_histogram_prefers_bucket_series():
    names = ["api_request_duration_seconds_sum", "api_request_duration_seconds_bucket"]
    m = classify_metrics(names)
    q = m["http_request_latency"]["queries"]
    assert len(q) == 1
    assert "api_request_duration_seconds_bucket" in q[0]["instant"]


def test_exporter_metrics_deprioritized_but_app_wins():
    names = [
        "pg_stat_activity_count",
        "pg_settings_geqo_pool_size",
        "myapp_db_pool_waiting",
    ]
    m = classify_metrics(names)
    first = m["database_connection_pressure"]["queries"][0]["instant"]
    assert "myapp_db_pool_waiting" in first


def test_no_matches_returns_empty():
    assert classify_metrics(["foo_bar", "baz_total"]) == {}


def test_infra_prefixes_excluded_from_app_caps():
    names = ["prometheus_http_requests_total", "container_network_receive_errors_total"]
    m = classify_metrics(names)
    # prometheus_'s own http metrics must not map to app capabilities
    assert "http_request_rate" not in m
    assert "http_error_rate" not in m
    # but network errors may still feed network_activity (infra capability)
    assert "network_activity" in m


def test_counter_vs_gauge_query_shapes():
    assert _build_query("counter", "x_requests_total", {"x_requests_total"}) == \
        "sum(rate(x_requests_total[5m]))"
    assert _build_query("gauge", "x_pool_size", {"x_pool_size"}) == "sum(x_pool_size)"
