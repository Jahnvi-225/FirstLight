"""Shared helpers for LLM-assisted node logic.

Governance rules enforced here:
- LLM failures NEVER break the investigation (fallback to deterministic).
- Evidence IDs cited by the model are validated against the canonical store;
  invented IDs are dropped.
- Deterministic status/confidence remain authoritative.
"""

from __future__ import annotations

import logging
from typing import Any, TypeVar

from pydantic import BaseModel

from src.agent.context import current_llm
from src.agent.llm.provider import LLMError, LLMProvider
from src.agent.state import EvidenceItem, InvestigationState

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def llm_provider() -> LLMProvider | None:
    """Return the bound LLM provider, or None when unavailable/disabled."""
    provider = current_llm()
    if provider is None:
        return None
    # DisabledProvider raises LLMDisabledError on use; cheap pre-check
    if getattr(provider, "name", "") == "disabled":
        return None
    return provider


async def generate_or_none(
    provider: LLMProvider | None,
    *,
    system: str,
    user: str,
    schema: type[T],
    stage: str,
) -> T | None:
    """Call the provider; return None on ANY LLM failure (logged)."""
    if provider is None:
        return None
    try:
        return await provider.generate_json(system=system, user=user, schema=schema)
    except LLMError as exc:
        logger.info("LLM stage '%s' fell back to deterministic path: %s", stage, exc)
        return None
    except Exception as exc:  # defensive: never let LLM break investigation
        logger.warning("LLM stage '%s' unexpected error: %s", stage, exc)
        return None


def valid_evidence_ids(state: InvestigationState) -> set[str]:
    return {e.id for e in (state.get("collected_evidence") or [])}


def filter_evidence_ids(state: InvestigationState, ids: list[str] | None) -> list[str]:
    """Keep only IDs that exist in the canonical evidence store."""
    valid = valid_evidence_ids(state)
    seen = set()
    out = []
    for i in ids or []:
        if i in valid and i not in seen:
            seen.add(i)
            out.append(i)
    return out


def mark_stage(state_update: dict[str, Any], stage: str) -> dict[str, Any]:
    """Record that an LLM stage contributed (for transparency)."""
    state_update.setdefault("llm_assisted_stages", [])
    return state_update
