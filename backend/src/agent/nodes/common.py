"""Shared helpers for evidence-collection nodes."""

from __future__ import annotations

import json
import math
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

# ---------------------------------------------------------------------------
# Standard evidence model normalization (collector boundary)
# ---------------------------------------------------------------------------
_EVIDENCE_TYPE_BY_SOURCE = {
    "prometheus": "metric",
    "loki": "log",
    "github": "change",
    "app": "health",
    "shoppulse": "state",
}
_TOOL_EVIDENCE_TYPES = {
    "shoppulse_health": "health",
    "shoppulse_health_details": "health",
    "shoppulse_build_info": "change",
    "app_health_check": "health",
}
_HEALTH_TOOLS = {"shoppulse_health", "shoppulse_health_details", "app_health_check"}


def _evidence_type_for(source: str, tool: str) -> str:
    return _TOOL_EVIDENCE_TYPES.get(tool) or _EVIDENCE_TYPE_BY_SOURCE.get(source, "other")


def _is_empty_result(source: str, payload: dict[str, Any]) -> bool:
    """Distinguish 'queried successfully, nothing there' from real data.
    Missing evidence is NEVER converted into a healthy observation."""
    if source == "prometheus":
        data = payload.get("data") or {}
        return "result" in data and not data.get("result")
    if source == "loki":
        return not (payload.get("entries") or payload.get("streams"))
    if source == "github":
        return not (payload.get("commits") or payload.get("files"))
    return False


def _observation_for(source: str, tool: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """Best-effort normalized observation - never invents values."""
    if source == "prometheus":
        data = payload.get("data") or {}
        for series in data.get("result") or []:
            value = series.get("value")
            if value is None and series.get("values"):
                value = series["values"][-1]
            if value and len(value) >= 2:
                try:
                    f = float(value[1])
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(f):
                    # NaN/Inf (e.g. histogram_quantile on empty buckets) is
                    # not valid JSON - skip rather than corrupt the row.
                    continue
                obs: dict[str, Any] = {"value": f}
                metric = series.get("metric")
                if metric:
                    obs["labels"] = metric
                return obs
        return None
    if tool in _HEALTH_TOOLS:
        health = payload.get("health") or payload
        status = health.get("status") or payload.get("status")
        if status is not None:
            return {"status": status}
    if source == "github" and payload.get("sha"):
        return {"sha": payload.get("sha"),
                "message": ((payload.get("commit") or {}).get("message") or "")[:200]}
    return None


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
                evidence_type=_evidence_type_for(source, tool),  # type: ignore[arg-type]
                capability=call_spec.get("capability"),
                observation=_observation_for(source, tool, payload),
                collection_status="empty" if _is_empty_result(source, payload) else "success",
                project_id=state.get("project_id"),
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
