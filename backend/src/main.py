"""OpsPilot FastAPI application entrypoint."""

from fastapi import FastAPI

from src.api.routes import github, health, logs, metrics, shoppulse
from src.config.settings import get_settings

settings = get_settings()

app = FastAPI(
    title="OpsPilot",
    version=settings.app_version,
    description="Agentic DevOps observability platform (Milestone 3.1 - Prometheus connector)",
)

app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(logs.router)
app.include_router(shoppulse.router)
app.include_router(github.router)
