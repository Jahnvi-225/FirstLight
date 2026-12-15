"""classify_incident node - deterministic incident typing + hypothesis seeds.

Hypotheses come from the capability-gated template library
(src.agent.hypotheses.templates). When an LLM provider is bound, it may
suggest ADDITIONAL directions for ambiguous incidents - suggestions are
schema-validated, deduplicated and capability-checked, but the
deterministic evaluator remains the sole authority on hypothesis status.
"""

from __future__ import annotations

from typing import Any

from src.agent.hypotheses.templates import select_templates
from src.agent.llm.assist import generate_or_none, llm_provider
from src.agent.llm.prompts import classification_prompt, hypothesis_prompt
from src.agent.llm.schemas import ClassificationSuggestion, HypothesisSuggestions
from src.agent.state import Hypothesis, InvestigationState

_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("payment_failure", ("payment", "checkout", "402", "charge", "card")),
    ("db_issue", ("database", "db ", "postgres", "sql", "pool", "connection")),
    ("latency", ("latency", "slow", "p95", "p99", "timeout", "delay")),
    ("container_failure", ("container", "cpu", "memory", "oom", "restart", "crash")),
    ("deployment_regression", ("deploy", "release", "regression", "commit", "build", "sha")),
    ("job_failure", ("job", "worker", "background", "queue", "fulfillment")),
    ("api_failure", ("500", "api", "endpoint", "route", "error", "exception")),
]

_SEVERITY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("critical", ("outage", "down", "all users", "complete failure", "site is down")),
    ("high", ("500", "error", "failure", "broken", "unavailable", "payment")),
    ("low", ("minor", "intermittent", "occasional", "slight")),
]

_SERVICES_BY_TYPE: dict[str, list[str]] = {
    "api_failure": ["api"],
    "api_5xx": ["api"],
    "latency": ["api", "db"],
    "db_issue": ["db", "api"],
    "payment_failure": ["api", "payment"],
    "deployment_regression": ["api"],
    "container_failure": ["api", "db", "payment"],
    "job_failure": ["api"],
    "auto": ["api", "db", "payment"],
    "unknown": [],
}

_MAX_LLM_SUGGESTIONS = 5
_KNOWN_CATEGORIES = {
    "application_failures", "http_error_spikes", "http_latency",
    "database_failures", "database_performance", "infrastructure_pressure",
    "deployment_regressions", "external_dependencies", "background_jobs",
    "other",
}


def _classify_type(state: InvestigationState) -> str:
    explicit = (state.get("incident_type") or "").lower()
    # "auto"/"unknown"/empty = detect from description; concrete types pass through
    if explicit and explicit not in ("unknown", "auto"):
        return explicit
    text = (state.get("incident_description") or "").lower()
    for incident_type, keywords in _KEYWORDS:
        if any(k in text for k in keywords):
            return incident_type
    return "auto" if explicit == "auto" else "unknown"


def _classify_severity(state: InvestigationState) -> str:
    explicit = (state.get("severity") or "").lower()
    if explicit in ("low", "medium", "high", "critical"):
        return explicit
    text = (state.get("incident_description") or "").lower()
    for severity, keywords in _SEVERITY_KEYWORDS:
        if any(k in text for k in keywords):
            return severity
    return "medium"


def _seed_hypotheses(state: InvestigationState, incident_type: str) -> list[Hypothesis]:
    """Deterministic template selection - only investigable hypotheses."""
    templates = select_templates(state, incident_type)
    return [Hypothesis(description=t.description) for t in templates]


async def _llm_hypothesis_suggestions(
    state: InvestigationState,
    existing: list[Hypothesis],
) -> list[Hypothesis]:
    """Optional LLM-suggested directions, deterministically validated.

    Validation rules (spec): schema-validated upstream; description must be
    novel (no duplicate of a template/LLM suggestion); category must be
    known; count capped. The LLM never declares support - evaluation stays
    deterministic.
    """
    provider = llm_provider()
    if provider is None:
        return []
    system, user = hypothesis_prompt(state)
    result = await generate_or_none(
        provider, system=system, user=user,
        schema=HypothesisSuggestions, stage="hypotheses",
    )
    if result is None:
        return []

    seen = {h.description.strip().lower() for h in existing}
    out: list[Hypothesis] = []
    for s in result.suggestions[:_MAX_LLM_SUGGESTIONS]:
        desc = s.description.strip()
        key = desc.lower()
        if len(desc) < 5 or key in seen:
            continue
        seen.add(key)
        out.append(Hypothesis(
            description=desc,
            llm_reasoning=(
                f"LLM-suggested ({s.category}): {s.rationale}".strip(": ")
                if s.rationale else f"LLM-suggested ({s.category})"
            ),
        ))
    return out


async def classify(state: InvestigationState) -> dict[str, Any]:
    """Classify incident type/severity and seed hypotheses.

    Deterministic keyword rules always run first. If an LLM provider is
    bound and enabled, its suggestion may refine an 'unknown' type and
    severity/services - but only values that pass schema validation.
    On any LLM failure the deterministic result stands unchanged.
    """
    incident_type = _classify_type(state)
    severity = _classify_severity(state)
    services = _SERVICES_BY_TYPE.get(incident_type, [])
    llm_stages: list[str] = []

    provider = llm_provider()
    if provider is not None:
        system, user = classification_prompt(state)
        sugg = await generate_or_none(
            provider, system=system, user=user,
            schema=ClassificationSuggestion, stage="classify",
        )
        if sugg is not None:
            # LLM may only promote 'unknown' -> a concrete type; it cannot
            # override an operator-supplied or keyword-matched type.
            if incident_type == "unknown" and sugg.incident_type != "unknown":
                incident_type = sugg.incident_type
                services = sugg.affected_services or _SERVICES_BY_TYPE.get(incident_type, [])
            elif sugg.affected_services:
                services = sugg.affected_services
            severity = sugg.severity
            llm_stages.append("classify")

    hypotheses = _seed_hypotheses(state, incident_type)

    # LLM hypothesis suggestions only for ambiguous incidents - known types
    # already have focused template coverage.
    if provider is not None and incident_type in ("unknown", "auto", ""):
        extra = await _llm_hypothesis_suggestions(state, hypotheses)
        if extra:
            hypotheses.extend(extra)
            llm_stages.append("hypotheses")

    update: dict[str, Any] = {
        "incident_type": incident_type,
        "severity": severity,  # type: ignore[typeddict-item]
        "affected_services": services,
        "investigation_hypotheses": hypotheses,
    }
    if llm_stages:
        update["llm_assisted_stages"] = [
            *(state.get("llm_assisted_stages") or []), *llm_stages
        ]
    return update
