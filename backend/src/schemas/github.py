"""Pydantic schemas for the GitHub connector."""

from typing import Any

from pydantic import BaseModel, Field


class GitHubHealthResponse(BaseModel):
    """GitHub connector reachability + repo accessibility."""

    connector: str = "github"
    reachable: bool
    status_code: int | None = None
    latency_ms: float | None = None
    detail: str | None = None
    repository_accessible: bool | None = None


class GitHubCommitAuthor(BaseModel):
    """Author/committer identity from a commit."""

    name: str | None = None
    email: str | None = None
    date: str | None = None
    login: str | None = None


class GitHubCommit(BaseModel):
    """Summary of a commit (list endpoint shape)."""

    sha: str
    message: str | None = None
    author: GitHubCommitAuthor | None = None
    committer: GitHubCommitAuthor | None = None
    html_url: str | None = None
    parents: list[dict[str, Any]] = Field(default_factory=list)


class GitHubChangedFile(BaseModel):
    """A file changed by a commit (metadata only, no content)."""

    filename: str | None = None
    status: str | None = None
    additions: int | None = None
    deletions: int | None = None
    changes: int | None = None


class GitHubCommitDetails(GitHubCommit):
    """Full commit detail including changed-file summaries."""

    stats: dict[str, Any] | None = None
    files: list[GitHubChangedFile] = Field(default_factory=list)


class GitHubRepositoryResponse(BaseModel):
    """Repository metadata."""

    name: str | None = None
    full_name: str | None = None
    default_branch: str | None = None
    private: bool | None = None
    html_url: str | None = None
    description: str | None = None
    pushed_at: str | None = None


class GitHubCommitsResponse(BaseModel):
    """List of commits."""

    commits: list[GitHubCommit] = Field(default_factory=list)
    count: int = 0
