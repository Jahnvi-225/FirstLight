"""Repository layer for investigation persistence.

Parameterized queries only (SQLAlchemy ORM), explicit transactions via
session_scope, evidence payloads size-capped before storage.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.models import (
    InvestigationEvidence,
    InvestigationRecord,
    InvestigationReport,
)

logger = logging.getLogger(__name__)

MAX_EVIDENCE_ITEMS = 200


def _cap_payload(data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Cap a single evidence payload at the configured byte size."""
    limit = get_settings().evidence_payload_max_bytes
    try:
        raw = json.dumps(data, default=str)
    except (TypeError, ValueError):
        return {"_unserializable": True}, True
    if len(raw.encode("utf8")) <= limit:
        return data, False
    return {"_truncated": True, "preview": raw[: limit // 2]}, True


def evidence_item_to_row(item: Any, investigation_id: str) -> InvestigationEvidence:
    """Convert an agent EvidenceItem (model or dict) to an ORM row."""
    d = item.model_dump() if hasattr(item, "model_dump") else dict(item)
    data, was_truncated = _cap_payload(d.get("data") or {})
    tr = d.get("time_range")
    return InvestigationEvidence(
        id=d.get("id"),
        investigation_id=investigation_id,
        source=d.get("source", "unknown"),
        tool=d.get("tool", ""),
        query=d.get("query", "")[:4000],
        timestamp=d.get("timestamp") or time.time(),
        time_range=list(tr) if tr else None,
        summary=(d.get("summary") or "")[:2000],
        data=data,
        truncated=bool(d.get("truncated")) or was_truncated,
        error=(d.get("error") or "")[:1000] or None,
    )


class InvestigationRepository:
    """All persistence operations for investigations."""

    # ------------------------------------------------------------------
    # Write path
    # ------------------------------------------------------------------
    async def create_investigation(
        self,
        *,
        incident_id: str,
        incident_type: str,
        description: str,
        severity: str,
        affected_services: list[str] | None = None,
        mode: str = "deterministic",
        llm_provider: str | None = None,
    ) -> InvestigationRecord:
        async with session_scope() as session:
            record = InvestigationRecord(
                id=incident_id,
                incident_type=incident_type,
                incident_description=description[:4000],
                severity=severity,
                affected_services=affected_services or [],
                mode=mode,
                llm_provider=llm_provider,
                status="investigating",
            )
            session.add(record)
            await session.flush()
            await session.refresh(record)
            return record

    async def update_status(
        self, investigation_id: str, status: str, errors: list[str] | None = None
    ) -> None:
        async with session_scope() as session:
            record = await session.get(InvestigationRecord, investigation_id)
            if record is None:
                return
            record.status = status
            record.updated_at = time.time()
            if status == "failed":
                record.completed_at = time.time()
                record.duration_seconds = round(time.time() - record.started_at, 2)
            if errors is not None:
                record.investigation_errors = errors[:50]

    async def save_completed_investigation(
        self,
        investigation_id: str,
        result: dict[str, Any],
    ) -> None:
        """Persist report + evidence + execution metadata in ONE transaction."""
        report = result.get("report") or {}
        evidence_items = (result.get("collected_evidence_raw")
                          or result.get("evidence") or [])[:MAX_EVIDENCE_ITEMS]

        async with session_scope() as session:
            record = await session.get(InvestigationRecord, investigation_id)
            if record is None:
                raise ValueError(f"investigation {investigation_id} not found")

            # execution metadata
            record.status = result.get("status") or "completed"
            record.completed_at = time.time()
            record.duration_seconds = (
                report.get("investigation_duration_seconds")
                or round(time.time() - record.started_at, 2)
            )
            record.tool_call_count = result.get("tool_calls") or 0
            record.iterations = result.get("iterations") or 0
            record.llm_assisted_stages = result.get("llm_assisted_stages") or []
            record.investigation_errors = (result.get("errors") or [])[:50]
            if record.affected_services is not None and report.get("affected_services"):
                record.affected_services = report["affected_services"]
            if result.get("incident_type"):
                record.incident_type = result["incident_type"]
            if result.get("severity"):
                record.severity = result["severity"]

            # report (update-in-place keeps retries idempotent)
            existing = await session.scalar(
                select(InvestigationReport).where(
                    InvestigationReport.investigation_id == investigation_id
                )
            )
            report_values = dict(
                probable_root_cause=(report.get("probable_root_cause") or "")[:8000],
                confidence=float(report.get("confidence") or 0.0),
                summary=(result.get("summary") or "")[:4000],
                supporting_evidence_ids=(report.get("supporting_evidence") or [])[:50],
                contradictory_evidence_ids=(report.get("contradictory_evidence") or [])[:50],
                recommendations=(report.get("recommended_next_steps") or [])[:50],
                timeline=(report.get("timeline") or [])[:200],
                observed_symptoms=(report.get("observed_symptoms") or [])[:50],
                missing_evidence=(report.get("missing_evidence") or [])[:50],
                full_report=report if isinstance(report, dict) else {},
            )
            if existing is not None:
                for k, v in report_values.items():
                    setattr(existing, k, v)
            else:
                session.add(InvestigationReport(
                    investigation_id=investigation_id, **report_values))

            # evidence rows (skip duplicates on retry)
            existing_ids = set((await session.scalars(
                select(InvestigationEvidence.id).where(
                    InvestigationEvidence.investigation_id == investigation_id
                )
            )).all())
            for item in evidence_items:
                row = evidence_item_to_row(item, investigation_id)
                if row.id not in existing_ids:
                    session.add(row)
                    existing_ids.add(row.id)

    # ------------------------------------------------------------------
    # Read path
    # ------------------------------------------------------------------
    async def get_investigation(self, investigation_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            record = await session.get(InvestigationRecord, investigation_id)
            if record is None:
                return None
            report = await session.scalar(
                select(InvestigationReport).where(
                    InvestigationReport.investigation_id == investigation_id
                )
            )
            evidence = (await session.scalars(
                select(InvestigationEvidence)
                .where(InvestigationEvidence.investigation_id == investigation_id)
                .order_by(InvestigationEvidence.timestamp)
            )).all()

            return {
                "id": record.id,
                "incident_type": record.incident_type,
                "incident_description": record.incident_description,
                "severity": record.severity,
                "status": record.status,
                "mode": record.mode,
                "llm_provider": record.llm_provider,
                "affected_services": record.affected_services,
                "started_at": record.started_at,
                "completed_at": record.completed_at,
                "duration_seconds": record.duration_seconds,
                "created_at": record.created_at,
                "tool_call_count": record.tool_call_count,
                "iterations": record.iterations,
                "llm_assisted_stages": record.llm_assisted_stages,
                "investigation_errors": record.investigation_errors,
                "report": self._report_to_dict(report),
                "evidence": [self._evidence_to_dict(e) for e in evidence],
            }

    async def list_investigations(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        incident_type: str | None = None,
        status: str | None = None,
        since: float | None = None,
        until: float | None = None,
    ) -> dict[str, Any]:
        async with session_scope() as session:
            stmt = select(InvestigationRecord)
            count_stmt = select(func.count()).select_from(InvestigationRecord)

            for col, val in (("incident_type", incident_type), ("status", status)):
                if val:
                    stmt = stmt.where(getattr(InvestigationRecord, col) == val)
                    count_stmt = count_stmt.where(getattr(InvestigationRecord, col) == val)
            if since is not None:
                stmt = stmt.where(InvestigationRecord.created_at >= since)
                count_stmt = count_stmt.where(InvestigationRecord.created_at >= since)
            if until is not None:
                stmt = stmt.where(InvestigationRecord.created_at <= until)
                count_stmt = count_stmt.where(InvestigationRecord.created_at <= until)

            total = (await session.scalar(count_stmt)) or 0
            rows = (await session.scalars(
                stmt.order_by(InvestigationRecord.created_at.desc())
                .limit(min(limit, 100)).offset(offset)
            )).all()

            # attach report summary fields (1 query via join-free loop is fine at this scale)
            items = []
            for r in rows:
                rep = await session.scalar(
                    select(InvestigationReport).where(
                        InvestigationReport.investigation_id == r.id
                    )
                )
                items.append({
                    "id": r.id,
                    "incident_type": r.incident_type,
                    "incident_description": r.incident_description[:200],
                    "severity": r.severity,
                    "status": r.status,
                    "mode": r.mode,
                    "affected_services": r.affected_services,
                    "created_at": r.created_at,
                    "duration_seconds": r.duration_seconds,
                    "confidence": rep.confidence if rep else None,
                    "probable_root_cause": (rep.probable_root_cause[:300] if rep else ""),
                })
            return {"items": items, "total": total, "limit": limit, "offset": offset}

    # ------------------------------------------------------------------
    @staticmethod
    def _report_to_dict(report: InvestigationReport | None) -> dict[str, Any] | None:
        if report is None:
            return None
        return {
            "probable_root_cause": report.probable_root_cause,
            "confidence": report.confidence,
            "summary": report.summary,
            "supporting_evidence": report.supporting_evidence_ids,
            "contradictory_evidence": report.contradictory_evidence_ids,
            "recommendations": report.recommendations,
            "timeline": report.timeline,
            "observed_symptoms": report.observed_symptoms,
            "missing_evidence": report.missing_evidence,
            "full_report": report.full_report,
        }

    @staticmethod
    def _evidence_to_dict(e: InvestigationEvidence) -> dict[str, Any]:
        return {
            "id": e.id,
            "source": e.source,
            "tool": e.tool,
            "query": e.query,
            "timestamp": e.timestamp,
            "time_range": e.time_range,
            "summary": e.summary,
            "data": e.data,
            "truncated": e.truncated,
            "error": e.error,
        }


_repository: InvestigationRepository | None = None


def get_repository() -> InvestigationRepository:
    global _repository
    if _repository is None:
        _repository = InvestigationRepository()
    return _repository
