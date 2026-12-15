"""Application configuration via environment variables / .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "OpsPilot"
    app_env: str = "development"
    app_version: str = "0.1.0"

    prometheus_url: str = "http://localhost:9090"
    loki_url: str = "http://localhost:3100"
    shoppulse_api_url: str = "http://localhost:3000"
    shoppulse_demo_token: str = ""

    github_repo_owner: str = ""
    github_repo_name: str = ""
    github_branch: str = "main"
    github_api_url: str = "https://api.github.com"
    github_token: str = ""

    http_timeout_seconds: float = 10.0
    mcp_url: str = "http://localhost:8000/mcp/"
    investigation_timeout_seconds: float = 120.0
    # LLM-assisted reasoning (optional; deterministic engine is the fallback)
    llm_enabled: bool = False
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    llm_timeout_seconds: float = 30.0
    llm_max_evidence_items: int = 30
    # Persistence (isolated OpsPilot database - never the ShopPulse DB)
    database_url: str = "postgresql+asyncpg://opspilot:opspilot@localhost:5433/opspilot"
    evidence_payload_max_bytes: int = 51200  # 50KB per evidence item
    # CORS origins allowed to call this API (local dev frontend)
    frontend_origins: str = "http://localhost:3002,http://127.0.0.1:3002"

    # Background investigation worker (Postgres-backed queue on investigations table)
    worker_poll_interval_seconds: float = 1.0
    worker_concurrency: int = 1
    worker_lease_seconds: float = 900.0   # must exceed investigation_timeout_seconds
    worker_max_attempts: int = 2
    worker_shutdown_grace_seconds: float = 30.0
    # Run the queue worker inside the API process (no separate worker needed).
    # Set WORKER_EMBEDDED_ENABLED=false to disable (e.g. when running a dedicated worker).
    embedded_worker_enabled: bool = True

    # Auth (email+password, JWT bearer tokens)
    jwt_secret: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 24 * 7  # 7 days

    # Comma-separated emails allowed to use the legacy env-global target
    # (ShopPulse demo dashboard data) and run project-less investigations.
    admin_emails: str = "jahnvi.mechlin11@gmail.com"

    # At-rest encryption for project integration credentials (Fernet).
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
