"""collect_metrics node - Prometheus evidence via MCP."""

from __future__ import annotations

from typing import Any

from src.agent.context import current_executor
from src.agent.state import InvestigationState
from src.agent.tools.executor import McpExecutor
from src.agent.nodes.common import collect_plan


async def collect_metrics(
    state: InvestigationState,
    executor: McpExecutor | None = None,
) -> dict[str, Any]:
    """Collect metric evidence (error rates, latency, DB, jobs, payments,
    containers, faults) for the incident type in state."""
    ex = executor or current_executor()
    if ex is not None:
        return await collect_plan(state, ex, "metrics", "prometheus")

    async with McpExecutor.from_settings() as ex:
        return await collect_plan(state, ex, "metrics", "prometheus")
