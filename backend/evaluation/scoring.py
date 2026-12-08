"""Scoring logic for investigation evaluation.

Per-category metrics - deliberately NO single aggregate score that could
hide failures in individual dimensions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Root-cause text -> category (matches hypothesis descriptions / LLM output)
_RC_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("fault_injection", re.compile(r"fault|inject", re.I)),
    ("deployment", re.compile(r"deploy|commit|regression|release|build", re.I)),
    ("database", re.compile(r"database|db |postgres|pool|query|sql", re.I)),
    ("payment", re.compile(r"payment|checkout|charge", re.I)),
    ("container", re.compile(r"container|cpu|memory|resource|oom|crash", re.I)),
    ("job", re.compile(r"job|worker|queue|background|retry", re.I)),
    ("performance", re.compile(r"latency|slow|delay|timeout|p95|p99|performance", re.I)),
    ("api_error", re.compile(r"api|endpoint|route|500|exception|unhandled", re.I)),
    ("infrastructure", re.compile(r"infrastructure|network|service unavailable|dependency", re.I)),
]


def classify_root_cause(text: str) -> str:
    """Map free-text root cause to a category. 'undetermined' wins if stated."""
    if not text:
        return "undetermined"
    if text.strip().lower().startswith("undetermined"):
        return "undetermined"
    for category, pattern in _RC_PATTERNS:
        if pattern.search(text):
            return category
    return "other"


@dataclass
class ScenarioScore:
    scenario_id: str
    mode: str
    completed: bool = False
    error: str | None = None

    # per-category metrics
    classification_correct: bool | None = None
    services_correct: bool | None = None
    evidence_sources_covered: bool | None = None
    root_cause_category_correct: bool | None = None
    abstention_correct: bool | None = None
    citation_validity: float | None = None      # 0..1 fraction of citations valid
    unsupported_claims: int = 0
    duration_seconds: float = 0.0
    tool_calls: int = 0
    iterations: int = 0
    evidence_count: int = 0

    # detail for debugging
    actual_incident_type: str | None = None
    actual_root_cause: str | None = None
    actual_root_cause_category: str | None = None
    missing_evidence: list[str] = field(default_factory=list)
    investigation_errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        checks = [
            self.completed,
            self.classification_correct,
            self.services_correct,
            self.evidence_sources_covered,
            self.root_cause_category_correct,
            self.abstention_correct,
        ]
        applicable = [c for c in checks if c is not None]
        return bool(applicable) and all(applicable)


def _report(result: dict[str, Any]) -> dict[str, Any]:
    r = result.get("report") or {}
    return r if isinstance(r, dict) else {}


def score_scenario(scenario: dict[str, Any], result: dict[str, Any] | None,
                   mode: str = "deterministic") -> ScenarioScore:
    """Score one investigation result against a scenario definition."""
    sc = ScenarioScore(scenario_id=scenario["id"], mode=mode)
    expected = scenario.get("expected", {})

    if result is None:
        sc.error = "no result returned"
        return sc

    report = _report(result)
    sc.completed = result.get("status") == "completed"
    sc.duration_seconds = report.get("investigation_duration_seconds") or 0.0
    sc.tool_calls = result.get("tool_calls") or 0
    sc.iterations = result.get("iterations") or 0
    sc.evidence_count = result.get("evidence_count") or 0
    sc.actual_incident_type = result.get("incident_type")
    sc.actual_root_cause = report.get("probable_root_cause")
    sc.actual_root_cause_category = classify_root_cause(sc.actual_root_cause or "")
    sc.missing_evidence = report.get("missing_evidence") or []
    sc.investigation_errors = result.get("errors") or []

    if not sc.completed:
        sc.error = "investigation did not complete"
        return sc

    # --- classification ---
    expected_types = expected.get("incident_type") or []
    if expected_types:
        sc.classification_correct = sc.actual_incident_type in expected_types

    # --- affected services ---
    expected_services = expected.get("affected_services_any") or []
    if expected_services:
        actual_services = set(report.get("affected_services") or [])
        sc.services_correct = bool(actual_services & set(expected_services))

    # --- evidence source coverage ---
    expected_sources = expected.get("evidence_sources") or []
    if expected_sources:
        actual_sources = set(result.get("evidence_sources") or [])
        sc.evidence_sources_covered = set(expected_sources) <= actual_sources

    # --- root cause category ---
    expected_rc = expected.get("root_cause_categories") or []
    if expected_rc:
        sc.root_cause_category_correct = sc.actual_root_cause_category in expected_rc

    # --- abstention ---
    expect_undetermined = bool(expected.get("expect_undetermined"))
    is_undetermined = (sc.actual_root_cause or "").strip().lower().startswith("undetermined")
    sc.abstention_correct = (is_undetermined == expect_undetermined)

    # --- citation validity ---
    valid_ids = set(result.get("evidence_ids") or [])
    cited = report.get("supporting_evidence") or []
    if cited:
        valid_citations = [c for c in cited if c in valid_ids]
        sc.citation_validity = len(valid_citations) / len(cited)
        sc.unsupported_claims = len(cited) - len(valid_citations)
    else:
        sc.citation_validity = 1.0 if not expect_undetermined else None
        sc.unsupported_claims = 0

    return sc


def aggregate(scores: list[ScenarioScore]) -> dict[str, Any]:
    """Per-category pass rates - no single hiding aggregate."""
    def rate(flag: str) -> dict[str, Any]:
        vals = [getattr(s, flag) for s in scores if getattr(s, flag) is not None]
        return {"passed": sum(1 for v in vals if v), "total": len(vals),
                "rate": round(sum(1 for v in vals if v) / len(vals), 3) if vals else None}

    return {
        "scenarios": len(scores),
        "completed": sum(1 for s in scores if s.completed),
        "classification": rate("classification_correct"),
        "services": rate("services_correct"),
        "evidence_sources": rate("evidence_sources_covered"),
        "root_cause_category": rate("root_cause_category_correct"),
        "abstention": rate("abstention_correct"),
        "citation_validity_mean": (
            round(sum(s.citation_validity for s in scores if s.citation_validity is not None)
                  / max(1, sum(1 for s in scores if s.citation_validity is not None)), 3)
        ),
        "unsupported_claims_total": sum(s.unsupported_claims for s in scores),
        "mean_duration_seconds": round(
            sum(s.duration_seconds for s in scores) / max(1, len(scores)), 2),
        "mean_tool_calls": round(
            sum(s.tool_calls for s in scores) / max(1, len(scores)), 1),
        "mean_iterations": round(
            sum(s.iterations for s in scores) / max(1, len(scores)), 2),
        "total_evidence": sum(s.evidence_count for s in scores),
    }
