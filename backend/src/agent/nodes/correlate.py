"""correlate_evidence node - timeline + deterministic correlation findings."""

from __future__ import annotations

import json
from typing import Any

from src.agent.state import (
    CorrelationFinding,
    EvidenceItem,
    InvestigationState,
    TimelinePoint,
)


def _entries(item: EvidenceItem) -> list[dict[str, Any]]:
    """Extract log entries from a loki evidence payload."""
    data = item.data or {}
    return data.get("entries") or []


def _has_active_faults(item: EvidenceItem) -> list[str]:
    return (item.data or {}).get("active_faults") or []


def _commits_in_window(item: EvidenceItem) -> list[dict[str, Any]]:
    return (item.data or {}).get("commits") or []


def _metric_has_signal(item: EvidenceItem) -> bool:
    """True if a prometheus payload contains any non-zero/non-empty series."""
    data = (item.data or {}).get("data") or {}
    for series in data.get("result") or []:
        value = series.get("value")
        if value and value[1] not in ("0", "0.0"):
            return True
        for _, v in series.get("values") or []:
            try:
                if float(v) != 0.0:
                    return True
            except (TypeError, ValueError):
                continue
    return False


def _promql_of(item: EvidenceItem) -> str:
    try:
        return json.loads(item.query).get("query", "")
    except (ValueError, TypeError):
        return ""


async def correlate(state: InvestigationState) -> dict[str, Any]:
    """Build the evidence timeline and deterministic correlation findings.

    Findings describe temporal/structural overlap only - never causation.
    """
    evidence = state.get("collected_evidence") or []

    # --- timeline: one point per evidence item, sorted by collection time ---
    timeline = sorted(
        (
            TimelinePoint(
                timestamp=e.timestamp,
                source=e.source,
                description=e.summary or e.tool,
                evidence_id=e.id,
            )
            for e in evidence
        ),
        key=lambda p: p.timestamp,
    )

    findings: list[CorrelationFinding] = []

    # 1. Active fault injections (direct signal from fault catalog)
    for e in evidence:
        if e.tool == "shoppulse_fault_catalog":
            active = _has_active_faults(e)
            if active:
                names = ", ".join(f.get("name", "?") for f in active)
                findings.append(CorrelationFinding(
                    description=f"Active fault injection present during window: {names}",
                    evidence_ids=[e.id],
                    strength="strong",
                    note="direct observation from fault catalog; correlation only",
                ))

    # 2. Deployment activity inside the window
    for e in evidence:
        if e.tool == "github_get_commits":
            commits = _commits_in_window(e)
            if commits:
                findings.append(CorrelationFinding(
                    description=f"{len(commits)} commit(s) landed inside the investigation window",
                    evidence_ids=[e.id],
                    strength="moderate",
                    note="temporal correlation with incident; not proof of causation",
                ))

    # 3. Error-level logs present
    error_log_items = []
    for e in evidence:
        if e.source == "loki":
            entries = _entries(e)
            errs = [
                en for en in entries
                if (en.get("parsed_fields") or {}).get("level") == "error"
                or (en.get("parsed_fields") or {}).get("status", 0) >= 500
            ]
            if errs:
                error_log_items.append((e, len(errs)))
    if error_log_items:
        findings.append(CorrelationFinding(
            description=f"Error-level application logs observed ({sum(n for _, n in error_log_items)} entries across {len(error_log_items)} queries)",
            evidence_ids=[e.id for e, _ in error_log_items],
            strength="moderate",
            note="log evidence correlates with reported symptoms",
        ))

    # 4. Metric error signals non-zero
    metric_signal_items = [e for e in evidence if e.source == "prometheus" and _metric_has_signal(e)]
    if metric_signal_items:
        findings.append(CorrelationFinding(
            description=f"Prometheus metrics show non-zero error/latency/job signals ({len(metric_signal_items)} queries)",
            evidence_ids=[e.id for e in metric_signal_items[:10]],
            strength="moderate",
            note="metric anomalies inside window; correlation only",
        ))

    # 5. Application health degraded (shoppulse_health payload only)
    for e in evidence:
        if e.tool == "shoppulse_health":
            health = e.data.get("health") or {}
            checks = health.get("checks") or {}
            db_ok = (checks.get("database") or {}).get("ok")
            status = health.get("status")
            if status not in (None, "ok") or db_ok is False:
                findings.append(CorrelationFinding(
                    description=f"Application health reports degraded state (status={status}, db_ok={db_ok})",
                    evidence_ids=[e.id],
                    strength="strong",
                    note="direct health observation",
                ))

    # Dedupe findings by description (refinement passes can re-collect)
    seen = set()
    deduped = []
    for f in findings:
        if f.description not in seen:
            seen.add(f.description)
            deduped.append(f)

    return {
        "evidence_timeline": [p.model_dump() for p in timeline],
        "correlation_findings": deduped,
    }
