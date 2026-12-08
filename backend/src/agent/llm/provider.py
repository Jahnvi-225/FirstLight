"""LLM provider interface, errors, and disabled provider."""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Base class for LLM provider failures."""


class LLMDisabledError(LLMError):
    """LLM assistance is disabled or no provider configured."""


class LLMUnavailableError(LLMError):
    """Provider unreachable or model unavailable."""


class LLMRateLimitError(LLMError):
    """Provider rate limit hit."""


class LLMTimeoutError(LLMError):
    """Provider request timed out."""


class LLMInvalidResponseError(LLMError):
    """Provider returned malformed JSON or schema-invalid output."""


class LLMProvider:
    """Abstract structured-JSON completion provider."""

    name: str = "abstract"

    async def generate_json(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        max_output_tokens: int = 2048,
    ) -> T:
        """Return a validated instance of `schema`. Raises LLMError subclasses."""
        raise NotImplementedError

    async def health_check(self) -> dict[str, Any]:
        """Cheap connectivity/config check. Never raises."""
        return {"provider": self.name, "configured": False, "reachable": False}


class DisabledProvider(LLMProvider):
    """No-op provider used when LLM_ENABLED=false or no credentials."""

    name = "disabled"

    async def generate_json(self, **kwargs: Any) -> Any:
        raise LLMDisabledError("LLM assistance is disabled")

    async def health_check(self) -> dict[str, Any]:
        return {"provider": self.name, "configured": False, "reachable": False}
