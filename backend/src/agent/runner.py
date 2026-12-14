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


async def run_investigation(
    payload: dict[str, Any],
    llm_override: Any | None = None,
) -> dict[str, Any]:
    """Run a full investigation. `payload` seeds the initial state.

    `llm_override`: pass a provider (or DisabledProvider) to force a mode;
    None -> configured provider from settings/env.

    `payload["project_id"]`: when set, resolves the project's integrations
    and scopes every MCP tool call to that project via a signed context
    token. Absent -> legacy env-configured (ShopPulse demo) target.
    """
    graph = build_investigation_graph()

    project_id = payload.get("project_id")
    context_token = None
    project_profile = "shoppulse"
    project_integrations: dict[str, bool] = {}
    project_context: dict[str, Any] | None = None
    if project_id:
        from src.services.project_config import (
            mint_context_token,
            resolve_project_config,
        )
        cfg = await resolve_project_config(project_id)
        if cfg is not None:
            context_token = mint_context_token(cfg)
            project_profile = cfg.profile or "generic"
            project_integrations = {
                "prometheus": cfg.has("prometheus"),
                "loki": cfg.has("loki"),
                "app_health": cfg.has("app_health"),
                "github": cfg.has("github"),
            }
            ctx = cfg.context or {}
            project_context = {
                "project_id": cfg.project_id,
                "name": cfg.project_name,
                "environment": cfg.environment,
                "description": cfg.description,
                "profile": cfg.profile,
                "architecture": ctx.get("architecture") or {},
                "metrics": ctx.get("metrics") or {},
                "logs": ctx.get("logs") or {},
                "investigation": ctx.get("investigation") or {},
            }
        # cfg None (deleted project): fall through to env defaults rather
        # than fail the investigation - evidence will show the gaps.

    state: InvestigationState = {
        "incident_id": payload.get("incident_id"),
        "incident_type": payload.get("incident_type", "unknown"),
        "incident_description": payload.get("incident_description", ""),
        "severity": payload.get("severity"),
        "detected_at": payload.get("detected_at"),
        "investigation_window": payload.get("investigation_window"),
        "affected_services": payload.get("affected_services") or [],
        "project_id": project_id,
        "project_profile": project_profile,
        "project_integrations": project_integrations,
        "project_context": project_context,
    }

    llm = llm_override if llm_override is not None else get_llm_provider()
    async with McpExecutor.from_settings(context_token=context_token) as executor:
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
        "evidence_sources": sorted({
            e.source for e in (result.get("collected_evidence") or [])
        }),
        "evidence_ids": [e.id for e in (result.get("collected_evidence") or [])],
        # full serialized evidence for persistence (payloads already capped)
        "evidence": [
            e.model_dump() if hasattr(e, "model_dump") else dict(e)
            for e in (result.get("collected_evidence") or [])
        ],
        "hypotheses": [
            {
                "description": h.description if hasattr(h, "description") else h.get("description"),
                "status": h.status if hasattr(h, "status") else h.get("status"),
            }
            for h in (result.get("investigation_hypotheses") or [])
        ],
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
