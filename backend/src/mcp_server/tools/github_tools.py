"""GitHub MCP tools - read-only repository and commit metadata."""

from __future__ import annotations

from typing import Any

from src.config.settings import get_settings
from src.connectors.errors import ConnectorError
from src.connectors.github import (
    GitHubAPIError,
    GitHubConnector,
    GitHubQueryError,
    GitHubUnavailableError,
)
from src.mcp_server.server import mcp


def _make_connector() -> GitHubConnector:
    from src.mcp_server.context import current_project

    cfg = current_project()
    settings = get_settings()
    if cfg and cfg.github_owner and cfg.github_repo:
        return GitHubConnector(
            api_url=cfg.github_api_url or settings.github_api_url,
            owner=cfg.github_owner,
            repo=cfg.github_repo,
            branch=cfg.github_branch or settings.github_branch,
            token=cfg.github_token,
            timeout_seconds=settings.http_timeout_seconds,
        )
    if cfg is not None:
        # Project-scoped call but no GitHub integration configured.
        return GitHubConnector(owner="", repo="")
    return GitHubConnector(
        api_url=settings.github_api_url,
        owner=settings.github_repo_owner,
        repo=settings.github_repo_name,
        branch=settings.github_branch,
        token=settings.github_token,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _err(exc: ConnectorError) -> dict[str, Any]:
    if isinstance(exc, GitHubQueryError):
        code = "INVALID_QUERY"
    elif isinstance(exc, GitHubUnavailableError):
        code = "GITHUB_UNAVAILABLE"
    elif isinstance(exc, GitHubAPIError):
        code = "RATE_LIMITED" if exc.rate_limited else "GITHUB_API_ERROR"
    else:
        code = "CONNECTOR_ERROR"
    return {"status": "error", "error": {"code": code, "message": str(exc)}}


@mcp.tool(
    name="github_get_repository",
    description=(
        "Get GitHub repository metadata: name, default branch, visibility, "
        "description, last push time. Read-only."
    ),
)
async def github_get_repository() -> dict[str, Any]:
    """Repository metadata."""
    try:
        async with _make_connector() as conn:
            raw = await conn.get_repository()
        return {
            "status": "success",
            "repository": {
                "name": raw.get("name"),
                "full_name": raw.get("full_name"),
                "default_branch": raw.get("default_branch"),
                "private": raw.get("private"),
                "html_url": raw.get("html_url"),
                "description": raw.get("description"),
                "pushed_at": raw.get("pushed_at"),
            },
        }
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="github_get_commits",
    description=(
        "Get recent commits for a branch (default: configured branch, usually "
        "main). limit 1-100; optional since/until ISO-8601 filters. Returns "
        "sha, message summary, author/committer, date, html_url. Read-only."
    ),
)
async def github_get_commits(
    branch: str | None = None,
    limit: int = 10,
    since: str | None = None,
    until: str | None = None,
) -> dict[str, Any]:
    """Recent commits with filters."""
    try:
        async with _make_connector() as conn:
            raw = await conn.get_commits(branch=branch, limit=limit, since=since, until=until)
        commits = []
        for c in raw if isinstance(raw, list) else []:
            commit = c.get("commit") or {}
            commits.append(
                {
                    "sha": c.get("sha"),
                    "message": (commit.get("message") or "").split("\n")[0][:200],
                    "author": (commit.get("author") or {}).get("name"),
                    "author_date": (commit.get("author") or {}).get("date"),
                    "committer": (commit.get("committer") or {}).get("name"),
                    "html_url": c.get("html_url"),
                }
            )
        return {"status": "success", "commits": commits, "count": len(commits)}
    except ConnectorError as exc:
        return _err(exc)


@mcp.tool(
    name="github_get_commit_details",
    description=(
        "Get full details for a commit SHA: author, committer, message, "
        "timestamp, parents, stats and changed-file summaries (filename, "
        "status, additions, deletions - NO source code). Read-only."
    ),
)
async def github_get_commit_details(sha: str) -> dict[str, Any]:
    """Commit detail incl. changed files."""
    try:
        async with _make_connector() as conn:
            raw = await conn.get_commit_details(sha)
        commit = raw.get("commit") or {}
        return {
            "status": "success",
            "commit": {
                "sha": raw.get("sha"),
                "message": commit.get("message"),
                "author": commit.get("author"),
                "committer": commit.get("committer"),
                "html_url": raw.get("html_url"),
                "parents": raw.get("parents") or [],
                "stats": raw.get("stats"),
                "files": [
                    {
                        "filename": f.get("filename"),
                        "status": f.get("status"),
                        "additions": f.get("additions"),
                        "deletions": f.get("deletions"),
                        "changes": f.get("changes"),
                    }
                    for f in (raw.get("files") or [])
                ],
            },
        }
    except ConnectorError as exc:
        return _err(exc)
