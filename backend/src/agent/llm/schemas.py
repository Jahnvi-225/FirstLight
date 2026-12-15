"""Structured output schemas for LLM reasoning stages.

Every schema that references evidence MUST cite IDs from the canonical
collected_evidence store; nodes validate them before use.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

IncidentType = Literal[
    "api_failure", "api_5xx", "latency", "db_issue", "payment_failure",
    "deployment_regression", "container_failure", "job_failure", "unknown",
]
Severity = Literal["low", "medium", "high", "critical"]


class ClassificationSuggestion(BaseModel):
    incident_type: IncidentType = "unknown"
    severity: Severity = "medium"
    affected_services: list[str] = Field(default_factory=list, max_length=10)
    reasoning: str = ""


class HypothesisSuggestionItem(BaseModel):
    """One LLM-proposed investigation direction. Validated before use -
    the deterministic evaluator remains the sole authority on status."""
    description: str = Field(min_length=5, max_length=300)
    category: str = "other"
    rationale: str = ""


class HypothesisSuggestions(BaseModel):
    suggestions: list[HypothesisSuggestionItem] = Field(default_factory=list, max_length=8)


class HypothesisAssessment(BaseModel):
    hypothesis: str                       # must match a seeded hypothesis description
    verdict: Literal["supported", "refuted", "inconclusive"]
    reasoning: str = ""
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    contradicting_evidence_ids: list[str] = Field(default_factory=list, max_length=20)


class EvaluationResult(BaseModel):
    assessments: list[HypothesisAssessment] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list, max_length=10)
    overall_summary: str = ""


class RootCauseAnalysis(BaseModel):
    probable_root_cause: str
    alternative_explanations: list[str] = Field(default_factory=list, max_length=5)
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=30)
    contradictory_evidence_ids: list[str] = Field(default_factory=list, max_length=10)
    evidence_sufficient: bool = True


class RecommendationItem(BaseModel):
    action: str
    rationale: str = ""
    priority: Literal["high", "medium", "low"] = "medium"
    evidence_ids: list[str] = Field(default_factory=list, max_length=10)


class RecommendationResult(BaseModel):
    recommendations: list[RecommendationItem] = Field(default_factory=list, max_length=10)
