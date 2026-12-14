"""Tests for deterministic query templates."""

from src.agent.state import InvestigationState
from src.agent.tools.queries import LOGQL, PROMQL, build_plan

WINDOW = (1700000000.0, 1700003600.0)


def state(incident_type="api_failure") -> InvestigationState:
    return {
        "incident_id": "inc_1",
        "incident_type": incident_type,
        "investigation_window": WINDOW,
        "collected_evidence": [],
        "investigation_errors": [],
        "selected_tools": [],
        "tool_call_count": 0,
    }


def test_plan_has_four_sections():
    plan = build_plan(state("api_failure"))
    assert set(plan.keys()) == {"metrics", "logs", "app", "deploy"}


def test_base_metrics_always_present():
    for t in ["api_failure", "db_issue", "payment_failure", "unknown"]:
        plan = build_plan(state(t))
        tools = [c["tool"] for c in plan["metrics"]]
        assert tools.count("prometheus_query") >= 1  # 'up' instant
        queries = [c["arguments"].get("query", "") for c in plan["metrics"]]
        assert any("shoppulse_http_errors_total" in q for q in queries)
        assert any("shoppulse_http_requests_total" in q for q in queries)


def test_no_invented_metric_names():
    """Every metric referenced must be a real ShopPulse/cAdvisor metric or 'up'."""
    import re

    metric_token = re.compile(r"\b(?:shoppulse_[a-z0-9_]+|container_[a-z0-9_]+|up)\b")
    for name, promql in PROMQL.items():
        for token in metric_token.findall(promql):
            base = token.split("{")[0]
            assert base.startswith(("shoppulse_", "container_")) or base == "up", \
                f"{name}: unexpected metric token {token}"
        # every shoppulse_/container_ metric used must exist in the real app
        for m in re.findall(r"\b(shoppulse_[a-z0-9_]+|container_[a-z0-9_]+)\b", promql):
            assert m in {
                "shoppulse_http_requests_total", "shoppulse_http_request_duration_seconds",
                "shoppulse_http_request_duration_seconds_bucket", "shoppulse_http_errors_total",
                "shoppulse_db_query_duration_seconds", "shoppulse_db_query_duration_seconds_bucket",
                "shoppulse_db_pool_waiting_queries", "shoppulse_db_queries_total",
                "shoppulse_job_duration_seconds", "shoppulse_job_failures_total",
                "shoppulse_jobs_processed_total", "shoppulse_job_last_success_timestamp_seconds",
                "shoppulse_payment_requests_total", "shoppulse_payment_failures_total",
                "shoppulse_payment_duration_seconds", "shoppulse_payment_duration_seconds_bucket",
                "shoppulse_faults_active", "shoppulse_app_info",
                "container_cpu_usage_seconds_total", "container_memory_working_set_bytes",
            }, f"{name}: metric {m} not exposed by ShopPulse/cAdvisor"


def test_db_issue_includes_db_metrics_and_logs():
    plan = build_plan(state("db_issue"))
    metric_queries = " ".join(c["arguments"].get("query", "") for c in plan["metrics"])
    assert "shoppulse_db_query_duration_seconds" in metric_queries
    assert "shoppulse_db_pool_waiting_queries" in metric_queries
    log_queries = " ".join(c["arguments"].get("query", "") for c in plan["logs"])
    assert 'container="shoppulse-db"' in log_queries


def test_payment_failure_includes_payment_evidence():
    plan = build_plan(state("payment_failure"))
    metric_queries = " ".join(c["arguments"].get("query", "") for c in plan["metrics"])
    assert "shoppulse_payment_failures_total" in metric_queries
    assert "shoppulse_payment_requests_total" in metric_queries
    log_queries = " ".join(c["arguments"].get("query", "") for c in plan["logs"])
    assert 'container="shoppulse-payment"' in log_queries


def test_deployment_regression_includes_github():
    plan = build_plan(state("deployment_regression"))
    deploy_tools = [c["tool"] for c in plan["deploy"]]
    assert "github_get_commits" in deploy_tools
    assert "__resolve_latest_commit__" in deploy_tools
    # window converted to ISO strings
    commits_call = next(c for c in plan["deploy"] if c["tool"] == "github_get_commits")
    assert commits_call["arguments"]["since"].endswith("Z")
    assert commits_call["arguments"]["limit"] <= 100


def test_container_failure_includes_cadvisor():
    plan = build_plan(state("container_failure"))
    metric_queries = " ".join(c["arguments"].get("query", "") for c in plan["metrics"])
    assert "container_cpu_usage_seconds_total" in metric_queries
    assert "container_memory_working_set_bytes" in metric_queries


def test_app_plan_always_has_health_tools():
    for t in ["api_failure", "db_issue", "unknown"]:
        plan = build_plan(state(t))
        app_tools = [c["tool"] for c in plan["app"]]
        assert "shoppulse_health" in app_tools
        assert "shoppulse_build_info" in app_tools
        assert "shoppulse_fault_catalog" in app_tools


def test_log_limits_bounded():
    plan = build_plan(state("unknown"))
    for call in plan["logs"]:
        assert call["arguments"]["limit"] <= 1000
        assert call["arguments"]["direction"] in ("forward", "backward")


def test_window_defaults_when_missing():
    s = state("api_failure")
    del s["investigation_window"]
    plan = build_plan(s)
    range_calls = [c for c in plan["metrics"] if c["tool"] == "prometheus_range_query"]
    assert range_calls
    for c in range_calls:
        assert c["arguments"]["end"] > c["arguments"]["start"]


def test_all_plan_tools_are_allowlisted_mcp_tools():
    from src.agent.tools.executor import ALLOWED_TOOLS
    for t in ["api_failure", "latency", "db_issue", "payment_failure",
              "deployment_regression", "container_failure", "job_failure", "unknown"]:
        plan = build_plan(state(t))
        for section in plan.values():
            for call in section:
                assert call["tool"] in ALLOWED_TOOLS or call["tool"].startswith("__"), call["tool"]


def test_logql_templates_use_real_labels():
    for name, logql in LOGQL.items():
        assert "container" in logql or "service" in logql
        assert "|" in logql or "|=" in logql or "container=" in logql


# ---------------------------------------------------------------------------
# Metric capability layer (project-agnostic mappings)
# ---------------------------------------------------------------------------
from src.agent.tools.queries import (
    CAPABILITIES, SHOPPULSE_METRIC_MAPPINGS, resolve_capability_queries,
)


def proj_state(profile="generic", mappings=None, integrations=None):
    s = state("unknown")
    s["project_id"] = "prj_test"
    s["project_profile"] = profile
    s["project_integrations"] = integrations or {
        "prometheus": True, "loki": True, "app_health": True, "github": True,
    }
    s["project_context"] = {
        "metrics": {"mappings": mappings or {}},
    }
    return s


def test_shoppulse_profile_has_builtin_capability_mappings():
    s = proj_state(profile="shoppulse")
    q = resolve_capability_queries(s, "http_request_latency")
    names = [x["name"] for x in q]
    assert "http_latency_p95" in names
    assert all("shoppulse_http_request_duration_seconds" in x["instant"] for x in q)


def test_generic_profile_without_mappings_has_no_capability_queries():
    s = proj_state(profile="generic")
    for cap in CAPABILITIES:
        assert resolve_capability_queries(s, cap) == []


def test_project_metric_mappings_resolve_capabilities():
    mappings = {
        "http_request_latency": {"queries": [
            {"name": "api_latency", "instant": 'histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket[5m])))'},
        ]},
    }
    s = proj_state(profile="generic", mappings=mappings)
    q = resolve_capability_queries(s, "http_request_latency")
    assert q[0]["name"] == "api_latency"
    assert "http_server_request_duration_seconds" in q[0]["instant"]
    # unmapped capabilities still empty
    assert resolve_capability_queries(s, "cpu_utilization") == []


def test_custom_mapping_overrides_shoppulse_builtin():
    mappings = {
        "http_request_rate": {"queries": [
            {"name": "custom_rate", "instant": "sum(rate(custom_requests_total[5m]))"},
        ]},
    }
    s = proj_state(profile="shoppulse", mappings=mappings)
    q = resolve_capability_queries(s, "http_request_rate")
    assert q == [{"name": "custom_rate", "instant": "sum(rate(custom_requests_total[5m]))"}]


def test_generic_plan_emits_only_mapped_capabilities():
    mappings = {
        "http_error_rate": {"queries": [
            {"name": "errors", "instant": "sum(rate(api_errors_total[5m]))"},
        ]},
    }
    s = proj_state(profile="generic", mappings=mappings)
    plan = build_plan(s)
    metric_summaries = [c["summary"] for c in plan["metrics"]]
    assert any(s == "http_error_rate:errors" for s in metric_summaries)
    assert not any(s.startswith("http_request_latency") for s in metric_summaries)
    # discovery signals still present
    assert any("generic up" in s for s in metric_summaries)
