"""Deterministic query templates for evidence collection.

All PromQL/LogQL strings use ONLY metric names, labels and log formats that
actually exist in ShopPulse (see Dummy_Project/src/monitoring/metrics.ts and
the Alloy/Loki pipeline). Nothing here writes or mutates anything.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from src.agent.state import InvestigationState

# ---------------------------------------------------------------------------
# PromQL templates (verified against shoppulse_* metrics)
# ---------------------------------------------------------------------------
PROMQL = {
    "up": 'up{job=~".+"}',
    "http_error_rate": "sum(rate(shoppulse_http_errors_total[5m]))",
    "http_request_rate": "sum(rate(shoppulse_http_requests_total[5m]))",
    "http_latency_p95": "histogram_quantile(0.95, sum by (le) (rate(shoppulse_http_request_duration_seconds_bucket[5m])))",
    "http_latency_p99": "histogram_quantile(0.99, sum by (le) (rate(shoppulse_http_request_duration_seconds_bucket[5m])))",
    "db_query_p95": "histogram_quantile(0.95, sum by (le) (rate(shoppulse_db_query_duration_seconds_bucket[5m])))",
    "db_pool_waiting": "shoppulse_db_pool_waiting_queries",
    "db_queries_by_result": "sum by (result) (rate(shoppulse_db_queries_total[5m]))",
    "job_failures": "sum by (job_type) (rate(shoppulse_job_failures_total[5m]))",
    "jobs_processed": "sum by (job_type, result) (rate(shoppulse_jobs_processed_total[5m]))",
    "job_last_success": "shoppulse_job_last_success_timestamp_seconds",
    "payment_failures": "sum(rate(shoppulse_payment_failures_total[5m]))",
    "payment_requests": "sum by (result) (rate(shoppulse_payment_requests_total[5m]))",
    "payment_duration_p95": "histogram_quantile(0.95, sum by (le) (rate(shoppulse_payment_duration_seconds_bucket[5m])))",
    "container_cpu": 'sum by (name) (rate(container_cpu_usage_seconds_total{name=~"shoppulse-.*"}[5m]))',
    "container_memory": 'container_memory_working_set_bytes{name=~"shoppulse-.*"}',
    "faults_active": "shoppulse_faults_active",
    "app_info": "shoppulse_app_info",
}

# LogQL templates (verified against Alloy labels: container/service/level)
LOGQL = {
    "api_errors": '{container="shoppulse-api"} | json | level="error"',
    "api_5xx": '{container="shoppulse-api"} | json | status >= 500',
    "fault_events": '{container="shoppulse-api"} |= "fault activated" or "fault deactivated" or "fault expired"',
    "payment_logs": '{container="shoppulse-payment"}',
    "db_logs": '{container="shoppulse-db"}',
    "all_shoppulse": '{container=~"shoppulse-(api|db|payment)"}',
}

# Per-incident-type query selection. "base" always runs; extras are additive.
_BASE_METRICS = ["up", "http_error_rate", "http_request_rate"]
_BASE_LOGS = ["api_errors"]
_BASE_APP = ["shoppulse_health", "shoppulse_build_info", "shoppulse_fault_catalog"]

_TYPE_EXTRAS: dict[str, dict[str, list[str]]] = {
    "api_failure": {
        "metrics": ["http_latency_p95", "faults_active"],
        "logs": ["api_5xx", "fault_events"],
        "app": [],
        "deploy": [],
    },
    "api_5xx": {
        "metrics": ["http_latency_p95", "faults_active"],
        "logs": ["api_5xx", "fault_events"],
        "app": [],
        "deploy": [],
    },
    "latency": {
        "metrics": ["http_latency_p95", "http_latency_p99", "db_pool_waiting", "db_query_p95"],
        "logs": ["api_errors"],
        "app": [],
        "deploy": [],
    },
    "db_issue": {
        "metrics": ["db_query_p95", "db_pool_waiting", "db_queries_by_result"],
        "logs": ["db_logs", "api_errors"],
        "app": [],
        "deploy": [],
    },
    "payment_failure": {
        "metrics": ["payment_failures", "payment_requests", "payment_duration_p95"],
        "logs": ["payment_logs"],
        "app": [],
        "deploy": [],
    },
    "deployment_regression": {
        "metrics": ["app_info", "http_error_rate", "http_latency_p95"],
        "logs": ["api_errors", "fault_events"],
        "app": ["shoppulse_build_info"],
        "deploy": ["github_commits", "github_commit_details_latest"],
    },
    "container_failure": {
        "metrics": ["up", "container_cpu", "container_memory"],
        "logs": ["all_shoppulse"],
        "app": ["shoppulse_health"],
        "deploy": [],
    },
    "job_failure": {
        "metrics": ["job_failures", "jobs_processed", "job_last_success"],
        "logs": ["api_errors"],
        "app": [],
        "deploy": [],
    },
    "unknown": {
        "metrics": ["http_latency_p95", "db_pool_waiting", "job_failures", "payment_failures", "container_cpu", "faults_active"],
        "logs": ["api_errors", "api_5xx", "fault_events"],
        "app": [],
        "deploy": ["github_commits"],
    },
    # "auto" = detect anything: sweep every metric, log stream, app check
    # and deploy signal, then let scoring evaluate all hypotheses.
    "auto": {
        "metrics": [
            "http_latency_p95", "http_latency_p99",
            "db_query_p95", "db_pool_waiting", "db_queries_by_result",
            "job_failures", "jobs_processed", "job_last_success",
            "payment_failures", "payment_requests", "payment_duration_p95",
            "container_cpu", "container_memory",
            "faults_active", "app_info",
        ],
        "logs": ["api_5xx", "fault_events", "payment_logs", "db_logs", "all_shoppulse"],
        "app": [],
        "deploy": ["github_commits", "github_commit_details_latest"],
    },
}

_LOG_LIMITS = {
    "api_errors": 50,
    "api_5xx": 50,
    "fault_events": 20,
    "payment_logs": 50,
    "db_logs": 50,
    "all_shoppulse": 50,
}


def _window(state: InvestigationState) -> tuple[float, float]:
    window = state.get("investigation_window")
    if window:
        return window
    end = time.time()
    return (end - 3600, end)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _metric_call(name: str, state: InvestigationState) -> dict[str, Any]:
    start, end = _window(state)
    promql = PROMQL[name]
    # Range query for rates over the incident window; instant for gauges/info.
    if name in {"http_error_rate", "http_request_rate", "http_latency_p95", "http_latency_p99",
                "db_query_p95", "db_queries_by_result", "job_failures", "jobs_processed",
                "payment_failures", "payment_requests", "payment_duration_p95",
                "container_cpu"}:
        return {
            "tool": "prometheus_range_query",
            "arguments": {"query": promql, "start": start, "end": end, "step": "60s"},
            "summary": f"range {name}",
        }
    return {
        "tool": "prometheus_query",
        "arguments": {"query": promql},
        "summary": f"instant {name}",
    }


def _log_call(name: str, state: InvestigationState) -> dict[str, Any]:
    start, end = _window(state)
    return {
        "tool": "loki_query",
        "arguments": {
            "query": LOGQL[name],
            "start": start,
            "end": end,
            "limit": _LOG_LIMITS.get(name, 50),
            "direction": "backward",
        },
        "summary": f"logs {name}",
    }


def _app_call(name: str, _state: InvestigationState) -> dict[str, Any]:
    return {"tool": name, "arguments": {}, "summary": f"app {name}"}


def _deploy_call(name: str, state: InvestigationState) -> dict[str, Any]:
    start, end = _window(state)
    if name == "github_commits":
        return {
            "tool": "github_get_commits",
            "arguments": {"limit": 20, "since": _iso(start), "until": _iso(end)},
            "summary": "commits in window",
        }
    if name == "github_commit_details_latest":
        # resolved by the deploy node (needs the latest sha first)
        return {"tool": "__resolve_latest_commit__", "arguments": {}, "summary": "latest commit detail"}
    return {"tool": name, "arguments": {}, "summary": f"deploy {name}"}


def build_plan(state: InvestigationState) -> dict[str, list[dict[str, Any]]]:
    """Return the evidence plan for this investigation.

    Shape: {"metrics": [...], "logs": [...], "app": [...], "deploy": [...]}
    Each item: {"tool", "arguments", "summary"}.
    """
    incident_type = (state.get("incident_type") or "unknown").lower()
    extras = _TYPE_EXTRAS.get(incident_type, _TYPE_EXTRAS["unknown"])

    metric_names = list(dict.fromkeys(_BASE_METRICS + extras["metrics"]))
    log_names = list(dict.fromkeys(_BASE_LOGS + extras["logs"]))
    app_names = list(dict.fromkeys(_BASE_APP + extras["app"]))
    deploy_names = extras["deploy"]

    plan = {
        "metrics": [_metric_call(n, state) for n in metric_names],
        "logs": [_log_call(n, state) for n in log_names],
        "app": [_app_call(n, state) for n in app_names],
        "deploy": [_deploy_call(n, state) for n in deploy_names],
    }

    # Refinement pass (iteration >= 1): broaden coverage modestly. The
    # executor cache dedupes anything already fetched.
    if (state.get("iteration") or 0) >= 1:
        existing_log_queries = {c["arguments"].get("query") for c in plan["logs"]}
        if LOGQL["all_shoppulse"] not in existing_log_queries:
            plan["logs"].append(_log_call("all_shoppulse", state))
        existing_metric_queries = {c["arguments"].get("query") for c in plan["metrics"]}
        if PROMQL["http_latency_p99"] not in existing_metric_queries:
            plan["metrics"].append(_metric_call("http_latency_p99", state))
        deploy_tools = {c["tool"] for c in plan["deploy"]}
        if "github_get_commits" not in deploy_tools:
            plan["deploy"].append(_deploy_call("github_commits", state))

    return plan
