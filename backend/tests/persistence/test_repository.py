"""Repository tests against an isolated SQLite database."""

import pytest
import pytest_asyncio

from src.persistence.db import dispose_db, init_db, override_engine_for_tests
from src.persistence.models import Base
from src.persistence.repository import InvestigationRepository, get_repository


@pytest_asyncio.fixture
async def repo(tmp_path):
    """Fresh isolated SQLite DB per test."""
    db_file = tmp_path / "test_persist.db"
    override_engine_for_tests(f"sqlite+aiosqlite:///{db_file}")
    await init_db()
    yield get_repository()
    await dispose_db()


def fake_result(**over):
    base = {
        "incident_id": "inv_test1",
        "incident_type": "api_failure",
        "severity": "high",
        "status": "completed",
        "tool_calls": 14,
        "iterations": 2,
        "report": {
            "affected_services": ["api"],
            "probable_root_cause": "active fault injection on API routes",
            "confidence": 0.7,
            "supporting_evidence": ["ev_1", "ev_2"],
            "contradictory_evidence": [],
            "recommended_next_steps": ["check fault catalog"],
            "timeline": [{"timestamp": 1.0, "source": "prometheus", "description": "x", "evidence_id": "ev_1"}],
            "observed_symptoms": ["500s"],
            "missing_evidence": [],
            "investigation_duration_seconds": 5.2,
        },
        "summary": "Investigation finished",
        "errors": [],
        "llm_assisted_stages": ["classify"],
        "evidence": [
            {"id": "ev_1", "source": "prometheus", "tool": "prometheus_query",
             "query": "up", "timestamp": 1.0, "time_range": None,
             "summary": "targets up", "data": {"result": []}, "truncated": False, "error": None},
            {"id": "ev_2", "source": "loki", "tool": "loki_query",
             "query": "{container=\"api\"}", "timestamp": 2.0, "time_range": None,
             "summary": "error logs", "data": {"entries": [{"line": "err"}]},
             "truncated": False, "error": None},
        ],
    }
    base.update(over)
    return base


async def make_investigation(repo, **kw):
    args = dict(
        incident_id=kw.pop("incident_id", "inv_test1"),
        incident_type=kw.pop("incident_type", "api_failure"),
        description=kw.pop("description", "API returning 500s"),
        severity=kw.pop("severity", "high"),
        affected_services=kw.pop("affected_services", ["api"]),
    )
    args.update(kw)
    return await repo.create_investigation(**args)


# ---------------------------------------------------------------------------
# Create / status / save
# ---------------------------------------------------------------------------
async def test_create_investigation(repo):
    rec = await make_investigation(repo)
    assert rec.id == "inv_test1"
    assert rec.status == "queued"  # new default: queued for background worker
    assert rec.incident_type == "api_failure"


async def test_update_status(repo):
    await make_investigation(repo)
    await repo.update_status("inv_test1", "failed", ["MCP unavailable"])
    data = await repo.get_investigation("inv_test1")
    assert data["status"] == "failed"
    assert "MCP unavailable" in data["investigation_errors"]
    assert data["completed_at"] is not None


async def test_save_completed_persists_everything(repo):
    await make_investigation(repo)
    await repo.save_completed_investigation("inv_test1", fake_result())
    data = await repo.get_investigation("inv_test1")
    assert data["status"] == "completed"
    assert data["duration_seconds"] is not None
    assert data["tool_call_count"] == 14
    assert data["iterations"] == 2
    assert data["llm_assisted_stages"] == ["classify"]
    rep = data["report"]
    assert rep["probable_root_cause"].startswith("active fault")
    assert rep["confidence"] == 0.7
    assert rep["supporting_evidence"] == ["ev_1", "ev_2"]
    assert rep["recommendations"] == ["check fault catalog"]
    assert len(data["evidence"]) == 2
    assert data["evidence"][0]["id"] == "ev_1"
    assert data["evidence"][1]["source"] == "loki"


async def test_save_is_idempotent_no_duplicate_evidence(repo):
    await make_investigation(repo)
    await repo.save_completed_investigation("inv_test1", fake_result())
    await repo.save_completed_investigation("inv_test1", fake_result())
    data = await repo.get_investigation("inv_test1")
    assert len(data["evidence"]) == 2  # not 4
    assert len(data["report"]["supporting_evidence"]) == 2


async def test_failed_investigation_persisted(repo):
    """Engine failure -> record stays with failed status + diagnostics."""
    await make_investigation(repo)
    await repo.update_status("inv_test1", "failed", ["INVESTIGATION_TIMEOUT"])
    data = await repo.get_investigation("inv_test1")
    assert data["status"] == "failed"
    assert data["report"] is None
    assert data["investigation_errors"] == ["INVESTIGATION_TIMEOUT"]


async def test_duplicate_id_rejected(repo):
    await make_investigation(repo)
    with pytest.raises(Exception):
        await make_investigation(repo)  # same PK -> integrity error, rollback
    # original still intact
    data = await repo.get_investigation("inv_test1")
    assert data is not None


async def test_evidence_payload_capped(repo):
    big = {"blob": "x" * 100000}
    await make_investigation(repo)
    await repo.save_completed_investigation("inv_test1", fake_result(evidence=[
        {"id": "ev_big", "source": "prometheus", "tool": "t", "query": "{}",
         "timestamp": 1.0, "summary": "big", "data": big},
    ]))
    data = await repo.get_investigation("inv_test1")
    assert data["evidence"][0]["truncated"] is True


# ---------------------------------------------------------------------------
# Retrieval / listing / filters
# ---------------------------------------------------------------------------
async def test_get_nonexistent(repo):
    assert await repo.get_investigation("inv_nope") is None


async def test_list_pagination_and_order(repo):
    for i in range(5):
        await make_investigation(repo, incident_id=f"inv_{i}")
    page1 = await repo.list_investigations(limit=2, offset=0)
    page2 = await repo.list_investigations(limit=2, offset=2)
    assert page1["total"] == 5 and len(page1["items"]) == 2
    assert page2["items"][0]["id"] != page1["items"][0]["id"]


async def test_list_filters(repo):
    await make_investigation(repo, incident_id="inv_a", incident_type="api_failure")
    await make_investigation(repo, incident_id="inv_b", incident_type="db_issue")
    await repo.update_status("inv_b", "completed")
    by_type = await repo.list_investigations(incident_type="db_issue")
    assert by_type["total"] == 1 and by_type["items"][0]["id"] == "inv_b"
    by_status = await repo.list_investigations(status="completed")
    assert by_status["total"] == 1
    by_since = await repo.list_investigations(since=0)
    assert by_since["total"] == 2
    by_until = await repo.list_investigations(until=1.0)  # epoch+1s -> nothing
    assert by_until["total"] == 0


async def test_list_includes_report_summary(repo):
    await make_investigation(repo)
    await repo.save_completed_investigation("inv_test1", fake_result())
    items = await repo.list_investigations()
    assert items["items"][0]["confidence"] == 0.7
    assert "fault injection" in items["items"][0]["probable_root_cause"]


# ---------------------------------------------------------------------------
# Transaction safety
# ---------------------------------------------------------------------------
async def test_rollback_on_error(repo):
    """A failure mid-save must not leave partial report/evidence."""
    await make_investigation(repo)
    bad = fake_result()
    bad["report"]["timeline"] = [{"ts": object()}]  # unserializable -> flush fails
    with pytest.raises(Exception):
        await repo.save_completed_investigation("inv_test1", bad)
    data = await repo.get_investigation("inv_test1")
    # record untouched by the failed save, no partial report
    assert data["status"] == "queued"
    assert data["report"] is None
    assert data["evidence"] == []
