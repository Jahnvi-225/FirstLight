"""Shared MCP executor context for graph nodes.

One executor (one MCP session) per investigation run. Nodes resolve it via
current_executor() so they never open their own sessions mid-graph.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, AsyncIterator

_executor_var: ContextVar[Any] = ContextVar("opspilot_mcp_executor", default=None)
_llm_var: ContextVar[Any] = ContextVar("opspilot_llm_provider", default=None)


@asynccontextmanager
async def use_executor(executor: Any) -> AsyncIterator[Any]:
    """Bind an executor for the duration of an investigation."""
    token = _executor_var.set(executor)
    try:
        yield executor
    finally:
        _executor_var.reset(token)


def current_executor() -> Any | None:
    """Return the executor bound to this async context, or None."""
    return _executor_var.get()


@asynccontextmanager
async def use_llm(provider: Any) -> AsyncIterator[Any]:
    """Bind an LLM provider for the duration of an investigation."""
    token = _llm_var.set(provider)
    try:
        yield provider
    finally:
        _llm_var.reset(token)


def current_llm() -> Any | None:
    """Return the LLM provider bound to this async context, or None."""
    return _llm_var.get()
