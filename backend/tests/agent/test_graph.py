"""End-to-end graph tests with a mocked MCP executor (no live services)."""

import pytest

from src.agent.context import current_executor, use_executor
from src.agent.graph import MAX_ITERATIONS, build_investigation_graph, route_after_evaluate
from src.agent.nodes.finalize import compute_confidence
from src.agent.state import Hypothesis, InvestigationState
from src.agent.tools.executor import TOOL_BUDGET, ToolResult

WINDOW = (1700000000.0, 1700003600.0)


# ---------------------------------------------------------------------------
# Mock executor
# ---------------------------------------------------------------------------
class MockExecutor:
    def __init__(self, responses=None, fail_tools=None):
        self.responses = responses or {}
        self.fail_tools = set(fail_tools or [])
        self.calls = []

    async def call(self, tool, arguments=None):
        self.calls.append((tool, arguments or {}))
        if tool in self.fail_tools:
            return ToolResult(ok=False, tool=tool, arguments=arguments or {},
                             error="tool unavailable", error_code="TEST")
        payload = self.responses.get(tool, self._default(tool))
        return ToolResult(ok=True, tool=tool, arguments=arguments or {}, result=payload)

    @staticmethod
    def _default(tool):
        if tool.startswith("prometheus"):
            return {"status": "success", "data": {"resultType": "vector",
                    "result": [{"metric": {}, "value": [1, "0"]}]}}
        if tool == "loki_query":
            return {"status": "success", "result_type": "streams", "entries": [], "stats": {}}
        if tool == "shoppulse_health":
            return {"status": "success", "health": {"status": "ok", "service": "shoppulse-api",
                    "checks": {"database": {"ok": True}}}}
        if tool == "shoppulse_build_info":
            return {"status": "success", "build": {"version": "1.0.0", "build_id": "b", "git_sha": "abc"}}
        if tool == "shoppulse_fault_catalog":
            return {"status": "success", "active_faults": [], "scenarios": [], "notes": {}}
        if tool == "github_get_commits":
            return {"status": "success", "commits": [], "count": 0}
        if tool == "github_get_commit_details":
            return {"status": "success", "commit": {"message": "m"}, "files": [], "stats": {}}
        if tool == "github_get_repository":
            return {"status": "success", "repository": {"name": "r"}}
        return {"status": "success"}


def prom_vector(value="0", metric=None):
    return {"status": "success", "data": {"resultType": "vector",
            "result": [{"metric": metric or {}, "value": [1, value]}]}}


def prom_matrix(values):
    return {"status": "success", "data": {"resultType": "matrix",
            "result": [{"metric": {}, "values": [[t, v] for t, v in values]}]}}


def loki_entries(lines):
    return {"status": "success", "result_type": "streams",
            "entries": [{"timestamp": "2023-11-14T22:13:20Z", "line": line,
                         "labels": {"container": "shoppulse-api"},
                         "parsed_fields": pf}
                        for line, pf in lines], "stats": {}}


async def run_graph(payload, executor):
    graph = build_investigation_graph()
    state: InvestigationState = {
        "incident_id": "test_inc",
        "incident_description": payload.get("description", "test incident"),
        "incident_type": payload.get("type", "unknown"),
        "detected_at": WINDOW[1],
        "investigation_window": WINDOW,
    }
    async with use_executor(executor):
        return await graph.ainvoke(state)


def report_of(result):
    r = result.get("root_cause_report")
    return r.model_dump() if hasattr(r, "model_dump") else r


# ---------------------------------------------------------------------------
# Scenario tests
# ---------------------------------------------------------------------------
async def test_api_failure_with_active_fault():
    ex = MockExecutor(responses={
        "shoppulse_fault_catalog": {"status": "success",
            "active_faults": [{"name": "apiFailure", "config": {"routes": ["/api/products"]}}],
            "scenarios": [], "notes": {}},
        "loki_query": loki_entries([
            ('{"message":"fault activated"}', {"message": "fault activated"}),
            ('{"level":"error","status":500,"message":"GET /api/products -> 500"}',
             {"level": "error", "status": 500, "message": "err"}),
        ]),
    })
    # make faults_active metric non-zero for the faults_active query
    orig_call = ex.call
    async def call(tool, args=None):
        res = await orig_call(tool, args)
        if res.ok and tool == "prometheus_range_query" and "shoppulse_faults_active" in (args or {}).get("query", ""):
            res.result = prom_matrix([(WINDOW[0] + i * 60, "1") for i in range(3)])
        return res
    ex.call = call

    result = await run_graph({"type": "api_failure", "description": "API returning 500s"}, ex)
    report = report_of(result)

    assert result["status"] == "completed"
    assert report is not None
    assert report["probable_root_cause"]
    assert not report["probable_root_cause"].lower().startswith("undetermined")
    assert report["supporting_evidence"]
    # every cited id exists
    valid = {e.id for e in result["collected_evidence"]}
    for eid in report["supporting_evidence"]:
        assert eid in valid
    assert result["tool_call_count"] > 0
    assert result["iteration"] >= 1


async def test_latency_incident_runs():
    ex = MockExecutor(responses={
        "prometheus_range_query": prom_matrix([(WINDOW[0] + i * 60, "0.8") for i in range(5)]),
    })
    result = await run_graph({"type": "latency", "description": "API is slow, p99 high"}, ex)
    assert result["status"] == "completed"
    assert result["incident_type"] == "latency"
    report = report_of(result)
    assert report["incident_summary"]


async def test_db_issue_unhealthy_database():
    ex = MockExecutor(responses={
        "shoppulse_health": {"status": "success", "health": {"status": "degraded",
            "service": "shoppulse-api", "checks": {"database": {"ok": False, "latencyMs": 3000}}}},
        "prometheus_query": prom_vector("12", {"__name__": "shoppulse_db_pool_waiting_queries"}),
    })
    result = await run_graph({"type": "db_issue", "description": "database unavailable"}, ex)
    report = report_of(result)
    assert result["status"] == "completed"
    assert report["confidence"] >= 0.0


async def test_payment_failure():
    ex = MockExecutor(responses={
        "loki_query": loki_entries([
            ('{"message":"payment declined"}', {"message": "payment declined"}),
        ]),
        "prometheus_range_query": prom_matrix([(WINDOW[0] + i * 60, "1") for i in range(4)]),
    })
    result = await run_graph({"type": "payment_failure", "description": "payments failing"}, ex)
    assert result["status"] == "completed"
    assert result["incident_type"] == "payment_failure"


async def test_container_resource_issue():
    ex = MockExecutor(responses={
        "prometheus_query": prom_vector("0.95", {"name": "shoppulse-api"}),
    })
    result = await run_graph({"type": "container_failure", "description": "container using 100% cpu"}, ex)
    assert result["status"] == "completed"


async def test_deployment_regression_with_commits():
    ex = MockExecutor(responses={
        "github_get_commits": {"status": "success", "count": 2,
            "commits": [{"sha": "aaa111", "message": "refactor orders"},
                        {"sha": "bbb222", "message": "update payment"}]},
        "github_get_commit_details": {"status": "success",
            "commit": {"sha": "bbb222", "message": "update payment"},
            "files": [{"filename": "src/pay.ts"}], "stats": {"total": 10}},
    })
    result = await run_graph({"type": "deployment_regression",
                              "description": "errors started after latest deploy"}, ex)
    report = report_of(result)
    assert result["status"] == "completed"
    dep_ids = result.get("deployment_evidence") or []
    assert dep_ids, "expected deployment evidence"


async def test_job_failure():
    ex = MockExecutor(responses={
        "prometheus_range_query": prom_matrix([(WINDOW[0] + i * 60, "3") for i in range(4)]),
    })
    result = await run_graph({"type": "job_failure", "description": "background jobs failing"}, ex)
    assert result["status"] == "completed"
    assert result["incident_type"] == "job_failure"


async def test_unknown_incident_type():
    ex = MockExecutor()
    result = await run_graph({"type": "unknown", "description": "something weird"}, ex)
    assert result["status"] == "completed"
    report = report_of(result)
    assert report["probable_root_cause"].lower().startswith("undetermined") or report["confidence"] <= 0.95


async def test_keyword_classification_without_explicit_type():
    ex = MockExecutor()
    result = await run_graph({"type": "unknown",
                              "description": "checkout payments returning 402 errors"}, ex)
    assert result["incident_type"] == "payment_failure"


# ---------------------------------------------------------------------------
# Failure / edge cases
# ---------------------------------------------------------------------------
async def test_all_tools_unavailable():
    ex = MockExecutor(fail_tools={
        "prometheus_query", "prometheus_range_query", "loki_query", "loki_get_labels",
        "shoppulse_health", "shoppulse_build_info", "shoppulse_fault_catalog",
        "github_get_commits", "github_get_commit_details", "github_get_repository",
    })
    result = await run_graph({"type": "api_failure", "description": "500s"}, ex)
    report = report_of(result)
    assert result["collected_evidence"] == []
    assert result["investigation_errors"]
    assert report["probable_root_cause"].lower().startswith("undetermined")
    assert report["confidence"] <= 0.3
    assert any("no metrics evidence" in m for m in report["missing_evidence"])


async def test_partial_tool_failure_still_completes():
    ex = MockExecutor(fail_tools={"github_get_commits", "loki_query"})
    result = await run_graph({"type": "api_failure", "description": "500 errors"}, ex)
    assert result["status"] == "completed"
    assert result["collected_evidence"]  # prometheus + shoppulse still worked
    assert result["investigation_errors"]


async def test_contradictory_evidence_refutes_fault_hypothesis():
    """Catalog shows NO active faults and no fault logs -> fault hyp refuted."""
    ex = MockExecutor(responses={
        "shoppulse_fault_catalog": {"status": "success", "active_faults": [],
                                    "scenarios": [], "notes": {}},
        "loki_query": {"status": "success", "result_type": "streams", "entries": [], "stats": {}},
    })
    result = await run_graph({"type": "api_failure", "description": "500s"}, ex)
    hyps = result["investigation_hypotheses"]
    fault_hyp = next((h for h in hyps if "fault" in h.description.lower()), None)
    assert fault_hyp is not None
    assert fault_hyp.status == "refuted"


async def test_insufficient_evidence_undetermined():
    ex = MockExecutor(responses={
        "shoppulse_fault_catalog": {"status": "success", "active_faults": [], "scenarios": [], "notes": {}},
        "github_get_commits": {"status": "success", "commits": [], "count": 0},
    })
    result = await run_graph({"type": "api_failure", "description": "intermittent weirdness"}, ex)
    report = report_of(result)
    assert report["probable_root_cause"].lower().startswith("undetermined")
    assert report["confidence"] <= 0.3


async def test_invalid_evidence_references_dropped():
    """Finalize must drop supporting ids that don't exist in collected_evidence."""
    ex = MockExecutor()
    result = await run_graph({"type": "api_failure", "description": "500s"}, ex)
    report = report_of(result)
    valid = {e.id for e in result["collected_evidence"]}
    for eid in report["supporting_evidence"] + report["contradictory_evidence"]:
        assert eid in valid


async def test_max_iterations_enforced():
    """evaluate increments iteration; route stops at MAX_ITERATIONS."""
    state: InvestigationState = {
        "iteration": MAX_ITERATIONS,
        "tool_call_count": 5,
        "investigation_hypotheses": [Hypothesis(description="x", status="inconclusive")],
    }
    assert route_after_evaluate(state) == "root_cause"

    state["iteration"] = MAX_ITERATIONS - 1
    assert route_after_evaluate(state) == "plan"


async def test_budget_blocks_refinement():
    state: InvestigationState = {
        "iteration": 0,
        "tool_call_count": TOOL_BUDGET,
        "investigation_hypotheses": [Hypothesis(description="x", status="inconclusive")],
    }
    assert route_after_evaluate(state) == "root_cause"


async def test_no_inconclusive_hypotheses_no_refine():
    state: InvestigationState = {
        "iteration": 0,
        "tool_call_count": 5,
        "investigation_hypotheses": [Hypothesis(description="x", status="supported")],
    }
    assert route_after_evaluate(state) == "root_cause"


async def test_graph_never_exceeds_iteration_cap():
    """Full run: iteration must never exceed MAX_ITERATIONS."""
    ex = MockExecutor()
    result = await run_graph({"type": "unknown", "description": "mystery"}, ex)
    assert result["iteration"] <= MAX_ITERATIONS + 1  # evaluate runs once per pass


async def test_executor_context_cleanup():
    """use_executor must reset the context var even on exception."""
    ex = MockExecutor()
    assert current_executor() is None
    async with use_executor(ex):
        assert current_executor() is ex
    assert current_executor() is None
    with pytest.raises(RuntimeError):
        async with use_executor(ex):
            raise RuntimeError("boom")
    assert current_executor() is None


async def test_confidence_rubric_bounds():
    state: InvestigationState = {
        "collected_evidence": [],
        "investigation_hypotheses": [],
        "correlation_findings": [],
        "investigation_window": WINDOW,
    }
    # empty everything -> 0
    assert compute_confidence(state, [], [], 0) == 0.0
    # max possible still capped at 0.95
    from src.agent.state import EvidenceItem
    evs = [EvidenceItem(source=s, tool="t", query="{}", time_range=WINDOW)
           for s in ("prometheus", "loki", "shoppulse", "github")]
    state["collected_evidence"] = evs
    ids = [e.id for e in evs]
    state["investigation_hypotheses"] = [Hypothesis(description="h", status="supported",
                                                  confidence_contribution=0.3)]
    state["correlation_findings"] = [{"description": "d", "evidence_ids": ids,
                                      "strength": "strong", "note": ""}]
    score = compute_confidence(state, ids, [], 0)
    assert 0 < score <= 0.95


async def test_collected_evidence_serializable_after_run():
    import json
    ex = MockExecutor()
    result = await run_graph({"type": "api_failure", "description": "500s"}, ex)
    json.dumps(result["collected_evidence"], default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o))
