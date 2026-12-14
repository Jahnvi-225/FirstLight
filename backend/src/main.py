"""OpsPilot FastAPI application entrypoint."""

import asyncio
import os
import socket
from contextlib import asynccontextmanager

import helpers.date_helper
import helpers.file_helper
import helpers.string_helper
import helpers.validation_helper

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.routes import github, health, investigations, logs, metrics, shoppulse
from src.config.settings import get_settings
from src.jobs.worker import worker_loop
from src.mcp_server.server import mcp

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Start the MCP session manager and the embedded investigation worker."""
    async with mcp.session_manager.run():
        worker_stop = asyncio.Event()
        worker_task = None
        if settings.embedded_worker_enabled:
            worker_task = asyncio.create_task(worker_loop(
                worker_id=f"embedded-{socket.gethostname()}-{os.getpid()}",
                stop_event=worker_stop,
            ))
        try:
            yield
        finally:
            if worker_task is not None:
                worker_stop.set()
                try:
                    await asyncio.wait_for(
                        worker_task,
                        timeout=settings.worker_shutdown_grace_seconds + 10,
                    )
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    worker_task.cancel()


app = FastAPI(
    title="OpsPilot",
    version=settings.app_version,
    description="Agentic DevOps observability platform (Milestone 3.1 - Prometheus connector)",
    lifespan=lifespan,
)

# CORS: local-development only. The backend is unauthenticated and bound to
# localhost, so any local origin (dev server, preview proxies) is allowed.
# Do NOT widen this pattern for a deployed/production instance.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["content-type", "authorization"],
)

app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(logs.router)
app.include_router(shoppulse.router)
app.include_router(github.router)
app.include_router(investigations.router)

# MCP server over Streamable HTTP at /mcp (read-only tools only).
app.mount("/mcp", mcp.streamable_http_app(streamable_http_path="/"))
