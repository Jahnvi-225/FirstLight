"""Google Gemini LLM provider (REST API via httpx - no SDK dependency).

Credentials come exclusively from env vars (GEMINI_API_KEY). The API key is
sent only in the request header/query to Google's endpoint - never logged,
never placed in prompts, never returned to callers.
"""

from __future__ import annotations

import json
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from src.agent.llm.provider import (
    LLMError,
    LLMInvalidResponseError,
    LLMProvider,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
)

T = TypeVar("T", bound=BaseModel)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-2.0-flash"


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise LLMUnavailableError("GEMINI_API_KEY is not configured")
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    @property
    def model(self) -> str:
        return self._model

    def _endpoint(self) -> str:
        return f"{self._base_url}/models/{self._model}:generateContent"

    async def generate_json(
        self,
        *,
        system: str,
        user: str,
        schema: type[T],
        max_output_tokens: int = 2048,
    ) -> T:
        payload = {
            "system_instruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "maxOutputTokens": max_output_tokens,
                "temperature": 0.2,
            },
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                resp = await client.post(
                    self._endpoint(),
                    params={"key": self._api_key},
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Gemini request timed out after {self._timeout}s") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"Gemini request failed: {type(exc).__name__}") from exc

        if resp.status_code == 429:
            raise LLMRateLimitError("Gemini rate limit exceeded")
        if resp.status_code in (401, 403):
            raise LLMUnavailableError("Gemini authentication failed (check GEMINI_API_KEY)")
        if resp.status_code == 404:
            raise LLMUnavailableError(f"Gemini model '{self._model}' not found")
        if resp.status_code >= 400:
            raise LLMUnavailableError(f"Gemini API error HTTP {resp.status_code}")

        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMInvalidResponseError("Gemini returned non-JSON body") from exc

        text = self._extract_text(body)
        if text is None:
            raise LLMInvalidResponseError("Gemini returned no candidate content")

        try:
            data = json.loads(text)
        except ValueError as exc:
            raise LLMInvalidResponseError("Gemini output was not valid JSON") from exc

        try:
            return schema.model_validate(data)
        except ValidationError as exc:
            raise LLMInvalidResponseError(f"Gemini output failed schema validation: {exc.error_count()} error(s)") from exc

    @staticmethod
    def _extract_text(body: dict[str, Any]) -> str | None:
        candidates = body.get("candidates") or []
        if not candidates:
            return None
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        texts = [p.get("text", "") for p in parts if isinstance(p, dict)]
        combined = "".join(texts).strip()
        return combined or None

    async def health_check(self) -> dict[str, Any]:
        """Verify key+model via a minimal generateContent call."""
        try:
            await self.generate_json(
                system="Reply with JSON only.",
                user='Return {"ok": true}',
                schema=_HealthSchema,
                max_output_tokens=16,
            )
            return {"provider": self.name, "model": self._model, "configured": True, "reachable": True}
        except LLMError as exc:
            return {"provider": self.name, "model": self._model, "configured": True,
                    "reachable": False, "error": type(exc).__name__}


class _HealthSchema(BaseModel):
    ok: bool = True
