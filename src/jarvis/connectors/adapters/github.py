"""GitHub REST connector tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.adapters._common import (
    _SAFE_REPO_RE,
    _SAFE_SLUG_RE,
    _lookup_secret,
    resolve_http_factory,
    sanitize_untrusted_text,
)
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult


class GitHubListReposArgs(BaseModel):
    owner: str | None = Field(
        default=None,
        description=(
            "Optional GitHub username; omits to list the authenticated user's repositories."
        ),
    )
    per_page: int = Field(default=20, ge=1, le=50)


class GitHubListReposTool(BaseTool):
    name = "conn_github_list_repos"
    description = (
        "List GitHub repositories for the connected account or a specified user (`Tier 1 SAFE`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GitHubListReposArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GitHubListReposArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "GITHUB_TOKEN")
        if not token:
            return ToolResult(
                success=False, error="GITHUB_TOKEN not configured in DPAPI secrets or .env."
            )
        if args.owner and not _SAFE_SLUG_RE.match(args.owner.strip()):
            return ToolResult(success=False, error="Invalid GitHub owner username.")
        url = (
            f"https://api.github.com/users/{args.owner.strip()}/repos"
            if args.owner
            else "https://api.github.com/user/repos"
        )
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    url,
                    params={"per_page": args.per_page, "sort": "updated"},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"GitHub API returned HTTP {resp.status_code}."
                )
            repos = [
                {
                    "full_name": sanitize_untrusted_text(str(r.get("full_name", "")), max_len=160),
                    "private": bool(r.get("private", False)),
                    "stars": int(r.get("stargazers_count", 0)),
                    "description": sanitize_untrusted_text(
                        str(r.get("description") or ""), max_len=240
                    ),
                    "url": sanitize_untrusted_text(str(r.get("html_url", "")), max_len=300),
                }
                for r in (resp.json() if isinstance(resp.json(), list) else [])[: args.per_page]
            ]
            return ToolResult(success=True, data={"count": len(repos), "repos": repos})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GitHubListIssuesArgs(BaseModel):
    repo: str = Field(..., description="Repository slug in 'owner/name' format.")
    state: Literal["open", "closed", "all"] = "open"
    per_page: int = Field(default=20, ge=1, le=50)


class GitHubListIssuesTool(BaseTool):
    name = "conn_github_list_issues"
    description = "List issues/PRs in a GitHub repository (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GitHubListIssuesArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GitHubListIssuesArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "GITHUB_TOKEN")
        if not token:
            return ToolResult(success=False, error="GITHUB_TOKEN not configured.")
        repo = args.repo.strip()
        if not _SAFE_REPO_RE.match(repo):
            return ToolResult(success=False, error="Repository must be in 'owner/repo' format.")
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    f"https://api.github.com/repos/{repo}/issues",
                    params={"state": args.state, "per_page": args.per_page},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"GitHub API returned HTTP {resp.status_code}."
                )
            issues = [
                {
                    "number": int(it.get("number", 0)),
                    "title": sanitize_untrusted_text(str(it.get("title", "")), max_len=240),
                    "state": str(it.get("state", "")),
                    "is_pr": "pull_request" in it,
                    "url": sanitize_untrusted_text(str(it.get("html_url", "")), max_len=300),
                }
                for it in (resp.json() if isinstance(resp.json(), list) else [])[: args.per_page]
            ]
            return ToolResult(
                success=True, data={"repo": repo, "count": len(issues), "issues": issues}
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GitHubCreateIssueArgs(BaseModel):
    repo: str = Field(..., description="Repository slug in 'owner/name' format.")
    title: str = Field(..., min_length=1, max_length=256)
    body: str = Field(default="", max_length=8000)
    labels: list[str] = Field(default_factory=list, max_length=10)


class GitHubCreateIssueTool(BaseTool):
    name = "conn_github_create_issue"
    description = "Create a new GitHub issue inside a repository (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GitHubCreateIssueArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GitHubCreateIssueArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "GITHUB_TOKEN")
        if not token:
            return ToolResult(success=False, error="GITHUB_TOKEN not configured.")
        repo = args.repo.strip()
        if not _SAFE_REPO_RE.match(repo):
            return ToolResult(success=False, error="Repository must be in 'owner/repo' format.")
        payload: dict[str, Any] = {"title": args.title.strip(), "body": args.body}
        if args.labels:
            payload["labels"] = args.labels
        try:
            async with self._http_factory() as client:
                resp = await client.post(
                    f"https://api.github.com/repos/{repo}/issues",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"GitHub API returned HTTP {resp.status_code}."
                )
            data = resp.json()
            return ToolResult(
                success=True,
                data={
                    "repo": repo,
                    "number": int(data.get("number", 0)),
                    "title": sanitize_untrusted_text(str(data.get("title", "")), max_len=240),
                    "url": sanitize_untrusted_text(str(data.get("html_url", "")), max_len=300),
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GitHubNotificationsArgs(BaseModel):
    all_notifications: bool = False
    per_page: int = Field(default=20, ge=1, le=50)


class GitHubNotificationsTool(BaseTool):
    name = "conn_github_notifications"
    description = "Read unread or recent GitHub notifications (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GitHubNotificationsArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or resolve_http_factory()

    async def execute(self, args: GitHubNotificationsArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "GITHUB_TOKEN")
        if not token:
            return ToolResult(success=False, error="GITHUB_TOKEN not configured.")
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    "https://api.github.com/notifications",
                    params={"all": str(args.all_notifications).lower(), "per_page": args.per_page},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"GitHub API returned HTTP {resp.status_code}."
                )
            notes = [
                {
                    "reason": str(n.get("reason", "")),
                    "unread": bool(n.get("unread", False)),
                    "repo": sanitize_untrusted_text(
                        str((n.get("repository") or {}).get("full_name", "")), max_len=160
                    ),
                    "title": sanitize_untrusted_text(
                        str((n.get("subject") or {}).get("title", "")), max_len=240
                    ),
                }
                for n in (resp.json() if isinstance(resp.json(), list) else [])[: args.per_page]
            ]
            return ToolResult(success=True, data={"count": len(notes), "notifications": notes})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))
