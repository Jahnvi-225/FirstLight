"""Tests for the four evidence-collection nodes (mocked executor)."""

import json

import pytest

from src.agent.nodes.collect_app_health import collect_application_health
from src.agent.nodes.collect_deploy import collect_deployment_changes
from src.agent.nodes.collect_logs import collect_logs
from src.agent.nodes.collect_metrics import collect_metrics
from src.agent.state import InvestigationState
from src.agent.tools.executor import ToolResult

WINDOW = (1700000000.0, 1700003600.0)


def make_state(incident_type="api_failure") -> InvestigationState:
    return {
        "incident_id": "inc_test",
        "incident_type": incident_type,
        "severity": "high",
        "status": "investigating",
        "detected_at": WINDOW[1],
        "investigation_window": WINDOW,
        "affected_services": ["api"],
        "collected_evidence": [],
        "metric_evidence": [],
        "log_evidence": [],
        "application_evidence": [],
        "deployment_evidence": [],
        "investigation_errors": [],
        "selected_tools": [],
        "tool_call_count": 0,
        "iteration": 0,
    }


class MockExecutor:
    """Duck-typed McpExecutor replacement."""

    def __init__(self, responses=None, fail_tools=None):
        self.responses = responses or {}
        self.fail_tools = set(fail_tools or [])
        self.calls = []

    async def call(self, tool, arguments=None):
        self.calls.append((tool, arguments or {}))
        if tool in self.fail_tools:
            return ToolResult(ok=False, tool=tool, arguments=arguments or {},
                             error="simulated failure", error_code="TEST_ERROR")
        payload = self.responses.get(tool, {"status": "success", "data": {"result": []}})
        return ToolResult(ok=True, tool=tool, arguments=arguments or {}, result=payload)


# ---------------------------------------------------------------------------
# collect_metrics
# ---------------------------------------------------------------------------
async def test_collect_metrics_success():
    ex = MockExecutor()
    state = make_state("api_failure")
    update = await collect_metrics(state, ex)

    assert update["collected_evidence"], "expected evidence items"
    assert update["metric_evidence"], "expected metric bucket ids"
    # all evidence is prometheus-sourced and ID-referenced
    for item in update["collected_evidence"]:
        assert item.source == "prometheus"
        assert item.id in update["metric_evidence"]
    # used real MCP tools only
    tools = {t for t, _ in ex.calls}
    assert tools <= {"prometheus_query", "prometheus_range_query"}


async def test_collect_metrics_partial_failure():
    ex = MockExecutor(fail_tools={"prometheus_range_query"})
    state = make_state("api_failure")
    update = await collect_metrics(state, ex)
    # instant queries still succeed; range failures recorded as errors
    assert update["investigation_errors"]
    assert any("prometheus_range_query" in e for e in update["investigation_errors"])
    assert update["collected_evidence"]  # partial evidence still collected


async def test_collect_metrics_records_tool_count():
    ex = MockExecutor()
    state = make_state("api_failure")
    update = await collect_metrics(state, ex)
    assert update["tool_call_count"] == len(ex.calls)
    assert update["tool_call_count"] > 0
    assert update["selected_tools"]


# ---------------------------------------------------------------------------
# collect_logs
# ---------------------------------------------------------------------------
async def test_collect_logs_success():
    ex = MockExecutor(responses={"loki_query": {"status": "success", "entries": [{"line": "err"}]}})
    state = make_state("api_failure")
    update = await collect_logs(state, ex)

    assert update["log_evidence"]
    for item in update["collected_evidence"]:
        assert item.source == "loki"
    tools = {t for t, _ in ex.calls}
    assert tools == {"loki_query"}
    # LogQL uses real labels
    for _, args in ex.calls:
        assert "container" in args["query"]


async def test_collect_logs_failure():
    ex = MockExecutor(fail_tools={"loki_query"})
    state = make_state("db_issue")
    update = await collect_logs(state, ex)
    assert update["collected_evidence"] == []
    assert update["investigation_errors"]


# ---------------------------------------------------------------------------
# collect_app_health
# ---------------------------------------------------------------------------
async def test_collect_app_health_success():
    ex = MockExecutor(responses={
        "shoppulse_health": {"status": "ok", "service": "shoppulse-api"},
        "shoppulse_build_info": {"status": "success", "build": {"git_sha": "abc"}},
        "shoppulse_fault_catalog": {"status": "success", "active_faults": [{"name": "apiFailure"}], "scenarios": []},
    })
    state = make_state("api_failure")
    update = await collect_application_health(state, ex)

    assert update["application_evidence"]
    tools = {t for t, _ in ex.calls}
    assert tools == {"shoppulse_health", "shoppulse_build_info", "shoppulse_fault_catalog"}


async def test_collect_app_health_auth_error():
    ex = MockExecutor(fail_tools={"shoppulse_fault_catalog"})
    state = make_state("api_failure")
    update = await collect_application_health(state, ex)
    # health + build still collected; catalog failure recorded
    assert len(update["collected_evidence"]) == 2
    assert any("shoppulse_fault_catalog" in e for e in update["investigation_errors"])


# ---------------------------------------------------------------------------
# collect_deploy
# ---------------------------------------------------------------------------
async def test_collect_deploy_commits_and_details():
    ex = MockExecutor(responses={
        "github_get_commits": {
            "status": "success",
            "commits": [{"sha": "abc1234567890", "message": "fix", "author": "A"}],
            "count": 1,
        },
        "github_get_commit_details": {
            "status": "success",
            "commit": {"sha": "abc1234567890", "message": "fix", "files": [{"filename": "a.ts"}], "stats": {}},
        },
    })
    state = make_state("deployment_regression")
    update = await collect_deployment_changes(state, ex)

    tools = [t for t, _ in ex.calls]
    assert "github_get_commits" in tools
    assert "github_get_commit_details" in tools
    # detail call used the sha from commits result
    detail_call = [a for t, a in ex.calls if t == "github_get_commit_details"][0]
    assert detail_call["sha"] == "abc1234567890"
    assert update["deployment_evidence"]


async def test_collect_deploy_no_commits_in_window():
    ex = MockExecutor(responses={
        "github_get_commits": {"status": "success", "commits": [], "count": 0},
    })
    state = make_state("deployment_regression")
    update = await collect_deployment_changes(state, ex)
    tools = [t for t, _ in ex.calls]
    assert "github_get_commit_details" not in tools  # nothing to detail
    assert update["deployment_evidence"]  # commits call itself is evidence


async def test_collect_deploy_github_down():
    ex = MockExecutor(fail_tools={"github_get_commits"})
    state = make_state("deployment_regression")
    update = await collect_deployment_changes(state, ex)
    assert update["collected_evidence"] == []
    assert update["investigation_errors"]


# ---------------------------------------------------------------------------
# cross-cutting
# ---------------------------------------------------------------------------
async def test_nodes_do_not_import_connectors():
    """Guard: agent nodes must go through MCP executor only."""
    import ast
    from pathlib import Path

    nodes_dir = Path(__file__).resolve().parents[2] / "src" / "agent" / "nodes"
    for f in nodes_dir.glob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and "connectors" in node.module:
                pytest.fail(f"{f.name} imports connector module {node.module}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "connectors" in alias.name:
                        pytest.fail(f"{f.name} imports connector {alias.name}")


async def test_evidence_ids_unique_across_nodes():
    ex = MockExecutor()
    state = make_state("api_failure")
    m = await collect_metrics(state, ex)
    l = await collect_logs({**state, **m}, ex)
    a = await collect_application_health({**state, **m, **l}, ex)
    # final merged state's canonical store must have unique ids
    final_state = {**state, **m, **l, **a}
    ids = [i.id for i in final_state["collected_evidence"]]
    assert len(ids) == len(set(ids))
    # and bucket ids all resolve to stored evidence
    stored = {i.id for i in final_state["collected_evidence"]}
    for bucket in ("metric_evidence", "log_evidence", "application_evidence", "deployment_evidence"):
        for eid in final_state.get(bucket) or []:
            assert eid in stored, f"{bucket} references missing evidence {eid}"


async def test_no_write_tools_invoked():
    """Nodes must only call allowlisted read-only MCP tools."""
    from src.agent.tools.executor import ALLOWED_TOOLS
    ex = MockExecutor()
    state = make_state("unknown")
    await collect_metrics(state, ex)
    await collect_logs(state, ex)
    await collect_application_health(state, ex)
    await collect_deployment_changes(state, ex)
    for tool, _ in ex.calls:
        assert tool in ALLOWED_TOOLS, f"node invoked non-allowlisted tool {tool}"
