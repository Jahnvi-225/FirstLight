"""classify_incident node - deterministic incident typing + hypothesis seeds."""

from __future__ import annotations

from typing import Any

from src.agent.llm.assist import generate_or_none, llm_provider
from src.agent.llm.prompts import classification_prompt
from src.agent.llm.schemas import ClassificationSuggestion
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

_HYPOTHESES_BY_TYPE: dict[str, list[str]] = {
    "api_failure": [
        "active fault injection on API routes",
        "recent deployment regression",
        "downstream service failure",
    ],
    "api_5xx": [
        "active fault injection on API routes",
        "recent deployment regression",
        "unhandled application error",
    ],
    "latency": [
        "database query slowdown or connection pool saturation",
        "active apiLatency fault injection",
        "resource contention on api container",
    ],
    "db_issue": [
        "database unavailable or stopped",
        "slow queries or lock contention",
        "connection pool saturation",
    ],
    "payment_failure": [
        "payment service failure or unavailability",
        "active paymentFailure fault injection",
        "order payload or amount validation issue",
    ],
    "deployment_regression": [
        "recent commit introduced a regression",
        "build/version mismatch between deploy and repo",
        "configuration change in latest release",
    ],
    "container_failure": [
        "container stopped, crashed or unhealthy",
        "resource exhaustion (cpu/memory limits)",
        "image or startup failure",
    ],
    "job_failure": [
        "background job failures or exhausted retries",
        "job delay fault injection active",
        "downstream dependency failure affecting jobs",
    ],
    "unknown": [
        "infrastructure degradation",
        "recent deployment change",
        "active fault injection",
    ],
}

# "auto" seeds the union of every hypothesis - scoring decides which
# signals actually fired, so nothing is assumed up front.
_HYPOTHESES_BY_TYPE["auto"] = list(dict.fromkeys(
    d for hypotheses in _HYPOTHESES_BY_TYPE.values() for d in hypotheses
    if d not in {
        "infrastructure degradation",
        "recent deployment change",
        "active fault injection",
    }
))


def _classify_type(state: InvestigationState) -> str:
    explicit = (state.get("incident_type") or "").lower()
    if explicit and explicit != "unknown":
        return explicit
    text = (state.get("incident_description") or "").lower()
    for incident_type, keywords in _KEYWORDS:
        if any(k in text for k in keywords):
            return incident_type
    return "unknown"


def _classify_severity(state: InvestigationState) -> str:
    explicit = (state.get("severity") or "").lower()
    if explicit in ("low", "medium", "high", "critical"):
        return explicit
    text = (state.get("incident_description") or "").lower()
    for severity, keywords in _SEVERITY_KEYWORDS:
        if any(k in text for k in keywords):
            return severity
    return "medium"


async def classify(state: InvestigationState) -> dict[str, Any]:
    """Classify incident type/severity.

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

    hypotheses = [
        Hypothesis(description=d)
        for d in _HYPOTHESES_BY_TYPE.get(incident_type, _HYPOTHESES_BY_TYPE["unknown"])
    ]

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
