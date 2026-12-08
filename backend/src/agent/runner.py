"""Manual investigation runner.

Usage:
    python -m src.agent.runner --type api_failure --description "API returning 500s"
    python -m src.agent.runner --type db_issue --window-minutes 120

Opens one MCP session for the whole investigation and prints the
structured RootCauseReport as JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from typing import Any

from src.agent.context import use_executor, use_llm
from src.agent.graph import build_investigation_graph
from src.agent.llm.factory import get_llm_provider
from src.agent.state import InvestigationState
from src.agent.tools.executor import McpExecutor


async def run_investigation(payload: dict[str, Any]) -> dict[str, Any]:
    """Run a full investigation. `payload` seeds the initial state."""
    graph = build_investigation_graph()
    state: InvestigationState = {
        "incident_id": payload.get("incident_id"),
        "incident_type": payload.get("incident_type", "unknown"),
        "incident_description": payload.get("incident_description", ""),
        "severity": payload.get("severity"),
        "detected_at": payload.get("detected_at"),
        "investigation_window": payload.get("investigation_window"),
        "affected_services": payload.get("affected_services") or [],
    }

    llm = get_llm_provider()
    async with McpExecutor.from_settings() as executor:
        async with use_executor(executor), use_llm(llm):
            result = await graph.ainvoke(state)

    report = result.get("root_cause_report")
    return {
        "incident_id": result.get("incident_id"),
        "status": result.get("status"),
        "incident_type": result.get("incident_type"),
        "severity": result.get("severity"),
        "tool_calls": result.get("tool_call_count"),
        "iterations": result.get("iteration"),
        "evidence_count": len(result.get("collected_evidence") or []),
        "report": report.model_dump() if hasattr(report, "model_dump") else report,
        "summary": result.get("investigation_summary"),
        "errors": result.get("investigation_errors") or [],
        "llm_assisted_stages": result.get("llm_assisted_stages") or [],
        "llm_provider": getattr(llm, "name", "none"),
    }


def _cli() -> None:
    parser = argparse.ArgumentParser(description="OpsPilot investigation runner")
    parser.add_argument("--type", dest="incident_type", default="unknown")
    parser.add_argument("--description", "-d", default="")
    parser.add_argument("--severity", default=None)
    parser.add_argument("--window-minutes", type=float, default=60.0)
    parser.add_argument("--id", dest="incident_id", default=None)
    args = parser.parse_args()

    end = time.time()
    payload = {
        "incident_id": args.incident_id,
        "incident_type": args.incident_type,
        "incident_description": args.description,
        "severity": args.severity,
        "detected_at": end,
        "investigation_window": (end - args.window_minutes * 60, end),
    }
    result = asyncio.run(run_investigation(payload))
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    _cli()
