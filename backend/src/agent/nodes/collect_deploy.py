"""collect_deploy node - GitHub deployment/change evidence via MCP."""

from __future__ import annotations

import json
from typing import Any

from src.agent.context import current_executor
from src.agent.state import EvidenceItem, InvestigationState
from src.agent.tools.executor import McpExecutor
from src.agent.tools.queries import build_plan
from src.agent.nodes.common import collect_plan


async def collect_deployment_changes(
    state: InvestigationState,
    executor: McpExecutor | None = None,
) -> dict[str, Any]:
    """Collect deployment evidence: commits inside the investigation window
    and details of the most recent one. Read-only GitHub access."""
    ex = executor or current_executor()
    own_executor = ex is None
    if own_executor:
        ex = McpExecutor.from_settings()
        await ex.__aenter__()
    try:
        update = await collect_plan(state, ex, "deploy", "github")

        # Resolve deferred "latest commit detail" call if planned
        plan = build_plan(state).get("deploy", [])
        if any(c["tool"] == "__resolve_latest_commit__" for c in plan):
            commits_ev = [
                e for e in (update.get("collected_evidence") or [])
                if e.tool == "github_get_commits"
            ]
            latest_sha = None
            if commits_ev:
                commits = commits_ev[-1].data.get("commits") or []
                if commits:
                    latest_sha = commits[0].get("sha")
            # fall back to state's own evidence if node ran standalone twice
            if not latest_sha:
                for e in reversed(state.get("collected_evidence") or []):
                    if e.tool == "github_get_commits":
                        cs = e.data.get("commits") or []
                        if cs:
                            latest_sha = cs[0].get("sha")
                            break
            if latest_sha:
                res = await ex.call("github_get_commit_details", {"sha": latest_sha})
                if res.ok:
                    raw = res.result if isinstance(res.result, dict) else {}
                    commit = raw.get("commit") or {}
                    item = EvidenceItem(
                        source="github",
                        tool="github_get_commit_details",
                        query=json.dumps({"sha": latest_sha}, sort_keys=True),
                        time_range=state.get("investigation_window"),
                        summary=f"commit {str(latest_sha)[:8]} detail",
                        evidence_type="change",
                        observation={"sha": raw.get("sha")},
                        collection_status="success" if raw.get("sha") else "empty",
                        project_id=state.get("project_id"),
                        data={
                            "sha": raw.get("sha"),
                            "message": commit.get("message"),
                            "files": raw.get("files") or [],
                            "stats": raw.get("stats"),
                        },
                    )
                    update["collected_evidence"] = [*update.get("collected_evidence", []), item]
                    update["deployment_evidence"] = [
                        *(update.get("deployment_evidence") or []), item.id
                    ]
                else:
                    update["investigation_errors"] = [
                        *update.get("investigation_errors", []),
                        f"github_get_commit_details: {res.error}",
                    ]
        return update
    finally:
        if own_executor:
            await ex.__aexit__(None, None, None)
