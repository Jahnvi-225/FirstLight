"""OpsPilot FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.api.routes import github, health, investigations, logs, metrics, shoppulse
from src.config.settings import get_settings
from src.mcp_server.server import mcp

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Start the MCP session manager task group for the mounted /mcp app."""
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="OpsPilot",
    version=settings.app_version,
    description="Agentic DevOps observability platform (Milestone 3.1 - Prometheus connector)",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(logs.router)
app.include_router(shoppulse.router)
app.include_router(github.router)
app.include_router(investigations.router)

# MCP server over Streamable HTTP at /mcp (read-only tools only).
app.mount("/mcp", mcp.streamable_http_app(streamable_http_path="/"))
