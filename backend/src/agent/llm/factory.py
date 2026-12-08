"""LLM provider factory - reads configuration, returns DisabledProvider when off."""

from __future__ import annotations

from src.agent.llm.gemini_provider import GeminiProvider
from src.agent.llm.provider import DisabledProvider, LLMProvider
from src.config.settings import get_settings


def get_llm_provider() -> LLMProvider:
    """Return the configured LLM provider.

    LLM_ENABLED=false (default) or missing credentials -> DisabledProvider,
    so the deterministic workflow is completely unchanged.
    """
    settings = get_settings()
    if not getattr(settings, "llm_enabled", False):
        return DisabledProvider()
    api_key = getattr(settings, "gemini_api_key", "") or ""
    if not api_key:
        return DisabledProvider()
    return GeminiProvider(
        api_key=api_key,
        model=getattr(settings, "gemini_model", "gemini-2.0-flash"),
        timeout_seconds=getattr(settings, "llm_timeout_seconds", 30.0),
    )
