"""Tests for investigation state and evidence models."""

import pytest
from pydantic import ValidationError

from src.agent.state import (
    BUCKET_BY_SOURCE,
    CorrelationFinding,
    EvidenceItem,
    Hypothesis,
    InvestigationState,
    RootCauseReport,
    TimelinePoint,
    append_evidence,
)


def test_evidence_item_defaults():
    item = EvidenceItem(source="prometheus", tool="prometheus_query", query="{}")
    assert item.id.startswith("ev_")
    assert item.error is None
    assert item.truncated is False


def test_evidence_item_requires_core_fields():
    with pytest.raises(ValidationError):
        EvidenceItem(tool="x", query="{}")  # missing source
    with pytest.raises(ValidationError):
        EvidenceItem(source="not-a-source", tool="x", query="{}")


def test_hypothesis_defaults_open():
    h = Hypothesis(description="db pool saturation")
    assert h.status == "open"
    assert h.supporting == []


def test_root_cause_report_validation():
    report = RootCauseReport(
        incident_summary="API 500s",
        severity="high",
        probable_root_cause="fault injection",
        confidence=0.9,
        supporting_evidence=["ev_1"],
    )
    assert report.confidence == 0.9
    assert len(report.timeline) == 0


def test_timeline_point_and_correlation():
    tp = TimelinePoint(timestamp=1.0, source="prometheus", description="x", evidence_id="ev_1")
    cf = CorrelationFinding(description="metrics+logs align", evidence_ids=["ev_1"], strength="strong")
    assert tp.evidence_id == "ev_1"
    assert cf.strength == "strong"


def test_append_evidence_canonical_store_and_bucket():
    state: InvestigationState = {
        "incident_id": "inc_1",
        "collected_evidence": [],
        "metric_evidence": [],
        "log_evidence": [],
    }
    update, item = append_evidence(
        state,
        source="prometheus",
        tool="prometheus_query",
        arguments={"query": "up"},
        summary="up metrics",
        data={"status": "success"},
    )
    assert item.id in update["metric_evidence"]
    assert update["collected_evidence"][-1].id == item.id
    assert update["collected_evidence"][-1].query == '{"query": "up"}'


def test_append_evidence_buckets_by_source():
    for source, bucket in BUCKET_BY_SOURCE.items():
        state: InvestigationState = {"collected_evidence": []}
        update, item = append_evidence(
            state, source=source, tool="t", arguments={}, summary="s"
        )
        assert update[bucket] == [item.id]


def test_evidence_ids_unique():
    state: InvestigationState = {"collected_evidence": []}
    _, i1 = append_evidence(state, source="loki", tool="t", arguments={}, summary="a")
    _, i2 = append_evidence(state, source="loki", tool="t", arguments={}, summary="b")
    assert i1.id != i2.id


def test_state_is_serializable():
    """State + evidence must survive JSON round-trip for checkpointing."""
    import json

    state: InvestigationState = {
        "incident_id": "inc_1",
        "incident_type": "api_failure",
        "severity": "high",
        "status": "investigating",
        "detected_at": 1700000000.0,
        "investigation_window": (1699999000.0, 1700000000.0),
        "tool_call_count": 3,
        "iteration": 1,
    }
    update, item = append_evidence(
        state, source="github", tool="github_get_commits", arguments={"limit": 5}, summary="commits"
    )
    merged = {**state, **{k: v for k, v in update.items()}}
    merged["collected_evidence"] = [item.model_dump()]
    merged["deployment_evidence"] = [item.id]
    round_tripped = json.loads(json.dumps(merged, default=str))
    assert round_tripped["incident_id"] == "inc_1"
    assert round_tripped["collected_evidence"][0]["id"] == item.id
