"""LangGraph investigation workflow.

Flow (sequential collection - safe shared executor/session):

    initialize -> classify -> plan
      -> collect_metrics -> collect_logs -> collect_app_health -> collect_deploy
      -> correlate -> evaluate
      -> (refine loop back to plan, bounded) | root_cause
      -> recommendations -> finalize -> END
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from src.agent.context import current_executor
from src.agent.nodes.classify import classify
from src.agent.nodes.collect_app_health import collect_application_health
from src.agent.nodes.collect_deploy import collect_deployment_changes
from src.agent.nodes.collect_logs import collect_logs
from src.agent.nodes.collect_metrics import collect_metrics
from src.agent.nodes.correlate import correlate
from src.agent.nodes.evaluate import evaluate
from src.agent.nodes.finalize import finalize
from src.agent.nodes.initialize import initialize
from src.agent.nodes.plan import plan
from src.agent.nodes.recommendations import generate_recommendations
from src.agent.nodes.root_cause import generate_root_cause
from src.agent.state import InvestigationState
from src.agent.tools.executor import TOOL_BUDGET

MAX_ITERATIONS = 2


# ---------------------------------------------------------------------------
# Node wrappers - inject the shared executor from context
# ---------------------------------------------------------------------------
def _with_executor(fn):
    async def wrapper(state: InvestigationState) -> dict[str, Any]:
        return await fn(state, executor=current_executor())
    return wrapper


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------
def route_after_evaluate(state: InvestigationState) -> str:
    """Bounded refinement: re-plan only while inconclusive hypotheses remain,
    iterations < MAX_ITERATIONS, and tool budget is not exhausted."""
    iteration = state.get("iteration") or 0
    calls = state.get("tool_call_count") or 0
    hypotheses = state.get("investigation_hypotheses") or []
    inconclusive = any(
        getattr(h, "status", h.get("status") if isinstance(h, dict) else None) == "inconclusive"
        for h in hypotheses
    )
    if inconclusive and iteration < MAX_ITERATIONS and calls < TOOL_BUDGET:
        return "plan"
    return "root_cause"


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------
def build_investigation_graph():
    """Compile and return the investigation StateGraph."""
    g = StateGraph(InvestigationState)

    g.add_node("initialize", initialize)
    g.add_node("classify", classify)
    g.add_node("plan", plan)
    g.add_node("collect_metrics", _with_executor(collect_metrics))
    g.add_node("collect_logs", _with_executor(collect_logs))
    g.add_node("collect_app_health", _with_executor(collect_application_health))
    g.add_node("collect_deploy", _with_executor(collect_deployment_changes))
    g.add_node("correlate", correlate)
    g.add_node("evaluate", evaluate)
    g.add_node("root_cause", generate_root_cause)
    g.add_node("recommendations", generate_recommendations)
    g.add_node("finalize", finalize)

    g.add_edge(START, "initialize")
    g.add_edge("initialize", "classify")
    g.add_edge("classify", "plan")
    g.add_edge("plan", "collect_metrics")
    g.add_edge("collect_metrics", "collect_logs")
    g.add_edge("collect_logs", "collect_app_health")
    g.add_edge("collect_app_health", "collect_deploy")
    g.add_edge("collect_deploy", "correlate")
    g.add_edge("correlate", "evaluate")
    g.add_conditional_edges(
        "evaluate",
        route_after_evaluate,
        {"plan": "plan", "root_cause": "root_cause"},
    )
    g.add_edge("root_cause", "recommendations")
    g.add_edge("recommendations", "finalize")
    g.add_edge("finalize", END)

    return g.compile()
