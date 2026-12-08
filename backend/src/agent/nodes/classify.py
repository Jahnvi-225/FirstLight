"""classify_incident node - deterministic incident typing + hypothesis seeds."""

from __future__ import annotations

from typing import Any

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
    """Classify incident type/severity deterministically and seed hypotheses."""
    incident_type = _classify_type(state)
    severity = _classify_severity(state)
    services = _SERVICES_BY_TYPE.get(incident_type, [])

    hypotheses = [
        Hypothesis(description=d)
        for d in _HYPOTHESES_BY_TYPE.get(incident_type, _HYPOTHESES_BY_TYPE["unknown"])
    ]

    return {
        "incident_type": incident_type,
        "severity": severity,  # type: ignore[typeddict-item]
        "affected_services": services,
        "investigation_hypotheses": hypotheses,
    }
