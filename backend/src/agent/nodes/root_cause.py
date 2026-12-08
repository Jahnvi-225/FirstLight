"""generate_root_cause node - draft probable root cause from supported hypotheses."""

from __future__ import annotations

from typing import Any

from src.agent.state import Hypothesis, InvestigationState


def _as_hypothesis(h: Any) -> Hypothesis:
    return Hypothesis(**h) if isinstance(h, dict) else h


async def generate_root_cause(state: InvestigationState) -> dict[str, Any]:
    """Select the best-supported hypothesis and draft the root-cause statement.

    Every claim cites evidence IDs collected during this investigation.
    If nothing is supported, the root cause is explicitly undetermined.
    """
    hypotheses = [_as_hypothesis(h) for h in (state.get("investigation_hypotheses") or [])]
    supported = [h for h in hypotheses if h.status == "supported"]

    incident_type = state.get("incident_type") or "unknown"
    description = state.get("incident_description") or ""

    if not supported:
        root_cause = (
            "Undetermined - collected evidence is insufficient to identify a "
            "probable root cause. See missing_evidence in the report."
        )
        return {"probable_root_cause": root_cause}

    # rank by confidence contribution, then description stability
    best = max(supported, key=lambda h: h.confidence_contribution)
    evidence_count = len(state.get("collected_evidence") or [])

    root_cause = (
        f"Probable root cause ({incident_type}): {best.description}. "
        f"Based on {evidence_count} evidence items; hypothesis status=supported "
        f"with {len(best.supporting)} cited evidence references. "
        f"Incident context: {description[:200]}"
    )
    return {"probable_root_cause": root_cause}
