"""plan_investigation node - select evidence targets from the query plan."""

from __future__ import annotations

from typing import Any

from src.agent.state import InvestigationState
from src.agent.tools.queries import build_plan


async def plan(state: InvestigationState) -> dict[str, Any]:
    """Compute the evidence plan for this pass and record selected tools.

    On refinement iterations (iteration >= 1) build_plan broadens coverage
    slightly; the executor cache keeps repeat calls cheap.
    """
    plan_map = build_plan(state)
    selected = sorted({
        call["tool"]
        for section in plan_map.values()
        for call in section
        if not call["tool"].startswith("__")
    })
    return {"selected_tools": selected}
