"""collect_app_health node - ShopPulse health/build/fault evidence via MCP."""

from __future__ import annotations

from typing import Any

from src.agent.context import current_executor
from src.agent.state import InvestigationState
from src.agent.tools.executor import McpExecutor
from src.agent.nodes.common import collect_plan


async def collect_application_health(
    state: InvestigationState,
    executor: McpExecutor | None = None,
) -> dict[str, Any]:
    """Collect application health, readiness, build identity and active-fault
    metadata via the shoppulse_* MCP tools. Read-only."""
    ex = executor or current_executor()
    source = "app" if (state.get("project_profile") or "shoppulse") != "shoppulse" else "shoppulse"
    if ex is not None:
        return await collect_plan(state, ex, "app", source)

    async with McpExecutor.from_settings() as ex:
        return await collect_plan(state, ex, "app", source)
