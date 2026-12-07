"""Tests for the GitHub connector using mocked HTTP transports."""

import httpx
import pytest

from src.connectors.github import (
    GitHubAPIError,
    GitHubConnector,
    GitHubQueryError,
    GitHubUnavailableError,
)

BASE = "https://api.github.com"
OWNER, REPO, BRANCH = "Jahnvi-225", "FirstLight", "main"
SHA = "e80a8fe" + "0" * 33


def make_connector(handler, token: str = "") -> GitHubConnector:
    transport = httpx.MockTransport(handler)
    return GitHubConnector(
        api_url=BASE, owner=OWNER, repo=REPO, branch=BRANCH,
        token=token, timeout_seconds=2.0, transport=transport,
    )


REPO_PAYLOAD = {
    "name": "FirstLight",
    "full_name": "Jahnvi-225/FirstLight",
    "default_branch": "main",
    "private": False,
    "html_url": "https://github.com/Jahnvi-225/FirstLight",
    "description": "demo",
    "pushed_at": "2026-12-07T00:00:00Z",
}

COMMIT_LIST = [
    {
        "sha": SHA,
        "commit": {
            "message": "Added payment related endpoints\n\nbody",
            "author": {"name": "Jahnvi", "email": "j@x.com", "date": "2026-12-07T10:00:00Z"},
            "committer": {"name": "Jahnvi", "email": "j@x.com", "date": "2026-12-07T10:00:00Z"},
        },
        "author": {"login": "Jahnvi-225"},
        "committer": {"login": "Jahnvi-225"},
        "html_url": "https://github.com/x/commit/" + SHA,
        "parents": [{"sha": "abc"}],
    }
]

COMMIT_DETAIL = dict(COMMIT_LIST[0])
COMMIT_DETAIL["files"] = [
    {"filename": "src/payments.ts", "status": "added", "additions": 50, "deletions": 0, "changes": 50}
]
COMMIT_DETAIL["stats"] = {"total": 50, "additions": 50, "deletions": 0}


# ---------------------------------------------------------------------------
# health_check
# ---------------------------------------------------------------------------
async def test_health_check_success():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/repos/{OWNER}/{REPO}"
        return httpx.Response(200, json=REPO_PAYLOAD)

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is True
    assert result["repository_accessible"] is True


async def test_health_check_repo_not_found():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is False
    assert result["repository_accessible"] is False
    assert result["status_code"] == 404


async def test_health_check_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    async with make_connector(handler) as conn:
        result = await conn.health_check()

    assert result["reachable"] is False
    assert result["status_code"] is None


# ---------------------------------------------------------------------------
# repository
# ---------------------------------------------------------------------------
async def test_get_repository():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=REPO_PAYLOAD)

    async with make_connector(handler) as conn:
        repo = await conn.get_repository()

    assert repo["full_name"] == "Jahnvi-225/FirstLight"
    assert repo["default_branch"] == "main"
    assert repo["private"] is False


async def test_get_repository_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError) as exc_info:
            await conn.get_repository()

    assert exc_info.value.status_code == 404


# ---------------------------------------------------------------------------
# commits
# ---------------------------------------------------------------------------
async def test_get_commits_defaults_to_main():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json=COMMIT_LIST)

    async with make_connector(handler) as conn:
        commits = await conn.get_commits(limit=5)

    assert captured["params"]["sha"] == "main"
    assert captured["params"]["per_page"] == "5"
    assert len(commits) == 1


async def test_get_commits_with_filters():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["params"] = dict(request.url.params)
        return httpx.Response(200, json=[])

    async with make_connector(handler) as conn:
        await conn.get_commits(branch="dev", limit=10, since="2026-01-01T00:00:00Z", until="2026-02-01T00:00:00Z")

    assert captured["params"]["sha"] == "dev"
    assert captured["params"]["since"] == "2026-01-01T00:00:00Z"
    assert captured["params"]["until"] == "2026-02-01T00:00:00Z"


async def test_get_commits_limit_validation():
    async with make_connector(lambda r: httpx.Response(200, json=[])) as conn:
        with pytest.raises(GitHubQueryError):
            await conn.get_commits(limit=0)
        with pytest.raises(GitHubQueryError):
            await conn.get_commits(limit=101)


async def test_get_latest_commit():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=COMMIT_LIST)

    async with make_connector(handler) as conn:
        commit = await conn.get_latest_commit()

    assert commit["sha"] == SHA


async def test_get_latest_commit_empty():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubQueryError):
            await conn.get_latest_commit()


async def test_get_commit_details():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/repos/{OWNER}/{REPO}/commits/{SHA}"
        return httpx.Response(200, json=COMMIT_DETAIL)

    async with make_connector(handler) as conn:
        detail = await conn.get_commit_details(SHA)

    assert detail["files"][0]["filename"] == "src/payments.ts"
    assert detail["stats"]["additions"] == 50


async def test_get_commit_details_invalid_sha():
    async with make_connector(lambda r: httpx.Response(200)) as conn:
        with pytest.raises(GitHubQueryError):
            await conn.get_commit_details("not-a-sha!!")
        with pytest.raises(GitHubQueryError):
            await conn.get_commit_details("abc")  # too short


async def test_get_commit_details_404():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "No commit found"})

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError) as exc_info:
            await conn.get_commit_details(SHA)

    assert exc_info.value.status_code == 404


# ---------------------------------------------------------------------------
# errors / auth / rate limit
# ---------------------------------------------------------------------------
async def test_unauthorized_401():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Bad credentials"})

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError) as exc_info:
            await conn.get_repository()

    assert exc_info.value.status_code == 401


async def test_rate_limit_429():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"message": "rate limit"}, headers={"x-ratelimit-remaining": "0"})

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError) as exc_info:
            await conn.get_commits()

    assert exc_info.value.rate_limited is True


async def test_forbidden_rate_limit_403():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "rate limit"}, headers={"x-ratelimit-remaining": "0"})

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError) as exc_info:
            await conn.get_commits()

    assert exc_info.value.rate_limited is True


async def test_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubUnavailableError):
            await conn.get_repository()


async def test_malformed_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>oops</html>")

    async with make_connector(handler) as conn:
        with pytest.raises(GitHubAPIError):
            await conn.get_repository()


# ---------------------------------------------------------------------------
# token behavior
# ---------------------------------------------------------------------------
async def test_token_sent_when_configured():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=REPO_PAYLOAD)

    async with make_connector(handler, token="ghp_secret") as conn:
        await conn.get_repository()

    assert seen["auth"] == "Bearer ghp_secret"


async def test_no_token_no_auth_header():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=REPO_PAYLOAD)

    async with make_connector(handler, token="") as conn:
        await conn.get_repository()

    assert seen["auth"] is None
