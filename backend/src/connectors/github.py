"""Async GitHub REST connector (read-only).

Uses the public GitHub API v3. Supports an optional personal access token
for higher rate limits; works unauthenticated otherwise. Never exposes the
token in responses or logs.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from src.connectors.errors import ConnectorError

_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


class GitHubUnavailableError(ConnectorError):
    """GitHub cannot be reached (connect error or timeout)."""


class GitHubQueryError(ConnectorError):
    """Invalid input to a GitHub query (bad SHA, bad limit, etc.)."""


class GitHubAPIError(ConnectorError):
    """GitHub returned an unsuccessful HTTP response."""

    def __init__(self, status_code: int, detail: str = "", rate_limited: bool = False) -> None:
        super().__init__(f"GitHub API returned HTTP {status_code}")
        self.status_code = status_code
        self.detail = detail
        self.rate_limited = rate_limited


class GitHubConnector:
    """Async read-only client for the GitHub REST API."""

    def __init__(
        self,
        api_url: str = "https://api.github.com",
        owner: str = "",
        repo: str = "",
        branch: str = "main",
        token: str = "",
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._owner = owner
        self._repo = repo
        self._branch = branch
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "OpsPilot/0.1",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.AsyncClient(
            base_url=self._api_url,
            headers=headers,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "GitHubConnector":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    async def health_check(self) -> dict[str, Any]:
        """Check GitHub API availability AND repository accessibility.

        Returns structured health; never raises on connectivity problems.
        """
        started = time.perf_counter()
        try:
            resp = await self._client.get(f"/repos/{self._owner}/{self._repo}")
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            reachable = resp.status_code == 200
            return {
                "reachable": reachable,
                "status_code": resp.status_code,
                "latency_ms": latency_ms,
                "detail": "ok" if reachable else f"repo check returned HTTP {resp.status_code}",
                "repository_accessible": reachable,
            }
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException, httpx.HTTPError) as exc:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            return {
                "reachable": False,
                "status_code": None,
                "latency_ms": latency_ms,
                "detail": type(exc).__name__,
                "repository_accessible": False,
            }

    # ------------------------------------------------------------------
    # Repository
    # ------------------------------------------------------------------
    async def get_repository(self) -> dict[str, Any]:
        """GET /repos/{owner}/{repo} - repository metadata."""
        return await self._get_json(f"/repos/{self._owner}/{self._repo}")

    # ------------------------------------------------------------------
    # Commits
    # ------------------------------------------------------------------
    async def get_commits(
        self,
        branch: str | None = None,
        limit: int = 10,
        since: str | None = None,
        until: str | None = None,
    ) -> list[dict[str, Any]]:
        """GET /repos/{owner}/{repo}/commits - recent commits.

        Args:
            branch: Branch/ref to list commits for (default: configured branch).
            limit: Max commits, 1-100.
            since: ISO-8601 timestamp - only commits after this.
            until: ISO-8601 timestamp - only commits before this.
        """
        if not (1 <= limit <= 100):
            raise GitHubQueryError("limit must be between 1 and 100")
        params: dict[str, Any] = {"per_page": limit}
        sha = branch or self._branch
        if sha:
            params["sha"] = sha
        if since:
            params["since"] = since
        if until:
            params["until"] = until
        return await self._get_json(
            f"/repos/{self._owner}/{self._repo}/commits", params=params
        )

    async def get_latest_commit(self, branch: str | None = None) -> dict[str, Any]:
        """Most recent commit on the configured (or given) branch."""
        commits = await self.get_commits(branch=branch, limit=1)
        if not commits:
            raise GitHubQueryError("no commits found for branch")
        return commits[0]

    async def get_commit_details(self, sha: str) -> dict[str, Any]:
        """GET /repos/{owner}/{repo}/commits/{sha} - full commit detail.

        Includes changed-file summaries (filenames/status/counts only -
        no source content is retrieved or executed).
        """
        if not _SHA_RE.match(sha):
            raise GitHubQueryError(f"invalid commit SHA: {sha!r}")
        return await self._get_json(f"/repos/{self._owner}/{self._repo}/commits/{sha}")

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            resp = await self._client.get(path, params=params)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.TimeoutException) as exc:
            raise GitHubUnavailableError("GitHub is unreachable or timed out") from exc
        except httpx.HTTPError as exc:
            raise GitHubUnavailableError("GitHub request failed") from exc

        if resp.status_code in (401, 403, 429):
            rate_limited = resp.status_code == 429 or (
                resp.status_code == 403
                and resp.headers.get("x-ratelimit-remaining") == "0"
            )
            detail = ""
            try:
                detail = str(resp.json().get("message", ""))[:200]
            except Exception:
                detail = resp.text[:200]
            raise GitHubAPIError(resp.status_code, detail, rate_limited=rate_limited)

        if resp.status_code != 200:
            detail = ""
            try:
                detail = str(resp.json().get("message", ""))[:200]
            except Exception:
                detail = resp.text[:200]
            raise GitHubAPIError(resp.status_code, detail)

        try:
            return resp.json()
        except ValueError as exc:
            raise GitHubAPIError(resp.status_code, "invalid JSON response") from exc
