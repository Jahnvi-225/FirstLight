"""GitHub connector endpoints (read-only)."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from src.config.settings import Settings, get_settings
from src.connectors.errors import ConnectorError
from src.connectors.github import (
    GitHubAPIError,
    GitHubConnector,
    GitHubQueryError,
    GitHubUnavailableError,
)
from src.schemas.github import (
    GitHubChangedFile,
    GitHubCommit,
    GitHubCommitAuthor,
    GitHubCommitDetails,
    GitHubCommitsResponse,
    GitHubHealthResponse,
    GitHubRepositoryResponse,
)
from src.schemas.monitoring import ConnectorHealthResponse
from src.api.deps import require_admin

router = APIRouter(prefix="/api/v1", tags=["github"], dependencies=[Depends(require_admin)])


def get_github_connector(settings: Settings = Depends(get_settings)) -> GitHubConnector:
    """Dependency: build a GitHub connector from settings."""
    return GitHubConnector(
        api_url=settings.github_api_url,
        owner=settings.github_repo_owner,
        repo=settings.github_repo_name,
        branch=settings.github_branch,
        token=settings.github_token,
        timeout_seconds=settings.http_timeout_seconds,
    )


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def _map_connector_error(exc: ConnectorError) -> JSONResponse:
    if isinstance(exc, GitHubQueryError):
        return _error(400, "INVALID_QUERY", str(exc))
    if isinstance(exc, GitHubAPIError):
        if exc.rate_limited or exc.status_code == 429:
            return _error(429, "RATE_LIMITED", "GitHub API rate limit exceeded")
        if 400 <= exc.status_code < 500:
            code = "NOT_FOUND" if exc.status_code == 404 else "GITHUB_API_ERROR"
            return _error(exc.status_code, code, str(exc))
        return _error(502, "GITHUB_API_ERROR", "GitHub returned an error")
    if isinstance(exc, GitHubUnavailableError):
        return _error(502, "GITHUB_UNAVAILABLE", "GitHub is unreachable")
    return _error(502, "CONNECTOR_ERROR", "Connector request failed")


# ---------------------------------------------------------------------------
# Payload normalization (GitHub API shape -> our schemas)
# ---------------------------------------------------------------------------
def _person(raw: dict[str, Any] | None, login: str | None = None) -> GitHubCommitAuthor | None:
    if raw is None and login is None:
        return None
    raw = raw or {}
    return GitHubCommitAuthor(
        name=raw.get("name"),
        email=raw.get("email"),
        date=raw.get("date"),
        login=login,
    )


def _to_commit(raw: dict[str, Any]) -> GitHubCommit:
    commit = raw.get("commit") or {}
    return GitHubCommit(
        sha=raw.get("sha", ""),
        message=(commit.get("message") or "").split("\n")[0][:200],
        author=_person(commit.get("author"), (raw.get("author") or {}).get("login")),
        committer=_person(commit.get("committer"), (raw.get("committer") or {}).get("login")),
        html_url=raw.get("html_url"),
        parents=raw.get("parents") or [],
    )


def _to_commit_details(raw: dict[str, Any]) -> GitHubCommitDetails:
    base = _to_commit(raw)
    files = [
        GitHubChangedFile(
            filename=f.get("filename"),
            status=f.get("status"),
            additions=f.get("additions"),
            deletions=f.get("deletions"),
            changes=f.get("changes"),
        )
        for f in (raw.get("files") or [])
    ]
    return GitHubCommitDetails(**base.model_dump(), stats=raw.get("stats"), files=files)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/connectors/github/health", response_model=ConnectorHealthResponse)
async def github_connector_health(
    connector: GitHubConnector = Depends(get_github_connector),
) -> ConnectorHealthResponse | JSONResponse:
    """Check GitHub API availability and repository accessibility."""
    try:
        result = await connector.health_check()
        return ConnectorHealthResponse(
            connector="github",
            reachable=result["reachable"],
            status_code=result["status_code"],
            latency_ms=result["latency_ms"],
            detail=result["detail"],
        )
    finally:
        await connector.aclose()


@router.get("/github/repository", response_model=None)
async def github_repository(
    connector: GitHubConnector = Depends(get_github_connector),
) -> GitHubRepositoryResponse | JSONResponse:
    """Repository metadata: name, default branch, visibility."""
    try:
        raw = await connector.get_repository()
        return GitHubRepositoryResponse(
            name=raw.get("name"),
            full_name=raw.get("full_name"),
            default_branch=raw.get("default_branch"),
            private=raw.get("private"),
            html_url=raw.get("html_url"),
            description=raw.get("description"),
            pushed_at=raw.get("pushed_at"),
        )
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/github/commits", response_model=None)
async def github_commits(
    branch: str | None = Query(default=None, description="Branch/ref (default: configured branch)"),
    limit: int = Query(default=10, ge=1, le=100),
    since: str | None = Query(default=None, description="ISO-8601 timestamp"),
    until: str | None = Query(default=None, description="ISO-8601 timestamp"),
    connector: GitHubConnector = Depends(get_github_connector),
) -> GitHubCommitsResponse | JSONResponse:
    """Recent commits for a branch."""
    try:
        raw = await connector.get_commits(branch=branch, limit=limit, since=since, until=until)
        commits = [_to_commit(c) for c in raw] if isinstance(raw, list) else []
        return GitHubCommitsResponse(commits=commits, count=len(commits))
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/github/commits/latest", response_model=None)
async def github_latest_commit(
    branch: str | None = Query(default=None),
    connector: GitHubConnector = Depends(get_github_connector),
) -> GitHubCommit | JSONResponse:
    """Most recent commit on the configured branch."""
    try:
        raw = await connector.get_latest_commit(branch=branch)
        return _to_commit(raw)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()


@router.get("/github/commits/{sha}", response_model=None)
async def github_commit_details(
    sha: str,
    connector: GitHubConnector = Depends(get_github_connector),
) -> GitHubCommitDetails | JSONResponse:
    """Full commit detail incl. changed-file summaries (no source content)."""
    try:
        raw = await connector.get_commit_details(sha)
        return _to_commit_details(raw)
    except ConnectorError as exc:
        return _map_connector_error(exc)
    finally:
        await connector.aclose()
