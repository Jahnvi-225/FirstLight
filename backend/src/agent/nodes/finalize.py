"""finalize_investigation node - validate report, compute confidence, finish."""

from __future__ import annotations

import time
from typing import Any

from src.agent.state import (
    CorrelationFinding,
    EvidenceItem,
    Hypothesis,
    InvestigationState,
    RootCauseReport,
    TimelinePoint,
)

MAX_CONFIDENCE = 0.95


def _as_model(item: Any, cls: type) -> Any:
    if isinstance(item, cls):
        return item
    if isinstance(item, dict):
        return cls(**item)
    return item


def compute_confidence(
    state: InvestigationState,
    supporting_ids: list[str],
    contradicting_ids: list[str],
    missing_critical: int,
) -> float:
    """Deterministic confidence rubric from docs/agent_architecture.md.

    confidence = 0.15*min(sources,4) + 0.10*hyp_strength + 0.10*temporal
               + 0.05*direct_signal - 0.15*contradictions - 0.10*missing_critical
    clamped to [0, 0.95].
    """
    evidence = state.get("collected_evidence") or []
    by_id = {e.id: e for e in evidence}

    supporting = [by_id[i] for i in supporting_ids if i in by_id]
    sources = {e.source for e in supporting}

    hypotheses = [
        _as_model(h, Hypothesis) for h in (state.get("investigation_hypotheses") or [])
    ]
    supported = [h for h in hypotheses if getattr(h, "status", None) == "supported"]
    if supported:
        hyp_strength = max(h.confidence_contribution for h in supported) / 0.3  # normalize to ~1.0
        hyp_strength = min(1.0, hyp_strength)
    else:
        hyp_strength = 0.0

    # temporal alignment: fraction of supporting evidence inside window
    window = state.get("investigation_window")
    temporal = 0.0
    if supporting and window:
        inside = sum(
            1 for e in supporting
            if e.time_range and e.time_range[0] <= window[1] and e.time_range[1] >= window[0]
        )
        temporal = 0.10 * (inside / len(supporting))

    # direct causation signal: active fault or commit-in-window findings
    findings = state.get("correlation_findings") or []
    direct = 0.0
    for f in findings:
        f = _as_model(f, CorrelationFinding)
        if f.strength == "strong":
            direct = 0.05
            break

    score = (
        0.15 * min(len(sources), 4)
        + 0.10 * hyp_strength
        + temporal
        + direct
        - 0.15 * min(len(contradicting_ids), 3)
        - 0.10 * min(missing_critical, 3)
    )
    return round(max(0.0, min(MAX_CONFIDENCE, score)), 3)


def _observed_symptoms(state: InvestigationState) -> list[str]:
    symptoms = []
    for f in state.get("correlation_findings") or []:
        f = _as_model(f, CorrelationFinding)
        symptoms.append(f.description)
    errors = state.get("investigation_errors") or []
    if errors:
        symptoms.append(f"{len(errors)} tool/investigation error(s) encountered")
    return symptoms


def _missing_evidence(state: InvestigationState) -> list[str]:
    missing = []
    evidence = state.get("collected_evidence") or []
    sources = {e.source for e in evidence}
    for source, label in (("prometheus", "metrics"), ("loki", "logs"),
                          ("shoppulse", "application health"), ("github", "deployment data")):
        if source not in sources:
            missing.append(f"no {label} evidence collected")
    errors = state.get("investigation_errors") or []
    if errors:
        missing.append(f"{len(errors)} collection error(s): " + "; ".join(errors[:3]))
    return missing


async def finalize(state: InvestigationState) -> dict[str, Any]:
    """Assemble and validate the RootCauseReport."""
    evidence = state.get("collected_evidence") or []
    valid_ids = {e.id for e in evidence}

    # timeline (tolerate dicts or models)
    timeline = [
        _as_model(p, TimelinePoint)
        for p in (state.get("evidence_timeline") or [])
    ]

    # hypotheses -> supporting/contradicting evidence ids (validated)
    hypotheses = [
        _as_model(h, Hypothesis) for h in (state.get("investigation_hypotheses") or [])
    ]
    supporting_ids: list[str] = []
    contradicting_ids: list[str] = []
    for h in hypotheses:
        supporting_ids.extend(i for i in h.supporting if i in valid_ids)
        contradicting_ids.extend(i for i in h.contradicting if i in valid_ids)

    # dedupe preserving order
    supporting_ids = list(dict.fromkeys(supporting_ids))
    contradicting_ids = list(dict.fromkeys(contradicting_ids))

    probable = state.get("probable_root_cause") or "Undetermined - insufficient evidence."
    undetermined = probable.lower().startswith("undetermined")

    missing = _missing_evidence(state)
    missing_critical = sum(1 for m in missing if "no " in m)

    confidence = compute_confidence(state, supporting_ids, contradicting_ids, missing_critical)
    if undetermined:
        confidence = min(confidence, 0.3)

    detected = state.get("detected_at") or time.time()
    duration = round(time.time() - detected, 2)

    report = RootCauseReport(
        incident_summary=(
            f"Investigation of '{state.get('incident_description', '')[:120]}' "
            f"(type={state.get('incident_type')}, severity={state.get('severity')})"
        ),
        severity=state.get("severity") or "medium",
        affected_services=state.get("affected_services") or [],
        timeline=timeline,
        observed_symptoms=_observed_symptoms(state),
        probable_root_cause=probable,
        supporting_evidence=supporting_ids[:20],
        contradictory_evidence=contradicting_ids[:20],
        confidence=confidence,
        recommended_next_steps=state.get("recommendations") or [],
        missing_evidence=missing,
        investigation_duration_seconds=duration,
    )

    status = "completed" if evidence or state.get("investigation_errors") else "failed"
    summary = (
        f"Investigation {state.get('incident_id')} finished: "
        f"{len(evidence)} evidence items, {len(hypotheses)} hypotheses, "
        f"confidence={confidence}, root_cause={'determined' if not undetermined else 'undetermined'}."
    )

    return {
        "root_cause_report": report,
        "confidence": confidence,
        "investigation_summary": summary,
        "status": status,  # type: ignore[typeddict-item]
    }
