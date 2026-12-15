"""initialize_investigation node - validate input, set defaults."""

from __future__ import annotations

import time
import uuid
from typing import Any

from src.agent.state import InvestigationState

VALID_TYPES = {
    "auto", "api_failure", "api_5xx", "latency", "db_issue", "payment_failure",
    "deployment_regression", "container_failure", "job_failure", "unknown",
}


async def initialize(state: InvestigationState) -> dict[str, Any]:
    """Validate the incident payload and initialize all state stores."""
    now = time.time()
    detected = state.get("detected_at") or now
    window = state.get("investigation_window")
    if not window or window[1] < window[0]:
        window = (detected - 3600, detected)

    incident_type = (state.get("incident_type") or "unknown").lower()
    if incident_type not in VALID_TYPES:
        incident_type = "unknown"

    errors = list(state.get("investigation_errors") or [])
    if not state.get("incident_description") and incident_type == "unknown":
        errors.append("no incident description supplied; investigating as unknown")

    return {
        "incident_id": state.get("incident_id") or f"inv_{uuid.uuid4().hex[:10]}",
        "incident_type": incident_type,
        "incident_description": state.get("incident_description") or "",
        "severity": state.get("severity") or "medium",
        "status": "investigating",
        "detected_at": detected,
        "investigation_window": window,
        "affected_services": state.get("affected_services") or [],
        "investigation_hypotheses": state.get("investigation_hypotheses") or [],
        "selected_tools": state.get("selected_tools") or [],
        "collected_evidence": state.get("collected_evidence") or [],
        "metric_evidence": state.get("metric_evidence") or [],
        "log_evidence": state.get("log_evidence") or [],
        "application_evidence": state.get("application_evidence") or [],
        "deployment_evidence": state.get("deployment_evidence") or [],
        "evidence_timeline": state.get("evidence_timeline") or [],
        "correlation_findings": state.get("correlation_findings") or [],
        "probable_root_cause": state.get("probable_root_cause"),
        "confidence": state.get("confidence") or 0.0,
        "recommendations": state.get("recommendations") or [],
        "investigation_errors": errors,
        "investigation_summary": state.get("investigation_summary") or "",
        "root_cause_report": state.get("root_cause_report"),
        "tool_call_count": state.get("tool_call_count") or 0,
        "iteration": 0,
    }
