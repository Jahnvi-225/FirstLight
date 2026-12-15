"""Tests for the evaluation framework (engine mocked - no live services)."""

import pytest

from evaluation.runner import load_scenarios, run_evaluation
from evaluation.scoring import aggregate, classify_root_cause, score_scenario


# ---------------------------------------------------------------------------
# Scenario dataset integrity
# ---------------------------------------------------------------------------
def test_scenarios_load_and_cover_required_cases():
    scenarios = load_scenarios()
    ids = {s["id"] for s in scenarios}
    assert len(scenarios) >= 10
    # every activatable ShopPulse fault has a scenario
    for fault in ("apiFailure", "apiLatency", "dbUnavailable", "slowQuery",
                  "poolSaturation", "paymentFailure", "deploymentRegression", "jobFailure"):
        assert any((s.get("setup") or {}).get("fault") == fault for s in scenarios), fault
    # unknown + insufficient-evidence cases exist
    assert any(s["expected"].get("expect_undetermined") for s in scenarios)


def test_scenarios_have_required_fields():
    for s in load_scenarios():
        assert s["id"] and s["description"]
        assert "submit" in s and "expected" in s
        assert s["submit"].get("incident_description") or s["description"]


# ---------------------------------------------------------------------------
# Root-cause classification
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("active fault injection on API routes", "fault_injection"),
    ("recent commit introduced a regression", "deployment"),
    ("database pool saturation", "database"),
    ("payment service failure", "payment"),
    ("container cpu exhaustion", "container"),
    ("background job failures", "job"),
    ("high API latency p99", "performance"),
    ("Undetermined - insufficient evidence", "undetermined"),
    ("", "undetermined"),
])
def test_classify_root_cause(text, expected):
    assert classify_root_cause(text) == expected


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def fake_result(**over):
    base = {
        "incident_id": "inv_x",
        "incident_type": "api_failure",
        "severity": "high",
        "status": "completed",
        "tool_calls": 14,
        "iterations": 2,
        "evidence_count": 14,
        "evidence_sources": ["prometheus", "loki", "shoppulse"],
        "evidence_ids": ["ev_1", "ev_2"],
        "hypotheses": [{"description": "fault", "status": "supported"}],
        "report": {
            "affected_services": ["api"],
            "probable_root_cause": "active fault injection on API routes",
            "confidence": 0.7,
            "supporting_evidence": ["ev_1", "ev_2"],
            "contradictory_evidence": [],
            "recommended_next_steps": [],
            "timeline": [],
            "missing_evidence": [],
            "investigation_duration_seconds": 5.0,
        },
        "summary": "done",
        "errors": [],
    }
    base.update(over)
    return base


def scenario(**over):
    s = {
        "id": "test_scenario",
        "description": "d",
        "submit": {"incident_type": "api_failure"},
        "expected": {
            "incident_type": ["api_failure"],
            "affected_services_any": ["api"],
            "evidence_sources": ["prometheus"],
            "root_cause_categories": ["fault_injection"],
            "expect_undetermined": False,
        },
    }
    s.update(over)
    return s


def test_score_perfect_result():
    sc = score_scenario(scenario(), fake_result(), "deterministic")
    assert sc.passed
    assert sc.classification_correct and sc.services_correct
    assert sc.evidence_sources_covered and sc.root_cause_category_correct
    assert sc.abstention_correct and sc.citation_validity == 1.0


def test_score_wrong_classification():
    sc = score_scenario(scenario(), fake_result(incident_type="unknown"), "deterministic")
    assert not sc.classification_correct
    assert not sc.passed


def test_score_hallucinated_citations_counted():
    r = fake_result()
    r["report"]["supporting_evidence"] = ["ev_1", "ev_FAKE"]
    sc = score_scenario(scenario(), r, "deterministic")
    assert sc.citation_validity == 0.5
    assert sc.unsupported_claims == 1


def test_score_wrong_abstention():
    """Expected determined but engine says undetermined -> abstention fails."""
    r = fake_result()
    r["report"]["probable_root_cause"] = "Undetermined - insufficient evidence"
    sc = score_scenario(scenario(), r, "deterministic")
    assert not sc.abstention_correct
    assert not sc.root_cause_category_correct  # undetermined not in expected categories


def test_score_expected_undetermined_passes():
    s = scenario(expected={
        "incident_type": ["unknown"], "expect_undetermined": True,
        "root_cause_categories": ["undetermined"],
    })
    r = fake_result(incident_type="unknown")
    r["report"]["probable_root_cause"] = "Undetermined - insufficient evidence"
    r["report"]["supporting_evidence"] = []
    sc = score_scenario(s, r, "deterministic")
    assert sc.abstention_correct
    assert sc.root_cause_category_correct


def test_score_incomplete_result():
    sc = score_scenario(scenario(), {"status": "failed", "report": {}}, "deterministic")
    assert not sc.completed
    assert sc.error


def test_score_no_result():
    sc = score_scenario(scenario(), None, "deterministic")
    assert sc.error == "no result returned"


# ---------------------------------------------------------------------------
# Runner with fake engine
# ---------------------------------------------------------------------------
async def fake_investigate_factory(mapping):
    async def fn(payload):
        return mapping.get(payload["incident_description"], fake_result())
    return fn


async def test_run_evaluation_all_pass():
    scenarios = [scenario(id="s1"), scenario(id="s2")]
    investigate = await fake_investigate_factory({})
    report = await run_evaluation(scenarios, mode="deterministic", investigate=investigate)
    assert report["aggregate"]["scenarios"] == 2
    assert report["aggregate"]["completed"] == 2
    assert report["aggregate"]["classification"]["rate"] == 1.0


async def test_run_evaluation_engine_error_graceful():
    async def bad(payload):
        raise TimeoutError("engine timed out")
    report = await run_evaluation([scenario()], mode="deterministic", investigate=bad)
    s = report["scores"][0]
    assert s["error"]
    assert report["aggregate"]["completed"] == 0


async def test_run_evaluation_partial_evidence():
    """Missing sources -> coverage check fails but doesn't crash."""
    r = fake_result()
    r["evidence_sources"] = ["prometheus"]  # missing loki+shoppulse
    report = await run_evaluation(
        [scenario(expected_extra:={})] if False else [scenario()],
        mode="deterministic",
        investigate=await fake_investigate_factory({"d": r}),
    )
    # scenario expects prometheus only in base; override to require all three
    sc = score_scenario(
        scenario(expected={"incident_type": ["api_failure"],
                           "evidence_sources": ["prometheus", "loki", "shoppulse"]}),
        r, "deterministic")
    assert sc.evidence_sources_covered is False


async def test_run_evaluation_repeat_runs():
    scenarios = [scenario(id="s1")]
    report = await run_evaluation(scenarios, mode="deterministic",
                                  investigate=await fake_investigate_factory({}), repeat=3)
    assert report["aggregate"]["scenarios"] == 3
    assert all(s["scenario_id"].startswith("s1#run") for s in report["scores"])


async def test_aggregate_reports_per_category():
    scores = [
        score_scenario(scenario(id="a"), fake_result(), "deterministic"),
        score_scenario(scenario(id="b"), fake_result(incident_type="unknown"), "deterministic"),
    ]
    agg = aggregate(scores)
    assert agg["classification"]["passed"] == 1
    assert agg["classification"]["total"] == 2
    assert agg["classification"]["rate"] == 0.5
    # no single aggregate score field that could hide failures
    assert "overall_score" not in agg
    assert "accuracy" not in agg or isinstance(agg.get("accuracy"), dict)


# ---------------------------------------------------------------------------
# Reliability: graceful degradation scenarios
# ---------------------------------------------------------------------------
async def test_reliability_llm_unavailable():
    """Engine-level: LLM failure shouldn't affect deterministic outcome.
    (Engine behavior covered in test_llm.py; here verify scoring tolerates it.)"""
    r = fake_result()
    r["llm_provider"] = "disabled"
    sc = score_scenario(scenario(), r, "deterministic")
    assert sc.passed


async def test_reliability_missing_prometheus_data():
    """Result with errors recorded but still completes -> scored, errors visible."""
    r = fake_result()
    r["errors"] = ["prometheus_query: PROMETHEUS_UNAVAILABLE"]
    r["evidence_sources"] = ["loki", "shoppulse"]
    sc = score_scenario(
        scenario(expected={"incident_type": ["api_failure"],
                           "evidence_sources": ["loki"],
                           "root_cause_categories": ["fault_injection", "undetermined"]}),
        r, "deterministic")
    assert sc.completed
    assert sc.investigation_errors


async def test_reliability_contradictory_evidence():
    r = fake_result()
    r["report"]["contradictory_evidence"] = ["ev_2"]
    sc = score_scenario(scenario(), r, "deterministic")
    assert sc.completed  # contradictions recorded, not fatal


async def test_reliability_budget_exhausted_still_scored():
    r = fake_result()
    r["tool_calls"] = 40
    r["iterations"] = 2
    sc = score_scenario(scenario(), r, "deterministic")
    assert sc.tool_calls == 40
    assert sc.iterations == 2


# ---------------------------------------------------------------------------
# Capability-aware deterministic scoring (project-agnostic evaluation)
# ---------------------------------------------------------------------------
from src.agent.nodes.evaluate import _capability_signal, _signals_db, _signals_generic, _signals_latency
from src.agent.state import EvidenceItem


def _prom_evidence(capability: str, value: str) -> EvidenceItem:
    return EvidenceItem(
        source="prometheus", tool="prometheus_query_range",
        query='{"expr": "custom_metric"}', capability=capability,
        data={"data": {"result": [{"metric": {}, "values": [[1, value]]}]}},
    )


def test_capability_signal_detects_nonzero():
    state = {"collected_evidence": [_prom_evidence("http_error_rate", "0.5")]}
    assert _capability_signal(state, "http_error_rate") is True
    assert _capability_signal(state, "database_query_duration") is False


def test_capability_signal_ignores_zero_and_unmapped():
    state = {"collected_evidence": [
        _prom_evidence("http_error_rate", "0"),
        EvidenceItem(source="prometheus", tool="prometheus_query_range",
                     query='{"expr": "up"}', data={"data": {"result": []}}),
    ]}
    assert _capability_signal(state, "http_error_rate") is False


def test_generic_signals_use_capabilities_without_shoppulse_names():
    state = {"collected_evidence": [
        _prom_evidence("http_error_rate", "2.5"),
        _prom_evidence("http_request_rate", "10"),
    ]}
    support, _ = _signals_generic(state)
    assert support >= 1  # error-rate capability alone scores, no shoppulse_* names needed


def test_db_signals_use_capabilities():
    state = {"collected_evidence": [
        _prom_evidence("database_connection_pressure", "3"),
        _prom_evidence("database_query_duration", "0.4"),
    ]}
    support, _ = _signals_db(state)
    assert support >= 3


def test_latency_signals_use_capabilities():
    state = {"collected_evidence": [
        _prom_evidence("http_request_latency", "0.8"),
    ]}
    support, _ = _signals_latency(state)
    assert support >= 1


def test_http_error_hypothesis_supported_by_capability_evidence():
    """Regression: 'HTTP 5xx error rate spike' must reach 'supported' on
    capability evidence alone - it previously fell through to the generic
    evaluator whose threshold (3) is unreachable, yielding 'undetermined'."""
    from src.agent.nodes.evaluate import _score_hypothesis, _signals_http_error
    from src.agent.state import Hypothesis

    state = {"collected_evidence": [
        _prom_evidence("http_error_rate", "0.10"),
        _prom_evidence("http_request_rate", "0.26"),
    ]}
    support, _ = _signals_http_error(state)
    assert support >= 2

    h = Hypothesis(description="HTTP 5xx error rate spike on application endpoints")
    _score_hypothesis(state, h)
    assert h.status == "supported"
    assert h.confidence_contribution >= 0.2
