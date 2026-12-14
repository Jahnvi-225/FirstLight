"""Investigation state and evidence models.

Design follows docs/agent_architecture.md:
- InvestigationState is a TypedDict (LangGraph merges partial updates).
- EvidenceItem/Hypothesis/TimelinePoint/CorrelationFinding/RootCauseReport
  are Pydantic value objects stored inside the state.
- `collected_evidence` is the canonical store; typed buckets hold IDs only.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

EvidenceSource = Literal["prometheus", "loki", "shoppulse", "app", "github"]
IncidentStatus = Literal["pending", "investigating", "completed", "failed"]
Severity = Literal["low", "medium", "high", "critical"]


class EvidenceItem(BaseModel):
    """One observed fact collected via an MCP tool call."""

    id: str = Field(default_factory=lambda: f"ev_{uuid.uuid4().hex[:12]}")
    source: EvidenceSource
    tool: str                       # MCP tool name actually invoked
    query: str                      # exact arguments (JSON) - auditability
    timestamp: float = Field(default_factory=time.time)
    time_range: tuple[float, float] | None = None
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    truncated: bool = False
    error: str | None = None
    # Standard evidence model (additive - older items default sanely)
    evidence_type: Literal[
        "metric", "log", "health", "change", "deployment", "state", "other"
    ] = "other"
    capability: str | None = None        # metric capability, e.g. http_request_latency
    service: str | None = None
    observation: dict[str, Any] | None = None   # normalized value/unit/status
    collection_status: Literal["success", "empty", "error"] = "success"
    project_id: str | None = None


class Hypothesis(BaseModel):
    """An interpretation under test - NOT a fact."""

    id: str = Field(default_factory=lambda: f"h_{uuid.uuid4().hex[:8]}")
    description: str
    supporting: list[str] = Field(default_factory=list)      # evidence ids
    contradicting: list[str] = Field(default_factory=list)
    status: Literal["open", "supported", "refuted", "inconclusive"] = "open"
    confidence_contribution: float = 0.0
    llm_reasoning: str | None = None


class TimelinePoint(BaseModel):
    timestamp: float
    source: str
    description: str
    evidence_id: str


class CorrelationFinding(BaseModel):
    description: str
    evidence_ids: list[str] = Field(default_factory=list)
    strength: Literal["weak", "moderate", "strong"] = "weak"
    note: str = ""                   # e.g. "correlation, not causation"


class RootCauseReport(BaseModel):
    """Final structured investigation output."""

    incident_summary: str
    severity: str
    affected_services: list[str] = Field(default_factory=list)
    timeline: list[TimelinePoint] = Field(default_factory=list)
    observed_symptoms: list[str] = Field(default_factory=list)
    probable_root_cause: str
    supporting_evidence: list[str] = Field(default_factory=list)
    contradictory_evidence: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    recommended_next_steps: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    investigation_duration_seconds: float = 0.0


class InvestigationState(TypedDict, total=False):
    """LangGraph state for one investigation run."""

    # identity
    incident_id: str
    incident_type: str
    incident_description: str
    severity: Severity
    status: IncidentStatus
    detected_at: float
    investigation_window: tuple[float, float]

    # project scoping (None/absent = legacy env-configured ShopPulse target)
    project_id: str | None
    project_profile: str  # "generic" | "shoppulse"
    project_integrations: dict[str, bool]  # which sources are configured
    # Resolved project context (identity, architecture, metric mappings,
    # log schema, investigation config). None = legacy env target.
    project_context: dict[str, Any] | None

    # planning
    affected_services: list[str]
    investigation_hypotheses: list[Hypothesis]
    selected_tools: list[str]

    # evidence - canonical store + ID-only buckets
    collected_evidence: list[EvidenceItem]
    metric_evidence: list[str]
    log_evidence: list[str]
    application_evidence: list[str]
    deployment_evidence: list[str]
    evidence_timeline: list[TimelinePoint]

    # reasoning
    correlation_findings: list[CorrelationFinding]
    probable_root_cause: str | None
    confidence: float

    # output
    recommendations: list[str]
    investigation_errors: list[str]
    investigation_summary: str
    root_cause_report: RootCauseReport | None
    tool_call_count: int
    iteration: int
    llm_assisted_stages: list[str]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
BUCKET_BY_SOURCE: dict[str, str] = {
    "prometheus": "metric_evidence",
    "loki": "log_evidence",
    "shoppulse": "application_evidence",
    "app": "application_evidence",
    "github": "deployment_evidence",
}


def append_evidence(
    state: InvestigationState,
    *,
    source: EvidenceSource,
    tool: str,
    arguments: dict[str, Any],
    summary: str,
    data: dict[str, Any] | None = None,
    error: str | None = None,
    truncated: bool = False,
) -> tuple[InvestigationState, EvidenceItem]:
    """Append an EvidenceItem to the canonical store and its ID to the bucket.

    Returns (partial_state_update, item). The caller merges the update.
    """
    import json

    window = state.get("investigation_window")
    item = EvidenceItem(
        source=source,
        tool=tool,
        query=json.dumps(arguments, sort_keys=True, default=str),
        time_range=window,
        summary=summary,
        data=data or {},
        error=error,
        truncated=truncated,
    )
    bucket = BUCKET_BY_SOURCE[source]
    update: dict[str, Any] = {
        "collected_evidence": [*(state.get("collected_evidence") or []), item],
        bucket: [*(state.get(bucket) or []), item.id],
    }
    return update, item  # type: ignore[return-value]
