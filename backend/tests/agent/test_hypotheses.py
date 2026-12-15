"""Tests for the capability-gated hypothesis template engine."""

from src.agent.hypotheses.templates import (
    TEMPLATES,
    available_capabilities,
    select_templates,
    template_investigable,
)
from src.agent.nodes.classify import _seed_hypotheses


def state(profile="generic", mappings=None, integrations=None, desc=""):
    return {
        "incident_id": "inc_h",
        "incident_type": "auto",
        "incident_description": desc,
        "project_id": "prj_h" if profile != "legacy" else None,
        "project_profile": profile,
        "project_integrations": integrations or {
            "prometheus": True, "loki": True, "app_health": True, "github": True,
        },
        "project_context": {"metrics": {"mappings": mappings or {}}},
        "collected_evidence": [],
        "investigation_errors": [],
        "selected_tools": [],
        "tool_call_count": 0,
    }


SP_MAPPINGS = {
    "http_error_rate": {"queries": [{"name": "e", "instant": "sum(rate(shoppulse_http_errors_total[5m]))"}]},
    "http_request_latency": {"queries": [{"name": "l", "instant": "histogram_quantile(0.95, sum(rate(shoppulse_http_request_duration_seconds_bucket[5m])))"}]},
    "database_query_duration": {"queries": [{"name": "d", "instant": "histogram_quantile(0.95, sum(rate(shoppulse_db_query_duration_seconds_bucket[5m])))"}]},
    "database_connection_pressure": {"queries": [{"name": "p", "instant": "shoppulse_db_pool_waiting_queries"}]},
    "cpu_utilization": {"queries": [{"name": "c", "instant": "sum(rate(container_cpu_usage_seconds_total[5m]))"}]},
    "memory_utilization": {"queries": [{"name": "m", "instant": "container_memory_working_set_bytes"}]},
    "background_job_failures": {"queries": [{"name": "j", "instant": "sum(rate(shoppulse_job_failures_total[5m]))"}]},
    "background_job_duration": {"queries": [{"name": "jd", "instant": "sum(rate(shoppulse_jobs_processed_total[5m]))"}]},
    "payment_request_rate": {"queries": [{"name": "pr", "instant": "sum(rate(shoppulse_payment_requests_total[5m]))"}]},
    "payment_failure_rate": {"queries": [{"name": "pf", "instant": "sum(rate(shoppulse_payment_failures_total[5m]))"}]},
}


def test_shoppulse_profile_gets_full_template_coverage():
    s = state(profile="shoppulse")
    templates = select_templates(s, "auto")
    ids = {t.id for t in templates}
    # shopulse-only templates included for shoppulse profile
    assert "fault_injection_api" in ids
    # capability-gated templates included (built-in mappings cover them)
    assert "http_latency_high" in ids
    assert "db_unavailable" in ids
    assert "payment_service_failure" in ids
    assert "job_failures" in ids


def test_generic_profile_excludes_shoppulse_only_and_unmapped():
    s = state(profile="generic")  # no mappings at all
    templates = select_templates(s, "auto")
    ids = {t.id for t in templates}
    assert "fault_injection_api" not in ids
    assert "http_latency_high" not in ids      # needs http_request_latency
    assert "db_unavailable" not in ids          # needs db capability
    assert "payment_service_failure" not in ids
    # source-only templates still investigable
    assert "deploy_regression" in ids           # github only
    assert "app_error_spike" in ids              # loki only
    assert "container_failure" in ids           # prometheus+app_health


def test_generic_profile_with_mappings_gets_capability_templates():
    mappings = {
        "http_request_latency": {"queries": [{"name": "l", "instant": "histogram_quantile(0.95, sum(rate(http_server_request_duration_seconds_bucket[5m])))"}]},
        "database_query_duration": {"queries": [{"name": "d", "instant": "histogram_quantile(0.95, sum(rate(pg_query_duration_seconds_bucket[5m])))"}]},
    }
    s = state(profile="generic", mappings=mappings)
    caps = available_capabilities(s)
    assert "http_request_latency" in caps
    assert "database_query_duration" in caps
    assert "cpu_utilization" not in caps

    ids = {t.id for t in select_templates(s, "auto")}
    assert "http_latency_high" in ids
    assert "db_slow_queries" in ids
    assert "cpu_pressure" not in ids            # cpu unmapped


def test_missing_integration_disables_template():
    s = state(
        profile="shoppulse",
        integrations={"prometheus": True, "loki": False, "app_health": True, "github": True},
    )
    ids = {t.id for t in select_templates(s, "auto")}
    assert "app_error_spike" not in ids          # requires loki
    assert "http_latency_high" in ids            # prometheus only


def test_typed_incident_filters_by_keywords():
    s = state(profile="shoppulse", desc="payments are failing at checkout")
    templates = select_templates(s, "payment_failure")
    ids = {t.id for t in templates}
    assert "payment_service_failure" in ids
    assert "http_latency_high" not in ids


def test_seed_hypotheses_produces_hypothesis_objects():
    s = state(profile="shoppulse")
    hs = _seed_hypotheses(s, "auto")
    assert len(hs) > 10
    assert all(h.status == "open" for h in hs)
    assert any("fault injection" in h.description for h in hs)


def test_every_template_has_valid_category():
    valid = {
        "application_failures", "http_error_spikes", "http_latency",
        "database_failures", "database_performance", "infrastructure_pressure",
        "deployment_regressions", "external_dependencies", "background_jobs",
    }
    for t in TEMPLATES:
        assert t.category in valid, t.id
        assert t.description.strip()
