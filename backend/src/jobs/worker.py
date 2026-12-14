"""Background investigation worker - Postgres-backed job queue.

Claims QUEUED investigation rows with a lease, runs the existing
run_investigation() engine (one MCP session per investigation), and
persists results through the same repository used by the API.

Run:  python -m src.jobs.worker [--worker-id ID] [--concurrency N]
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import time
import uuid
from typing import Any, Awaitable, Callable

from src.agent.runner import run_investigation
from src.config.settings import get_settings
from src.persistence.db import dispose_db, init_db
from src.persistence.repository import InvestigationRepository, get_repository

logger = logging.getLogger(__name__)

Runner = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def _payload_from_record(record) -> dict[str, Any]:
    "=""Rebuild the runner payload from a claimed DB row."""
    window_minutes = record.window_minutes or 60.0
    detected_at = record.started_at or record.created_at or time.time()
    return {
        "incident_id": record.id,
        "incident_type": record.incident_type,
        "incident_description": record.incident_description,
        "severity": record.severity,
        "affected_services": record.affected_services or [],
        "detected_at": detected_at,
        "investigation_window": (
            detected_at - window_minutes * 60,
            detected_at,
        ),
        "project_id": getattr(record, "project_id", None),
    }


async def execute_claimed_investigation(
    record,
    *,
    worker_id: str,
    runner: Runner | None = None,
    repo: InvestigationRepository | None = None,
) -> str:
    """Run one claimed investigation and persist the outcome.

    Returns the final status ('completed' or 'failed'). Never raises -
    job failures are recorded on the row so nothing stays stuck.
    """
    settings = get_settings()
    repo = repo or get_repository()
    runner = runner or run_investigation
    inv_id = record.id

    try:
        result = await asyncio.wait_for(
            runner(_payload_from_record(record)),
            timeout=settings.investigation_timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.warning("investigation %s timed out", inv_id)
        await _safe(repo.update_status(
            inv_id, "failed",
            [f"timeout after {settings.investigation_timeout_seconds}s"],
        ))
        return "failed"
    except Exception as exc:
        logger.exception("investigation %s failed", inv_id)
        await _safe(repo.update_status(
            inv_id, "failed", [f"{type(exc).__name__}: {exc}"][:1]))
        return "failed"

    # Another worker may have reclaimed this job if our lease expired;
    # never persist results for a claim we no longer own.
    try:
        if not await repo.is_claimed_by(inv_id, worker_id):
            logger.warning(
                "investigation %s claim lost before persist; skipping save", inv_id)
            return "failed"
        await repo.save_completed_investigation(inv_id, result)
        return "completed"
    except Exception as exc:
        logger.error("failed to persist investigation %s: %s", inv_id, exc)
        await _safe(repo.update_status(
            inv_id, "failed", [f"persistence error: {type(exc).__name__}"]))
        return "failed"


async def _safe(coro) -> None:
    try:
        await coro
    except Exception:
        logger.exception("status update failed")


async def worker_loop(
    worker_id: str,
    *,
    concurrency: int | None = None,
    poll_interval: float | None = None,
    runner: Runner | None = None,
    repo: InvestigationRepository | None = None,
    stop_event: asyncio.Event | None = None,
) -> None:
    """Claim and execute queued investigations until stopped.

    - Recovers stale INVESTIGATING jobs (expired lease) at startup.
    - At most `concurrency` in-flight jobs per worker process.
    - `stop_event` triggers graceful shutdown: stop claiming, wait up to
      worker_shutdown_grace_seconds for in-flight jobs, then cancel.
    """
    settings = get_settings()
    repo = repo or get_repository()
    concurrency = concurrency or settings.worker_concurrency
    poll_interval = poll_interval or settings.worker_poll_interval_seconds
    lease = settings.worker_lease_seconds
    stop_event = stop_event or asyncio.Event()

    recovered = await repo.recover_stale_investigations(
        max_attempts=settings.worker_max_attempts)
    if recovered["requeued"] or recovered["failed"]:
        logger.info("stale job recovery: %s", recovered)

    pending: set[asyncio.Task] = set()
    logger.info(
        "worker %s started (concurrency=%d, poll=%.1fs, lease=%.0fs)",
        worker_id, concurrency, poll_interval, lease)

    while not stop_event.is_set():
        # fill available slots
        while len(pending) < concurrency and not stop_event.is_set():
            try:
                record = await repo.claim_next_queued(worker_id, lease)
            except Exception:
                logger.exception("claim failed; backing off")
                await asyncio.sleep(poll_interval * 5)
                break
            if record is None:
                break
            pending.add(asyncio.create_task(
                execute_claimed_investigation(
                    record, worker_id=worker_id, runner=runner, repo=repo)))

        if pending:
            _done, pending = await asyncio.wait(
                pending, timeout=poll_interval,
                return_when=asyncio.FIRST_COMPLETED)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
            except asyncio.TimeoutError:
                pass

    # graceful shutdown: let in-flight jobs finish within the grace window
    if pending:
        logger.info("shutting down; waiting for %d in-flight job(s)", len(pending))
        _done, leftover = await asyncio.wait(
            pending, timeout=settings.worker_shutdown_grace_seconds)
        for task in leftover:
            task.cancel()
        if leftover:
            await asyncio.gather(*leftover, return_exceptions=True)
    logger.info("worker %s stopped", worker_id)


def _default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


async def _amain(args: argparse.Namespace) -> None:
    await init_db()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in ("SIGINT", "SIGTERM"):
        try:
            loop.add_signal_handler(
                getattr(__import__("signal"), sig), stop_event.set)
        except (NotImplementedError, AttributeError):
            pass  # Windows: KeyboardInterrupt covers SIGINT
    try:
        await worker_loop(
            args.worker_id,
            concurrency=args.concurrency,
            poll_interval=args.poll_interval,
            stop_event=stop_event,
        )
    finally:
        await dispose_db()


def main() -> None:
    parser = argparse.ArgumentParser(description="OpsPilot investigation worker")
    parser.add_argument("--worker-id", default=_default_worker_id())
    parser.add_argument("--concurrency", type=int, default=None)
    parser.add_argument("--poll-interval", type=float, default=None)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(_amain(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
