"""Schemas for the investigation REST API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

# "auto" lets the agent classify from evidence; the other values are
# operator hints that bias hypothesis selection (still evidence-verified).
IncidentType = Literal[
    "auto", "api_failure", "api_5xx", "latency", "db_issue",
    "payment_failure", "deployment_regression", "container_failure",
    "job_failure", "unknown",
]

Severity = Literal["low", "medium", "high", "critical"]

MIN_WINDOW_MINUTES = 5
MAX_WINDOW_MINUTES = 24 * 60  # 24h
DEFAULT_WINDOW_MINUTES = 60


class InvestigationRequest(BaseModel):
    """Incident payload submitted by an operator/client."""

    incident_type: IncidentType = "auto"
    incident_description: str = Field(min_length=3, max_length=2000)
    severity: Severity | None = None
    affected_services: list[str] = Field(default_factory=list, max_length=10)
    investigation_window_minutes: int = Field(
        default=DEFAULT_WINDOW_MINUTES,
        ge=MIN_WINDOW_MINUTES,
        le=MAX_WINDOW_MINUTES,
    )
    project_id: str | None = Field(default=None, max_length=64)

    @field_validator("incident_description")
    @classmethod
    def _strip_description(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("incident_description must be at least 3 characters")
        return v

    @field_validator("affected_services")
    @classmethod
    def _clean_services(cls, v: list[str]) -> list[str]:
        return [s.strip() for s in v if s and s.strip()][:10]


class InvestigationResponse(BaseModel):
    """Structured investigation result."""

    incident_id: str
    incident_type: str
    severity: str
    investigation_status: str
    affected_services: list[str] = Field(default_factory=list)
    evidence_count: int = 0
    tool_call_count: int = 0
    investigation_iterations: int = 0
    probable_root_cause: str = ""
    confidence: float = 0.0
    supporting_evidence: list[str] = Field(default_factory=list)
    contradictory_evidence: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    investigation_timeline: list[dict] = Field(default_factory=list)
    investigation_errors: list[str] = Field(default_factory=list)
    investigation_summary: str = ""
    execution_duration_seconds: float = 0.0
    persisted: bool = True


class InvestigationAcceptedResponse(BaseModel):
    """202 response - investigation queued for background execution."""

    investigation_id: str
    status: str = "queued"
    created_at: float | None = None


class InvestigationStatusResponse(BaseModel):
    """Lightweight job status for polling."""

    investigation_id: str
    status: str
    project_id: str | None = None
    created_at: float | None = None
    started_at: float | None = None
    completed_at: float | None = None
    duration_seconds: float | None = None
    error: str | None = None


class InvestigationErrorResponse(BaseModel):
    """Structured error envelope for investigation failures."""

    error: dict[str, str]


class InvestigationHealthResponse(BaseModel):
    """Health of the investigation engine and its MCP dependency."""

    engine: str
    status: str
    mcp_reachable: bool
    mcp_tools_available: int = 0
    detail: str | None = None


class InvestigationListItem(BaseModel):
    """Summary row for investigation history."""

    id: str
    incident_type: str
    incident_description: str
    severity: str
    status: str
    mode: str
    project_id: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    created_at: float
    duration_seconds: float | None = None
    confidence: float | None = None
    probable_root_cause: str = ""


class InvestigationListResponse(BaseModel):
    items: list[InvestigationListItem]
    total: int
    limit: int
    offset: int


class InvestigationDetailResponse(BaseModel):
    """Full stored investigation incl. report and evidence."""

    id: str
    incident_type: str
    incident_description: str
    severity: str
    status: str
    mode: str
    project_id: str | None = None
    llm_provider: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    started_at: float
    completed_at: float | None = None
    duration_seconds: float | None = None
    created_at: float
    tool_call_count: int = 0
    iterations: int = 0
    llm_assisted_stages: list[str] = Field(default_factory=list)
    investigation_errors: list[str] = Field(default_factory=list)
    report: dict | None = None
    evidence: list[dict] = Field(default_factory=list)
