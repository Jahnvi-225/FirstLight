"""generate_root_cause node - draft probable root cause from supported hypotheses."""

from __future__ import annotations

from typing import Any

from src.agent.llm.assist import (
    filter_evidence_ids,
    generate_or_none,
    llm_provider,
    valid_evidence_ids,
)
from src.agent.llm.prompts import root_cause_prompt
from src.agent.llm.schemas import RootCauseAnalysis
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

    deterministic_text = (
        f"Probable root cause ({incident_type}): {best.description}. "
        f"Based on {evidence_count} evidence items; hypothesis status=supported "
        f"with {len(best.supporting)} cited evidence references. "
        f"Incident context: {description[:200]}"
    )

    # LLM-assisted explanation - only with valid evidence citations
    provider = llm_provider()
    if provider is not None:
        system, user = root_cause_prompt(state)
        analysis = await generate_or_none(
            provider, system=system, user=user,
            schema=RootCauseAnalysis, stage="root_cause",
        )
        if analysis is not None:
            valid_sup = filter_evidence_ids(state, analysis.supporting_evidence_ids)
            valid_con = filter_evidence_ids(state, analysis.contradictory_evidence_ids)
            if analysis.evidence_sufficient and valid_sup:
                # merge validated citations into the winning hypothesis so
                # finalize picks them up as report evidence references
                best.supporting = list(dict.fromkeys([*best.supporting, *valid_sup]))[:20]
                best.contradicting = list(dict.fromkeys([*best.contradicting, *valid_con]))[:20]
                alt = ""
                if analysis.alternative_explanations:
                    alt = " Alternative explanations: " + "; ".join(
                        a[:120] for a in analysis.alternative_explanations[:3]
                    )
                return {
                    "probable_root_cause": (
                        f"{analysis.probable_root_cause.strip()} "
                        f"(evidence: {', '.join(valid_sup[:5])}){alt}"
                    ),
                    "investigation_hypotheses": [
                        h.model_dump() if hasattr(h, "model_dump") else h
                        for h in (state.get("investigation_hypotheses") or [])
                    ],
                    "llm_assisted_stages": [
                        *(state.get("llm_assisted_stages") or []), "root_cause"
                    ],
                }
            # insufficient/invalid citations -> deterministic text stands

    return {"probable_root_cause": deterministic_text}
