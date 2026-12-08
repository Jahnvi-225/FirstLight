"""generate_recommendations node - advisory, human-reviewed next steps."""

from __future__ import annotations

from typing import Any

from src.agent.llm.assist import (
    filter_evidence_ids,
    generate_or_none,
    llm_provider,
)
from src.agent.llm.prompts import recommendations_prompt
from src.agent.llm.schemas import RecommendationResult
from src.agent.state import InvestigationState

_BASE_RECOMMENDATIONS = [
    "Review the evidence timeline and supporting metrics/logs before acting.",
    "If a fault was injected for testing, reset it via the ShopPulse fault API (operator action).",
    "Re-run this investigation after remediation to confirm resolution.",
]

_BY_TYPE: dict[str, list[str]] = {
    "api_failure": [
        "Check shoppulse_fault_catalog for active fault injections and reset if this was a test.",
        "Inspect API error logs around the incident window for exception details.",
        "Verify downstream dependencies (database, payment service) health.",
    ],
    "api_5xx": [
        "Correlate 5xx responses with recent deployments via github_get_commits.",
        "Check for active fault injections targeting API routes.",
        "Review unhandled exception patterns in API logs.",
    ],
    "latency": [
        "Check database query duration and pool-waiting metrics for saturation.",
        "Look for apiLatency fault injection in the fault catalog.",
        "Profile slow endpoints; consider query/index review (human task).",
    ],
    "db_issue": [
        "Verify postgres container health and connectivity from the API.",
        "Check pg_stat / slow-query evidence and connection pool metrics.",
        "Restart or failover the database only via approved operator runbooks.",
    ],
    "payment_failure": [
        "Check payment-service logs and shoppulse_payment_* metrics.",
        "Verify paymentFailure fault state; reset if injected for testing.",
        "Validate order payload/amount handling in recent commits.",
    ],
    "deployment_regression": [
        "Diff the commits inside the incident window against the deployed git_sha.",
        "Consider rollback via the normal release process (human decision).",
        "Add regression coverage for the changed code paths.",
    ],
    "container_failure": [
        "Check container_cpu/memory metrics and 'up' status per service.",
        "Review container logs for OOM kills or startup crashes.",
        "Adjust resource limits via infrastructure change process (not automated).",
    ],
    "job_failure": [
        "Inspect shoppulse_job_* metrics and job logs for failure reasons.",
        "Check for jobDelay fault injection; reset if this was a test.",
        "Review retry configuration and downstream dependencies of the job.",
    ],
    "unknown": [
        "Start with health endpoints and fault catalog, then widen the log/metric window.",
        "Correlate the incident time with deployments and active faults.",
    ],
}


async def generate_recommendations(state: InvestigationState) -> dict[str, Any]:
    """Produce prioritized advisory recommendations. Never executed.

    LLM-assisted when available: items are validated (evidence IDs filtered
    against the canonical store) and formatted with priority + rationale.
    Falls back to the deterministic list on any failure.
    """
    incident_type = (state.get("incident_type") or "unknown").lower()
    specific = _BY_TYPE.get(incident_type, _BY_TYPE["unknown"])
    deterministic = [*specific, *_BASE_RECOMMENDATIONS]

    provider = llm_provider()
    if provider is not None:
        system, user = recommendations_prompt(state)
        result = await generate_or_none(
            provider, system=system, user=user,
            schema=RecommendationResult, stage="recommendations",
        )
        if result is not None and result.recommendations:
            lines = []
            for item in sorted(result.recommendations,
                               key=lambda r: {"high": 0, "medium": 1, "low": 2}[r.priority]):
                valid = filter_evidence_ids(state, item.evidence_ids)
                cite = f" [evidence: {', '.join(valid[:3])}]" if valid else ""
                rationale = f" - {item.rationale}" if item.rationale else ""
                lines.append(f"[{item.priority.upper()}] {item.action}{rationale}{cite}")
            if lines:
                return {
                    "recommendations": lines,
                    "llm_assisted_stages": [
                        *(state.get("llm_assisted_stages") or []), "recommendations"
                    ],
                }

    return {"recommendations": deterministic}
