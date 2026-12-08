"""Shared helpers for evidence-collection nodes."""

from __future__ import annotations

import json
from typing import Any

from src.agent.state import (
    BUCKET_BY_SOURCE,
    EvidenceItem,
    EvidenceSource,
    InvestigationState,
    append_evidence,
)
from src.agent.tools.executor import McpExecutor

MAX_EVIDENCE_ITEMS = 200  # payload-size guard


async def collect_plan(
    state: InvestigationState,
    executor: McpExecutor,
    plan_key: str,
    source: EvidenceSource,
) -> dict[str, Any]:
    """Execute one section of the query plan and fold results into state.

    Returns a partial-state dict: new evidence, bucket IDs, errors,
    tool_call_count delta, selected_tools.
    """
    from src.agent.tools.queries import build_plan

    plan = build_plan(state).get(plan_key, [])
    new_evidence: list[EvidenceItem] = []
    bucket_ids: list[str] = []
    errors: list[str] = []
    selected: list[str] = []
    calls = 0

    for call_spec in plan:
        tool = call_spec["tool"]
        args = call_spec.get("arguments") or {}
        summary = call_spec.get("summary", tool)

        # Skip the deploy node's deferred resolution marker
        if tool.startswith("__"):
            continue

        selected.append(tool)
        result = await executor.call(tool, args)
        calls += 1 if not result.cached else 0

        # Cached results were already stored as evidence on the first pass;
        # skip re-recording to avoid duplicate evidence items.
        if result.cached:
            continue

        window = state.get("investigation_window")
        if result.ok:
            payload = result.result if isinstance(result.result, dict) else {"value": result.result}
            # Trim oversized payloads
            truncated = False
            try:
                if len(json.dumps(payload, default=str)) > 50_000:
                    payload = {"_truncated": True, "preview": json.dumps(payload, default=str)[:2000]}
                    truncated = True
            except (TypeError, ValueError):
                truncated = True

            item = EvidenceItem(
                source=source,
                tool=tool,
                query=json.dumps(args, sort_keys=True, default=str),
                time_range=window,
                summary=summary,
                data=payload,
                truncated=truncated,
            )
            new_evidence.append(item)
            bucket_ids.append(item.id)
        else:
            errors.append(f"{tool}: {result.error}")
            # Still record the failed call as evidence-of-absence marker? No -
            # failures go to investigation_errors only (missing evidence is
            # reported at finalize time).

    # Cap total stored evidence
    existing = state.get("collected_evidence") or []
    room = max(0, MAX_EVIDENCE_ITEMS - len(existing))
    kept = new_evidence[:room]
    dropped = len(new_evidence) - len(kept)
    if dropped:
        errors.append(f"evidence cap reached; dropped {dropped} items")

    bucket = BUCKET_BY_SOURCE[source]
    update: dict[str, Any] = {
        "collected_evidence": [*existing, *kept],
        bucket: [*(state.get(bucket) or []), *[i.id for i in kept]],
        "investigation_errors": [*(state.get("investigation_errors") or []), *errors],
        "tool_call_count": (state.get("tool_call_count") or 0) + calls,
        "selected_tools": sorted(set((state.get("selected_tools") or []) + selected)),
    }
    return update
