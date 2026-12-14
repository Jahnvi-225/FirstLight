"""Project -> connector configuration resolution.

Resolves a project's stored integrations (URLs + decrypted credentials)
into a plain connector config, then mints a short-lived signed JWT that
the MCP server uses to scope tool calls to that project. Secrets travel
only inside the signed token - never in tool arguments, evidence, logs
or API responses.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import jwt
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from src.config.settings import get_settings
from src.persistence.db import session_scope
from src.persistence.models import Project, ProjectIntegration
from src.services import crypto

CONTEXT_TOKEN_TTL_SECONDS = 900  # one investigation window + margin


@dataclass
class ProjectConnectorConfig:
    """Resolved project context: identity, architecture hints, connector
    settings and investigation config for one project.

    `context` carries the free-form project.context JSON (architecture,
    metric mappings, log schema, investigation rules). Unknown sections
    stay empty - callers must treat missing info as unknown, never guess.
    """

    project_id: str
    project_name: str
    profile: str = "generic"  # "generic" | "shoppulse"
    environment: str = ""
    description: str = ""
    context: dict[str, Any] = field(default_factory=dict)
    prometheus_url: str = ""
    prometheus_token: str = ""
    loki_url: str = ""
    loki_token: str = ""
    app_health_url: str = ""
    app_health_token: str = ""
    github_owner: str = ""
    github_repo: str = ""
    github_api_url: str = ""
    github_token: str = ""
    github_branch: str = "main"

    def has(self, integration: str) -> bool:
        return {
            "prometheus": bool(self.prometheus_url),
            "loki": bool(self.loki_url),
            "app_health": bool(self.app_health_url),
            "github": bool(self.github_owner and self.github_repo),
        }.get(integration, False)


def _creds(integration: ProjectIntegration | None) -> dict[str, Any]:
    if integration is None or not integration.encrypted_credentials:
        return {}
    try:
        return crypto.decrypt_json(integration.encrypted_credentials) or {}
    except Exception:
        return {}


def _token_for(integration: ProjectIntegration | None, auth_type: str) -> str:
    """Extract a bearer token from stored credentials (best-effort)."""
    creds = _creds(integration)
    if auth_type == "bearer":
        return str(creds.get("token") or "")
    if auth_type == "header":
        # header-style creds may carry an Authorization value directly
        return str(creds.get("header_value") or "")
    return ""


def _parse_github_repo(url: str) -> tuple[str, str]:
    """https://github.com/owner/repo[/...] -> (owner, repo)."""
    path = urlparse(url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2:
        return parts[0], parts[1].removesuffix(".git")
    return "", ""


async def resolve_project_config(project_id: str) -> ProjectConnectorConfig | None:
    """Load a project + integrations and build a connector config.

    Returns None when the project does not exist. Missing integrations
    simply leave the corresponding config fields empty - tools for those
    sources will report 'not configured' style errors as evidence gaps.
    """
    async with session_scope() as session:
        result = await session.execute(
            select(Project)
            .options(selectinload(Project.integrations))
            .where(Project.id == project_id)
        )
        project = result.scalar_one_or_none()
        if project is None:
            return None

        by_type = {i.integration_type: i for i in (project.integrations or [])}
        settings = get_settings()

        cfg = ProjectConnectorConfig(
            project_id=project.id,
            project_name=project.name,
            profile=getattr(project, "profile", None) or "generic",
            environment=project.environment or "",
            description=project.description or "",
            context=getattr(project, "context", None) or {},
        )

        prom = by_type.get("prometheus")
        if prom and prom.endpoint_url:
            cfg.prometheus_url = prom.endpoint_url
            cfg.prometheus_token = _token_for(prom, prom.auth_type)

        loki = by_type.get("loki")
        if loki and loki.endpoint_url:
            cfg.loki_url = loki.endpoint_url
            cfg.loki_token = _token_for(loki, loki.auth_type)

        app = by_type.get("app_health")
        if app and app.endpoint_url:
            cfg.app_health_url = app.endpoint_url.rstrip("/")
            cfg.app_health_token = _token_for(app, app.auth_type)
            # ShopPulse profile: the app health URL is the ShopPulse API base
            if cfg.profile == "shoppulse":
                cfg.app_health_url = app.endpoint_url.rstrip("/")

        gh = by_type.get("github")
        if gh and gh.endpoint_url:
            cfg.github_owner, cfg.github_repo = _parse_github_repo(gh.endpoint_url)
            cfg.github_token = _token_for(gh, gh.auth_type)
            cfg.github_api_url = settings.github_api_url
            cfg.github_branch = settings.github_branch

        return cfg


def mint_context_token(cfg: ProjectConnectorConfig) -> str:
    """Sign a short-lived JWT carrying the resolved connector config.

    The MCP server verifies this and scopes every tool call to the
    project. TTL matches one investigation run; it is not a user
    credential and grants no API access by itself.
    """
    settings = get_settings()
    now = int(time.time())
    payload = {
        "typ": "project_context",
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + CONTEXT_TOKEN_TTL_SECONDS,
        "project": {
            "id": cfg.project_id,
            "name": cfg.project_name,
            "profile": cfg.profile,
            "prometheus_url": cfg.prometheus_url,
            "prometheus_token": cfg.prometheus_token,
            "loki_url": cfg.loki_url,
            "loki_token": cfg.loki_token,
            "app_health_url": cfg.app_health_url,
            "app_health_token": cfg.app_health_token,
            "github_owner": cfg.github_owner,
            "github_repo": cfg.github_repo,
            "github_api_url": cfg.github_api_url,
            "github_token": cfg.github_token,
            "github_branch": cfg.github_branch,
        },
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def verify_context_token(token: str) -> ProjectConnectorConfig | None:
    """Verify a project-context JWT and rebuild the config dataclass."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token, settings.jwt_secret, algorithms=[settings.jwt_algorithm]
        )
    except jwt.PyJWTError:
        return None
    if payload.get("typ") != "project_context":
        return None
    p = payload.get("project") or {}
    if not p.get("id"):
        return None
    return ProjectConnectorConfig(
        project_id=p["id"],
        project_name=p.get("name", ""),
        profile=p.get("profile", "generic"),
        prometheus_url=p.get("prometheus_url", ""),
        prometheus_token=p.get("prometheus_token", ""),
        loki_url=p.get("loki_url", ""),
        loki_token=p.get("loki_token", ""),
        app_health_url=p.get("app_health_url", ""),
        app_health_token=p.get("app_health_token", ""),
        github_owner=p.get("github_owner", ""),
        github_repo=p.get("github_repo", ""),
        github_api_url=p.get("github_api_url", ""),
        github_token=p.get("github_token", ""),
        github_branch=p.get("github_branch", "main"),
    )
