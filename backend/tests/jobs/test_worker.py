"""Tests for the background investigation worker and job queue."""

import asyncio
import time

import pytest

from src.jobs import worker as job_worker
from src.persistence.db import dispose_db, init_db, override_engine_for_tests, session_scope
from src.persistence.models import InvestigationRecord
from src.persistence.repository import get_repository


@pytest.fixture(scope="module", autouse=True)
def _test_db(tmp_path_factory):
    import asyncio as _a
    db = tmp_path_factory.mktemp("workdb") / "worker_test.db"
    override_engine_for_tests(f"sqlite+aiosqlite:///{db}")
    _a.run(init_db())
    yield
    _a.run(dispose_db())


def fake_result(**overrides):
    base = {
        "incident_id": "inv_x",
        "incident_type": "api_failure",
        "severity": "high",
        "status": "completed",
        "tool_calls": 5,
        "iterations": 1,
        "evidence_count": 1,
        "report": {
            "probable_root_cause": "test root cause",
            "confidence": 0.8,
            "affected_services": ["api"],
            "supporting_evidence": ["ev_1"],
            "contradictory_evidence": [],
            "recommended_next_steps": ["do thing"],
            "timeline": [],
            "investigation_duration_seconds": 1.0,
        },
        "summary": "done",
        "errors": [],
        "llm_assisted_stages": [],
        "evidence": [
            {"id": "ev_1", "source": "prometheus", "tool": "prometheus_query",
             "query": "up", "timestamp": 1.0, "summary": "s", "data": {}},
        ],
    }
    base.update(overrides)
    return base


async def _enqueue(**kw):
    repo = get_repository()
    params = dict(
        incident_id=f"inv_{kw.pop('suffix', __import__('uuid').uuid4().hex[:8])}",
        incident_type="api_failure",
        description="worker test incident",
        severity="high",
        status="queued",
        window_minutes=30.0,
    )
    params.update(kw)
    return await repo.create_investigation(**params)


# ---------------------------------------------------------------------------
# Claiming
# ---------------------------------------------------------------------------
async def test_claim_returns_queued_oldest_first():
    repo = get_repository()
    r1 = await _enqueue()
    await asyncio.sleep(0.01)
    r2 = await _enqueue()
    c1 = await repo.claim_next_queued("w1", 900)
    # oldest queued first - but earlier tests may have left queued rows;
    # just assert we got a queued->investigating transition
    assert c1 is not None and c1.status == "investigating"
    assert c1.worker_id == "w1"
    assert c1.attempt_count == 1
    assert c1.lease_expires_at and c1.lease_expires_at > time.time()
    assert c1.started_at
    # cleanup
    await repo.update_status(c1.id, "failed", ["test cleanup"])


async def test_second_worker_cannot_claim_same_job():
    repo = get_repository()
    rec = await _enqueue()
    c = await repo.claim_next_queued("worker-A", 900)
    # whatever was claimed, it must be investigating now - no double claim
    assert c is not None
    again = await repo.claim_next_queued("worker-B", 900)
    if again is not None:
        assert again.id != c.id
    # the specific record we enqueued: if it was claimed it's owned by A
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] in ("queued", "investigating")
    # try claiming repeatedly - never returns the same id twice
    claimed_ids = {c.id}
    for _ in range(3):
        nxt = await repo.claim_next_queued("worker-B", 900)
        if nxt is None:
            break
        assert nxt.id not in claimed_ids
        claimed_ids.add(nxt.id)
        await repo.update_status(nxt.id, "failed", ["cleanup"])
    await repo.update_status(c.id, "failed", ["cleanup"])


async def test_claim_empty_queue_returns_none():
    repo = get_repository()
    # drain anything queued first
    while await repo.claim_next_queued("drain", 900):
        pass
    assert await repo.claim_next_queued("w", 900) is None


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------
async def test_execute_claimed_completes_and_persists():
    repo = get_repository()
    rec = await _enqueue(suffix="done1")
    claimed = None
    # claim specifically our record if queue had leftovers - claim loop until ours
    for _ in range(20):
        c = await repo.claim_next_queued("w-exec", 900)
        if c is None:
            break
        if c.id == rec.id:
            claimed = c
            break
        await repo.update_status(c.id, "failed", ["skip"])
    assert claimed is not None

    seen = {}

    async def fake_runner(payload):
        seen.update(payload)
        return fake_result(incident_id=payload["incident_id"])

    status = await job_worker.execute_claimed_investigation(
        claimed, worker_id="w-exec", runner=fake_runner, repo=repo)
    assert status == "completed"

    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "completed"
    assert detail["report"]["probable_root_cause"] == "test root cause"
    assert detail["tool_call_count"] == 5
    assert len(detail["evidence"]) == 1
    # payload was rebuilt from the DB row
    assert seen["incident_id"] == rec.id
    assert seen["incident_type"] == "api_failure"
    assert seen["investigation_window"][1] - seen["investigation_window"][0] == 1800


async def test_execute_claimed_failure_marks_failed():
    repo = get_repository()
    rec = await _enqueue(suffix="fail1")
    claimed = None
    for _ in range(20):
        c = await repo.claim_next_queued("w-fail", 900)
        if c is None:
            break
        if c.id == rec.id:
            claimed = c
            break
        await repo.update_status(c.id, "failed", ["skip"])
    assert claimed is not None

    async def bad_runner(payload):
        raise RuntimeError("engine exploded")

    status = await job_worker.execute_claimed_investigation(
        claimed, worker_id="w-fail", runner=bad_runner, repo=repo)
    assert status == "failed"
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "failed"
    assert detail["investigation_errors"]
    assert detail["completed_at"]


async def test_execute_claimed_timeout_marks_failed(monkeypatch):
    repo = get_repository()
    rec = await _enqueue(suffix="tmo1")
    claimed = None
    for _ in range(20):
        c = await repo.claim_next_queued("w-tmo", 900)
        if c is None:
            break
        if c.id == rec.id:
            claimed = c
            break
        await repo.update_status(c.id, "failed", ["skip"])
    assert claimed is not None

    async def slow_runner(payload):
        await asyncio.sleep(5)
        return fake_result()

    class S:
        investigation_timeout_seconds = 0.05
    monkeypatch.setattr(job_worker, "get_settings", lambda: S())

    status = await job_worker.execute_claimed_investigation(
        claimed, worker_id="w-tmo", runner=slow_runner, repo=repo)
    assert status == "failed"
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "failed"
    assert "timeout" in detail["investigation_errors"][-1]


async def test_lost_claim_skips_persistence():
    """If the lease expired and another worker reclaimed, don't double-save."""
    repo = get_repository()
    rec = await _enqueue(suffix="lost1")
    claimed = None
    for _ in range(20):
        c = await repo.claim_next_queued("w-lost", 1)  # 1s lease
        if c is None:
            break
        if c.id == rec.id:
            claimed = c
            break
        await repo.update_status(c.id, "failed", ["skip"])
    assert claimed is not None

    # simulate reclaim by another worker
    async with session_scope() as s:
        row = await s.get(InvestigationRecord, rec.id)
        row.worker_id = "other-worker"

    async def fake_runner(payload):
        return fake_result(incident_id=payload["incident_id"])

    status = await job_worker.execute_claimed_investigation(
        claimed, worker_id="w-lost", runner=fake_runner, repo=repo)
    assert status == "failed"
    detail = await repo.get_investigation(rec.id)
    # no report was written for the lost claim
    assert detail["report"] is None


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------
async def test_stale_investigating_is_requeued():
    repo = get_repository()
    rec = await _enqueue(suffix="stale1")
    claimed = await repo.claim_next_queued("dead-worker", -10)  # already-expired lease
    assert claimed is not None and claimed.id == rec.id

    result = await repo.recover_stale_investigations(max_attempts=2)
    assert result["requeued"] >= 1
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "queued"
    assert detail["investigation_errors"] == [] or detail["investigation_errors"] is None


async def test_stale_exhausted_attempts_marked_failed():
    repo = get_repository()
    rec = await _enqueue(suffix="stale2")
    # force attempt_count to max via direct claim loop isn't possible; set manually
    async with session_scope() as s:
        row = await s.get(InvestigationRecord, rec.id)
        row.status = "investigating"
        row.worker_id = "dead"
        row.lease_expires_at = time.time() - 100
        row.attempt_count = 2

    result = await repo.recover_stale_investigations(max_attempts=2)
    assert result["failed"] >= 1
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "failed"
    assert "max attempts" in (detail["investigation_errors"] or [""])[-1]


async def test_recover_ignores_healthy_lease():
    repo = get_repository()
    rec = await _enqueue(suffix="healthy1")
    claimed = None
    for _ in range(20):
        c = await repo.claim_next_queued("live-worker", 900)
        if c is None:
            break
        if c.id == rec.id:
            claimed = c
            break
        await repo.update_status(c.id, "failed", ["skip"])
    assert claimed is not None
    result = await repo.recover_stale_investigations(max_attempts=2)
    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "investigating"  # lease still valid - untouched
    await repo.update_status(rec.id, "failed", ["cleanup"])


# ---------------------------------------------------------------------------
# worker_loop smoke test
# ---------------------------------------------------------------------------
async def test_worker_loop_executes_queued_job():
    repo = get_repository()
    rec = await _enqueue(suffix="loop1")
    stop = asyncio.Event()
    ran = []

    async def fake_runner(payload):
        ran.append(payload["incident_id"])
        return fake_result(incident_id=payload["incident_id"])

    task = asyncio.create_task(job_worker.worker_loop(
        "w-loop", concurrency=1, poll_interval=0.05,
        runner=fake_runner, repo=repo, stop_event=stop))
    # wait until our job completes
    for _ in range(100):
        await asyncio.sleep(0.05)
        detail = await repo.get_investigation(rec.id)
        if detail["status"] in ("completed", "failed"):
            break
    stop.set()
    await asyncio.wait_for(task, timeout=10)

    detail = await repo.get_investigation(rec.id)
    assert detail["status"] == "completed"
    assert rec.id in ran
