"""SQLAlchemy models for investigation persistence.

Design notes:
- `investigations` holds identity, lifecycle and execution metadata.
- `investigation_reports` holds the 1:1 structured RCA output.
- `investigation_evidence` holds canonical EvidenceItem rows - the same
  representation used by the agent state (no duplicated report copies).
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return f"inv_{uuid.uuid4().hex[:12]}"


class Base(DeclarativeBase):
    pass


class InvestigationRecord(Base):
    __tablename__ = "investigations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_uuid)
    incident_type: Mapped[str] = mapped_column(String(50), index=True)
    incident_description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(20), default="investigating", index=True)
    mode: Mapped[str] = mapped_column(String(20), default="deterministic")
    llm_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    affected_services: Mapped[list] = mapped_column(JSON, default=list)

    # async job-queue fields (claimed by background workers via lease)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    window_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)

    started_at: Mapped[float] = mapped_column(Float, default=time.time)
    completed_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)
    updated_at: Mapped[float] = mapped_column(Float, default=time.time, onupdate=time.time)

    # execution metadata
    tool_call_count: Mapped[int] = mapped_column(Integer, default=0)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    llm_assisted_stages: Mapped[list] = mapped_column(JSON, default=list)
    investigation_errors: Mapped[list] = mapped_column(JSON, default=list)

    report: Mapped["InvestigationReport | None"] = relationship(
        back_populates="investigation", uselist=False, cascade="all, delete-orphan"
    )
    evidence: Mapped[list["InvestigationEvidence"]] = relationship(
        back_populates="investigation", cascade="all, delete-orphan"
    )


class InvestigationReport(Base):
    __tablename__ = "investigation_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    investigation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("investigations.id", ondelete="CASCADE"), unique=True, index=True
    )
    probable_root_cause: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    summary: Mapped[str] = mapped_column(Text, default="")
    supporting_evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    contradictory_evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    recommendations: Mapped[list] = mapped_column(JSON, default=list)
    timeline: Mapped[list] = mapped_column(JSON, default=list)
    observed_symptoms: Mapped[list] = mapped_column(JSON, default=list)
    missing_evidence: Mapped[list] = mapped_column(JSON, default=list)
    full_report: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = mapped_column(Float, default=time.time)

    investigation: Mapped[InvestigationRecord] = relationship(back_populates="report")


class InvestigationEvidence(Base):
    __tablename__ = "investigation_evidence"

    # surrogate PK: agent evidence IDs are unique per investigation but a
    # composite/foreign key design keeps retries and cross-investigation
    # collisions safe.
    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(64), index=True)  # ev_xxx from agent
    investigation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("investigations.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(20), index=True)
    tool: Mapped[str] = mapped_column(String(80))
    query: Mapped[str] = mapped_column(Text, default="")
    timestamp: Mapped[float] = mapped_column(Float, default=time.time)
    time_range: Mapped[list | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    truncated: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    investigation: Mapped[InvestigationRecord] = relationship(back_populates="evidence")

    __table_args__ = (
        UniqueConstraint("investigation_id", "id", name="uq_evidence_inv_id"),
    )
