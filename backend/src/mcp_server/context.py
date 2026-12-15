"""Per-request project context for MCP tool handlers.

The investigation worker mints a signed project-context JWT and sends it
as the `X-OpsPilot-Context` header on every MCP request. The ASGI
middleware below verifies it and stores the resolved config in a
contextvar, so each tool builds its connector against the right project
- with no secrets in tool arguments or audit trails.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.services.project_config import ProjectConnectorConfig

_current_project: ContextVar["ProjectConnectorConfig | None"] = ContextVar(
    "opspilot_current_project", default=None
)


def current_project() -> "ProjectConnectorConfig | None":
    return _current_project.get()


def set_project(cfg: "ProjectConnectorConfig | None"):
    return _current_project.set(cfg)


def reset_project(token) -> None:
    _current_project.reset(token)


class ProjectContextMiddleware:
    """Pure-ASGI middleware: X-OpsPilot-Context -> contextvar."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        token = headers.get("x-opspilot-context", "")
        cfg = None
        if token:
            from src.services.project_config import verify_context_token
            cfg = verify_context_token(token)

        marker = _current_project.set(cfg)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_project.reset(marker)
