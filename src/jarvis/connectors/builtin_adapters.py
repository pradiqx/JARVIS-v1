"""Native Python REST connector tools (GitHub, Telegram, Notion, Webhooks, Google Workspace)."""

from __future__ import annotations

import base64
import contextlib
import mimetypes
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis.config.logging_setup import redact_text
from jarvis.config.settings import JarvisSettings
from jarvis.connectors.gmail_imap import ImapSmtpGmailBackend, strip_html_text
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.mcp_client.config import load_env_lookup
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.base import sanitize_untrusted_text as escape_delimiter_tags
from jarvis.tools.builtin.web_tools import (
    sanitize_bounded_text as sanitize_untrusted_text,
)
from jarvis.tools.builtin.web_tools import (
    verify_http_url_safety,
)

_SAFE_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SAFE_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_NOTION_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_SAFE_CAL_ID_RE = re.compile(r"^[A-Za-z0-9_.@+-]{1,120}$")


def _lookup_secret(settings: JarvisSettings, key: str) -> str | None:
    val = load_env_lookup(settings.env_file_path, dpapi_path=settings.secrets_dpapi_path).get(key)
    return val.strip() if val and val.strip() else None


def _default_http_factory(timeout: float = 20.0) -> Callable[[], httpx.AsyncClient]:
    return lambda: httpx.AsyncClient(timeout=timeout, follow_redirects=False)


# ---------------------------------------------------------------------------
# GitHub Connector Tools
# ---------------------------------------------------------------------------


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
        self._http_factory = http_client_factory or _default_http_factory()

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
        self._http_factory = http_client_factory or _default_http_factory()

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
        self._http_factory = http_client_factory or _default_http_factory()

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
        self._http_factory = http_client_factory or _default_http_factory()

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


# ---------------------------------------------------------------------------
# Telegram Bot Connector Tools
# ---------------------------------------------------------------------------


class TelegramGetUpdatesArgs(BaseModel):
    limit: int = Field(default=10, ge=1, le=50)
    offset: int | None = None


class TelegramGetUpdatesTool(BaseTool):
    name = "conn_telegram_get_updates"
    description = "Fetch recent incoming Telegram Bot updates/messages (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = TelegramGetUpdatesArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: TelegramGetUpdatesArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "TELEGRAM_BOT_TOKEN")
        if not token:
            return ToolResult(success=False, error="TELEGRAM_BOT_TOKEN not configured.")
        params: dict[str, Any] = {"limit": args.limit}
        if args.offset is not None:
            params["offset"] = args.offset
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    f"https://api.telegram.org/bot{token}/getUpdates",
                    params=params,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Telegram API returned HTTP {resp.status_code}."
                )
            body = resp.json()
            updates = []
            for upd in (body.get("result") or [])[: args.limit]:
                msg = upd.get("message") or upd.get("edited_message") or {}
                chat = msg.get("chat") or {}
                updates.append(
                    {
                        "update_id": upd.get("update_id"),
                        "chat_id": str(chat.get("id", "")),
                        "sender": sanitize_untrusted_text(
                            str((msg.get("from") or {}).get("username", "")), max_len=100
                        ),
                        "text": sanitize_untrusted_text(str(msg.get("text", "")), max_len=1000),
                    }
                )
            return ToolResult(success=True, data={"count": len(updates), "updates": updates})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class TelegramSendMessageArgs(BaseModel):
    text: str = Field(..., min_length=1, max_length=4096)
    chat_id: str | None = Field(
        default=None,
        description="Target Telegram chat ID (uses TELEGRAM_CHAT_ID default if omitted).",
    )


class TelegramSendMessageTool(BaseTool):
    name = "conn_telegram_send_message"
    description = "Send a message via your configured Telegram Bot (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = TelegramSendMessageArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: TelegramSendMessageArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "TELEGRAM_BOT_TOKEN")
        if not token:
            return ToolResult(success=False, error="TELEGRAM_BOT_TOKEN not configured.")
        chat_id = (args.chat_id or _lookup_secret(self._settings, "TELEGRAM_CHAT_ID") or "").strip()
        if not chat_id:
            return ToolResult(
                success=False,
                error="Provide chat_id or configure default TELEGRAM_CHAT_ID in Gallery.",
            )
        try:
            async with self._http_factory() as client:
                resp = await client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": args.text},
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Telegram API returned HTTP {resp.status_code}."
                )
            body = resp.json()
            msg = body.get("result") or {}
            return ToolResult(
                success=True,
                data={
                    "ok": bool(body.get("ok")),
                    "message_id": msg.get("message_id"),
                    "chat_id": chat_id,
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


# ---------------------------------------------------------------------------
# Notion Connector Tools
# ---------------------------------------------------------------------------

_NOTION_VERSION = "2022-06-28"


class NotionSearchArgs(BaseModel):
    query: str = Field(default="", max_length=300)
    page_size: int = Field(default=10, ge=1, le=50)


class NotionSearchTool(BaseTool):
    name = "conn_notion_search"
    description = (
        "Search Notion pages and databases accessible to your integration (`Tier 1 SAFE`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = NotionSearchArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: NotionSearchArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        try:
            async with self._http_factory() as client:
                resp = await client.post(
                    "https://api.notion.com/v1/search",
                    json={"query": args.query, "page_size": args.page_size},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            results = []
            for item in (resp.json().get("results") or [])[: args.page_size]:
                results.append(
                    {
                        "id": str(item.get("id", "")),
                        "object": str(item.get("object", "")),
                        "url": sanitize_untrusted_text(str(item.get("url", "")), max_len=300),
                    }
                )
            return ToolResult(success=True, data={"count": len(results), "results": results})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class NotionReadPageArgs(BaseModel):
    page_id: str = Field(..., description="Notion page or block UUID.")


class NotionReadPageTool(BaseTool):
    name = "conn_notion_read_page"
    description = "Read children text blocks from a Notion page (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = NotionReadPageArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: NotionReadPageArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        pid = args.page_id.strip()
        if not _SAFE_NOTION_ID_RE.match(pid):
            return ToolResult(success=False, error="Invalid Notion page_id format.")
        try:
            async with self._http_factory() as client:
                resp = await client.get(
                    f"https://api.notion.com/v1/blocks/{pid}/children",
                    params={"page_size": 50},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            lines: list[str] = []
            for blk in resp.json().get("results") or []:
                btype = str(blk.get("type", ""))
                bobj = blk.get(btype) or {}
                rich = bobj.get("rich_text") or []
                txt = "".join(str(r.get("plain_text", "")) for r in rich if isinstance(r, dict))
                if txt.strip():
                    lines.append(sanitize_untrusted_text(txt, max_len=1000))
            return ToolResult(success=True, data={"page_id": pid, "blocks": lines})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class NotionAppendBlockArgs(BaseModel):
    page_id: str = Field(..., description="Target Notion page UUID.")
    text: str = Field(..., min_length=1, max_length=2000)


class NotionAppendBlockTool(BaseTool):
    name = "conn_notion_append_block"
    description = "Append a paragraph block to a Notion page (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = NotionAppendBlockArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: NotionAppendBlockArgs) -> ToolResult:
        token = _lookup_secret(self._settings, "NOTION_TOKEN")
        if not token:
            return ToolResult(success=False, error="NOTION_TOKEN not configured.")
        pid = args.page_id.strip()
        if not _SAFE_NOTION_ID_RE.match(pid):
            return ToolResult(success=False, error="Invalid Notion page_id format.")
        payload = {
            "children": [
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"type": "text", "text": {"content": args.text}}]},
                }
            ]
        }
        try:
            async with self._http_factory() as client:
                resp = await client.patch(
                    f"https://api.notion.com/v1/blocks/{pid}/children",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Notion-Version": _NOTION_VERSION,
                    },
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Notion API returned HTTP {resp.status_code}."
                )
            return ToolResult(success=True, data={"page_id": pid, "appended": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


# ---------------------------------------------------------------------------
# Discord & Slack Incoming Webhook Tools
# ---------------------------------------------------------------------------


class DiscordWebhookArgs(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    username: str | None = Field(default=None, max_length=80)


class DiscordSendWebhookTool(BaseTool):
    name = "conn_discord_send_webhook"
    description = "Post a message to your configured Discord Webhook URL (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = DiscordWebhookArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: DiscordWebhookArgs) -> ToolResult:
        url = _lookup_secret(self._settings, "DISCORD_WEBHOOK_URL")
        if not url:
            return ToolResult(success=False, error="DISCORD_WEBHOOK_URL not configured.")
        try:
            err = await verify_http_url_safety(url, allow_local=False)
            if err is not None:
                return ToolResult(success=False, error=err)
            payload: dict[str, Any] = {"content": args.content}
            if args.username:
                payload["username"] = args.username
            async with self._http_factory() as client:
                resp = await client.post(url, json=payload)
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Discord webhook returned HTTP {resp.status_code}."
                )
            return ToolResult(success=True, data={"status_code": resp.status_code, "sent": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class SlackWebhookArgs(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class SlackSendWebhookTool(BaseTool):
    name = "conn_slack_send_webhook"
    description = "Post a message to your configured Slack Incoming Webhook URL (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = SlackWebhookArgs
    untrusted_external_output = True

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._settings = settings
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: SlackWebhookArgs) -> ToolResult:
        url = _lookup_secret(self._settings, "SLACK_WEBHOOK_URL")
        if not url:
            return ToolResult(success=False, error="SLACK_WEBHOOK_URL not configured.")
        try:
            err = await verify_http_url_safety(url, allow_local=False)
            if err is not None:
                return ToolResult(success=False, error=err)
            async with self._http_factory() as client:
                resp = await client.post(url, json={"text": args.text})
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Slack webhook returned HTTP {resp.status_code}."
                )
            return ToolResult(success=True, data={"status_code": resp.status_code, "sent": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


# ---------------------------------------------------------------------------
# Google Workspace Connector Tools (Gmail + Google Calendar via PKCE OAuth2)
# ---------------------------------------------------------------------------


async def _google_request(
    oauth: GoogleOAuthManager,
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    token = await oauth.get_valid_access_token()
    resp = await client.request(
        method,
        url,
        params=params,
        json=json_body,
        headers={"Authorization": f"Bearer {token}"},
    )
    if resp.status_code == 401 and oauth.is_connected():
        with contextlib.suppress(Exception):
            refreshed = await oauth.refresh_access_token()
            resp = await client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {refreshed}"},
            )
    return resp


_BLOCKED_DOWNLOAD_EXTS = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".ps1",
        ".vbs",
        ".js",
        ".jse",
        ".msi",
        ".scr",
        ".dll",
        ".com",
        ".pif",
        ".lnk",
        ".hta",
    }
)
_SAFE_GOOGLE_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,200}$")


def _clean_external(text: str, *, max_len: int = 8000) -> str:
    """Redact secrets, bound length, and escape delimiter tags on external workspace data."""
    if not text:
        return ""
    return escape_delimiter_tags(sanitize_untrusted_text(redact_text(text), max_len=max_len))


def _check_single_line(value: str, field_name: str) -> str | None:
    if any(ch in value for ch in ("\r", "\n")):
        return f"Blocked newline characters in '{field_name}'."
    return None


def _validate_download_filename_and_path(filename: str, save_path: str) -> str | None:
    for candidate in (filename, save_path):
        clean = candidate.strip()
        if not clean:
            continue
        suffix = Path(clean).suffix.lower()
        if suffix in _BLOCKED_DOWNLOAD_EXTS:
            return f"Blocked potentially dangerous file extension '{suffix}'."
    return None


def _resolve_gmail_transport(
    oauth: GoogleOAuthManager, message_id: str = ""
) -> Literal["oauth", "imap"]:
    if message_id.strip().startswith("imap:"):
        if oauth.has_app_password():
            return "imap"
        raise PermissionError("Message ID belongs to an IMAP App Password session.")
    if oauth.is_connected():
        return "oauth"
    if oauth.has_app_password():
        return "imap"
    raise PermissionError(
        "Gmail not connected. Set GMAIL_APP_PASSWORD or complete Google OAuth2 sign-in."
    )


def _decode_b64url(raw_data: str) -> bytes:
    if not raw_data:
        return b""
    pad = "=" * ((4 - len(raw_data) % 4) % 4)
    return base64.urlsafe_b64decode(raw_data + pad)


def _extract_gmail_rest_body_and_attachments(
    payload: dict[str, Any],
) -> tuple[str, list[dict[str, Any]]]:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[dict[str, Any]] = []

    def _walk(node: dict[str, Any]) -> None:
        fname = str(node.get("filename") or "").strip()
        body_obj = node.get("body") or {}
        att_id = str(body_obj.get("attachmentId") or "").strip()
        mime = str(node.get("mimeType") or "").lower()
        raw_b64 = str(body_obj.get("data") or "")
        if fname or att_id:
            attachments.append(
                {
                    "filename": _clean_external(fname or "attachment.bin", max_len=140),
                    "mime_type": mime,
                    "size_bytes": int(body_obj.get("size") or 0),
                    "attachment_id": att_id,
                }
            )
        elif mime == "text/plain" and raw_b64:
            with contextlib.suppress(Exception):
                plain_parts.append(_decode_b64url(raw_b64).decode("utf-8", errors="replace"))
        elif mime == "text/html" and raw_b64:
            with contextlib.suppress(Exception):
                html_parts.append(_decode_b64url(raw_b64).decode("utf-8", errors="replace"))
        for child in node.get("parts") or []:
            if isinstance(child, dict):
                _walk(child)

    if isinstance(payload, dict):
        _walk(payload)

    if plain_parts:
        text = _clean_external("\n".join(plain_parts).strip(), max_len=8000)
    elif html_parts:
        text = escape_delimiter_tags(strip_html_text("\n".join(html_parts), max_len=8000))
    else:
        text = ""
    return text, attachments


def _build_mime_email(
    *,
    to: str,
    subject: str,
    body: str,
    cc: str = "",
    bcc: str = "",
    reply_to_message_id: str = "",
    attachments: list[str] | None = None,
) -> EmailMessage:
    msg = EmailMessage()
    if to.strip():
        msg["To"] = to.strip()
    if cc.strip():
        msg["Cc"] = cc.strip()
    if bcc.strip():
        msg["Bcc"] = bcc.strip()
    msg["Subject"] = (subject or "(No subject)").strip()
    if reply_to_message_id.strip():
        msg["In-Reply-To"] = reply_to_message_id.strip()
        msg["References"] = reply_to_message_id.strip()
    msg.set_content(body)
    for raw_path in attachments or []:
        p = Path(raw_path).expanduser().resolve(strict=False)
        if not p.exists() or not p.is_file():
            raise FileNotFoundError(f"Attachment file not found: {p}")
        ctype, _ = mimetypes.guess_type(str(p))
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    return msg


def _format_rest_message_detail(
    detail: dict[str, Any], *, full_body: bool = False
) -> dict[str, Any]:
    payload = detail.get("payload") or {}
    headers_map = {
        str(h.get("name", "")).lower(): str(h.get("value", ""))
        for h in (payload.get("headers") or [])
    }
    label_ids = [str(lb) for lb in (detail.get("labelIds") or [])]
    body_text = ""
    attachments: list[dict[str, Any]] = []
    if full_body:
        body_text, attachments = _extract_gmail_rest_body_and_attachments(payload)
    out: dict[str, Any] = {
        "id": str(detail.get("id", "")),
        "thread_id": str(detail.get("threadId", "")),
        "message_id_header": headers_map.get("message-id", ""),
        "from": _clean_external(headers_map.get("from", ""), max_len=160),
        "to": _clean_external(headers_map.get("to", ""), max_len=240),
        "cc": _clean_external(headers_map.get("cc", ""), max_len=240),
        "subject": _clean_external(headers_map.get("subject", ""), max_len=240),
        "date": _clean_external(headers_map.get("date", ""), max_len=80),
        "snippet": _clean_external(str(detail.get("snippet", "")), max_len=300),
        "unread": "UNREAD" in label_ids,
        "starred": "STARRED" in label_ids,
        "labels": label_ids,
    }
    if full_body:
        out["body"] = body_text or out["snippet"]
        out["attachments"] = attachments
    return out


class GmailListArgs(BaseModel):
    query: str = Field(
        default="", max_length=300, description="Optional Gmail search query (e.g. 'is:unread')."
    )
    label: str = Field(
        default="INBOX",
        description="Mailbox label/folder (INBOX, UNREAD, STARRED, SENT, DRAFTS, ALL, TRASH).",
    )
    max_results: int = Field(default=10, ge=1, le=25)


class GmailListTool(BaseTool):
    name = "conn_gmail_list"
    description = "List/search emails in the connected Gmail inbox (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GmailListArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    async def execute(self, args: GmailListArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth)
            if transport == "imap":
                messages = await self._imap.list_messages(
                    query=args.query, label=args.label, max_results=args.max_results
                )
                return ToolResult(
                    success=True,
                    data={"count": len(messages), "transport": "imap", "messages": messages},
                )

            async with self._http_factory() as client:
                params: dict[str, Any] = {"maxResults": args.max_results}
                if args.query.strip():
                    params["q"] = args.query.strip()
                lbl = args.label.strip().upper()
                if lbl == "DRAFTS":
                    lbl = "DRAFT"
                if lbl and lbl != "ALL":
                    params["labelIds"] = lbl
                list_resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                    params=params,
                )
                if list_resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=f"Gmail API returned HTTP {list_resp.status_code}."
                    )
                msg_refs = (list_resp.json().get("messages") or [])[: args.max_results]
                messages: list[dict[str, Any]] = []
                for ref in msg_refs:
                    mid = str(ref.get("id", ""))
                    if not mid:
                        continue
                    det_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
                        params={
                            "format": "metadata",
                            "metadataHeaders": ["From", "Subject", "Date"],
                        },
                    )
                    if det_resp.status_code >= 400:
                        continue
                    messages.append(_format_rest_message_detail(det_resp.json(), full_body=False))
            return ToolResult(
                success=True,
                data={"count": len(messages), "transport": "oauth", "messages": messages},
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GmailReadArgs(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=200)
    include_thread: bool = Field(
        default=False, description="Also load full thread messages when supported."
    )
    save_attachment_name: str = Field(
        default="", description="Attachment filename to extract from this email."
    )
    save_path: str = Field(
        default="",
        description="Destination path inside an allowed folder when saving an attachment.",
    )


class GmailReadTool(BaseTool):
    name = "conn_gmail_read"
    description = (
        "Read a full Gmail message/thread (`Tier 1 SAFE`) or save a safe attachment "
        "inside an allowed workspace folder (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GmailReadArgs
    path_arg_names = ("save_path",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailReadArgs) -> RiskTier:
        if args.save_attachment_name.strip() or args.save_path.strip():
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GmailReadArgs) -> str | None:
        if err := _check_single_line(args.message_id, "message_id"):
            return err
        att_name = args.save_attachment_name.strip()
        save_to = args.save_path.strip()
        if bool(att_name) != bool(save_to):
            return "Provide both 'save_attachment_name' and 'save_path' to save an attachment."
        return _validate_download_filename_and_path(att_name, save_to)

    async def execute(self, args: GmailReadArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.message_id)
            att_name = args.save_attachment_name.strip()
            save_to = args.save_path.strip()

            if transport == "imap":
                detail = await self._imap.read_message(args.message_id)
                detail["body"] = escape_delimiter_tags(detail.get("body", ""))
                saved_info: dict[str, Any] | None = None
                if att_name and save_to:
                    raw = await self._imap.extract_attachment(args.message_id, att_name)
                    out_path = await self._write_bytes_async(save_to, raw)
                    saved_info = {
                        "filename": att_name,
                        "saved_path": str(out_path),
                        "bytes": len(raw),
                    }
                if saved_info:
                    detail["saved_attachment"] = saved_info
                detail["transport"] = "imap"
                return ToolResult(success=True, data=detail)

            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{args.message_id.strip()}",
                    params={"format": "full"},
                )
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=f"Gmail read returned HTTP {resp.status_code}."
                    )
                detail = _format_rest_message_detail(resp.json(), full_body=True)
                if args.include_thread and detail.get("thread_id"):
                    th_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/threads/{detail['thread_id']}",
                        params={"format": "full"},
                    )
                    if th_resp.status_code < 400:
                        detail["thread_messages"] = [
                            _format_rest_message_detail(m, full_body=True)
                            for m in (th_resp.json().get("messages") or [])[:12]
                        ]
                if att_name and save_to:
                    match = next(
                        (
                            a
                            for a in detail.get("attachments", [])
                            if str(a.get("filename", "")).lower() == att_name.lower()
                        ),
                        None,
                    )
                    if match is None or not match.get("attachment_id"):
                        return ToolResult(
                            success=False, error=f"Attachment '{att_name}' not found on message."
                        )
                    att_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        (
                            "https://gmail.googleapis.com/gmail/v1/users/me/messages/"
                            f"{args.message_id.strip()}/attachments/{match['attachment_id']}"
                        ),
                    )
                    if att_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Gmail attachment failed (HTTP {att_resp.status_code}).",
                        )
                    raw = _decode_b64url(str(att_resp.json().get("data") or ""))
                    out_path = await self._write_bytes_async(save_to, raw)
                    detail["saved_attachment"] = {
                        "filename": match["filename"],
                        "saved_path": str(out_path),
                        "bytes": len(raw),
                    }
            detail["transport"] = "oauth"
            return ToolResult(success=True, data=detail)
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))

    @staticmethod
    async def _write_bytes_async(raw_path: str, data: bytes) -> Path:
        import asyncio

        def _write() -> Path:
            out_path = Path(raw_path).expanduser().resolve(strict=False)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
            return out_path

        return await asyncio.to_thread(_write)


class GmailSendArgs(BaseModel):
    to: str = Field(..., min_length=3, max_length=500)
    subject: str = Field(..., min_length=1, max_length=240)
    body: str = Field(..., min_length=1, max_length=12000)
    cc: str = Field(default="", max_length=500)
    bcc: str = Field(default="", max_length=500)
    reply_to_message_id: str = Field(default="", max_length=200)
    thread_id: str = Field(default="", max_length=200)
    attachments: list[str] = Field(default_factory=list, max_length=5)


class GmailSendTool(BaseTool):
    name = "conn_gmail_send"
    description = "Send or reply to an email via connected Gmail account (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GmailSendArgs
    path_arg_names = ("attachments",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def validate_safety(self, args: GmailSendArgs) -> str | None:
        for fname, val in (
            ("to", args.to),
            ("cc", args.cc),
            ("bcc", args.bcc),
            ("subject", args.subject),
            ("reply_to_message_id", args.reply_to_message_id),
            ("thread_id", args.thread_id),
        ):
            if err := _check_single_line(val, fname):
                return err
        return None

    async def execute(self, args: GmailSendArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth)
            if transport == "imap":
                res = await self._imap.send_message(
                    to=args.to,
                    subject=args.subject,
                    body=args.body,
                    cc=args.cc,
                    bcc=args.bcc,
                    reply_to_message_id=args.reply_to_message_id,
                    attachments=list(args.attachments),
                )
                return ToolResult(success=True, data={**res, "transport": "imap"})

            msg = _build_mime_email(
                to=args.to,
                subject=args.subject,
                body=args.body,
                cc=args.cc,
                bcc=args.bcc,
                reply_to_message_id=args.reply_to_message_id,
                attachments=list(args.attachments),
            )
            raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            payload: dict[str, Any] = {"raw": raw_b64}
            if args.thread_id.strip():
                payload["threadId"] = args.thread_id.strip()
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "POST",
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json_body=payload,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Gmail send returned HTTP {resp.status_code}."
                )
            return ToolResult(
                success=True,
                data={"id": resp.json().get("id"), "sent": True, "transport": "oauth"},
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GmailDraftArgs(BaseModel):
    action: Literal["list", "get", "create", "update", "send", "delete"] = "list"
    draft_id: str = Field(default="", max_length=200)
    to: str = Field(default="", max_length=500)
    subject: str = Field(default="", max_length=240)
    body: str = Field(default="", max_length=12000)
    cc: str = Field(default="", max_length=500)
    bcc: str = Field(default="", max_length=500)
    max_results: int = Field(default=10, ge=1, le=25)
    attachments: list[str] = Field(default_factory=list, max_length=5)


class GmailDraftTool(BaseTool):
    name = "conn_gmail_draft"
    description = (
        "List, read, create, or update Gmail drafts (`Tier 1 SAFE`), send a draft "
        "(`Tier 2 CONFIRM`), or permanently delete a draft (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GmailDraftArgs
    path_arg_names = ("attachments",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailDraftArgs) -> RiskTier:
        if args.action == "delete":
            return RiskTier.RESTRICTED
        if args.action == "send":
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GmailDraftArgs) -> str | None:
        for fname, val in (
            ("draft_id", args.draft_id),
            ("to", args.to),
            ("cc", args.cc),
            ("bcc", args.bcc),
            ("subject", args.subject),
        ):
            if err := _check_single_line(val, fname):
                return err
        if args.action in {"get", "update", "send", "delete"} and not args.draft_id.strip():
            return f"'draft_id' is required for action '{args.action}'."
        if args.action in {"create", "update"} and not (
            args.to.strip() or args.subject.strip() or args.body.strip()
        ):
            return "Provide recipient, subject, or body when saving a draft."
        return None

    async def execute(self, args: GmailDraftArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.draft_id)
            if transport == "imap":
                if args.action == "list":
                    drafts = await self._imap.list_drafts(max_results=args.max_results)
                    return ToolResult(
                        success=True,
                        data={"count": len(drafts), "transport": "imap", "drafts": drafts},
                    )
                if args.action == "get":
                    detail = await self._imap.read_message(args.draft_id)
                    detail["body"] = escape_delimiter_tags(detail.get("body", ""))
                    return ToolResult(success=True, data={**detail, "transport": "imap"})
                if args.action in {"create", "update"}:
                    res = await self._imap.save_draft(
                        to=args.to, subject=args.subject, body=args.body, cc=args.cc, bcc=args.bcc
                    )
                    return ToolResult(success=True, data={**res, "transport": "imap"})
                if args.action == "send":
                    detail = await self._imap.read_message(args.draft_id)
                    res = await self._imap.send_message(
                        to=args.to or detail.get("to", ""),
                        subject=args.subject or detail.get("subject", ""),
                        body=args.body or detail.get("body", ""),
                        cc=args.cc or detail.get("cc", ""),
                        bcc=args.bcc,
                        attachments=list(args.attachments),
                    )
                    await self._imap.modify_message(args.draft_id, "delete")
                    return ToolResult(success=True, data={**res, "transport": "imap"})
                res = await self._imap.modify_message(args.draft_id, "delete")
                return ToolResult(success=True, data={**res, "deleted": True, "transport": "imap"})

            async with self._http_factory() as client:
                base = "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
                if args.action == "list":
                    l_resp = await _google_request(
                        self._oauth, client, "GET", base, params={"maxResults": args.max_results}
                    )
                    if l_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Gmail drafts list returned HTTP {l_resp.status_code}.",
                        )
                    items: list[dict[str, Any]] = []
                    for ref in (l_resp.json().get("drafts") or [])[: args.max_results]:
                        did = str(ref.get("id", ""))
                        if not did:
                            continue
                        d_resp = await _google_request(self._oauth, client, "GET", f"{base}/{did}")
                        if d_resp.status_code >= 400:
                            continue
                        d_json = d_resp.json()
                        msg_info = _format_rest_message_detail(
                            d_json.get("message") or {}, full_body=False
                        )
                        items.append({"draft_id": did, **msg_info})
                    return ToolResult(
                        success=True,
                        data={"count": len(items), "transport": "oauth", "drafts": items},
                    )
                if args.action == "get":
                    g_resp = await _google_request(
                        self._oauth, client, "GET", f"{base}/{args.draft_id.strip()}"
                    )
                    if g_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Gmail draft get returned HTTP {g_resp.status_code}.",
                        )
                    msg_info = _format_rest_message_detail(
                        g_resp.json().get("message") or {}, full_body=True
                    )
                    return ToolResult(
                        success=True,
                        data={"draft_id": args.draft_id.strip(), **msg_info, "transport": "oauth"},
                    )
                if args.action in {"create", "update"}:
                    msg = _build_mime_email(
                        to=args.to,
                        subject=args.subject,
                        body=args.body,
                        cc=args.cc,
                        bcc=args.bcc,
                        attachments=list(args.attachments),
                    )
                    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
                    method = "POST" if args.action == "create" else "PUT"
                    url = base if args.action == "create" else f"{base}/{args.draft_id.strip()}"
                    s_resp = await _google_request(
                        self._oauth, client, method, url, json_body={"message": {"raw": raw_b64}}
                    )
                    if s_resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Gmail draft save returned HTTP {s_resp.status_code}.",
                        )
                    return ToolResult(
                        success=True,
                        data={
                            "draft_id": str(s_resp.json().get("id") or ""),
                            "saved": True,
                            "transport": "oauth",
                        },
                    )
                if args.action == "send":
                    snd = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"{base}/send",
                        json_body={"id": args.draft_id.strip()},
                    )
                    if snd.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Gmail draft send returned HTTP {snd.status_code}.",
                        )
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(snd.json().get("id") or ""),
                            "sent": True,
                            "transport": "oauth",
                        },
                    )
                d_del = await _google_request(
                    self._oauth, client, "DELETE", f"{base}/{args.draft_id.strip()}"
                )
                if d_del.status_code >= 400:
                    return ToolResult(
                        success=False,
                        error=f"Gmail draft delete returned HTTP {d_del.status_code}.",
                    )
                return ToolResult(
                    success=True,
                    data={"draft_id": args.draft_id.strip(), "deleted": True, "transport": "oauth"},
                )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GmailModifyArgs(BaseModel):
    message_id: str = Field(..., min_length=1, max_length=200)
    action: Literal[
        "mark_read",
        "mark_unread",
        "star",
        "unstar",
        "archive",
        "add_label",
        "remove_label",
        "trash",
        "delete",
    ]
    label_name: str = Field(default="", max_length=120)


class GmailModifyTool(BaseTool):
    name = "conn_gmail_modify"
    description = (
        "Triage Gmail messages (`mark_read`, `mark_unread`, `star`, `unstar`, `archive`, "
        "`add_label`, `remove_label` = `Tier 2 CONFIRM`; `trash`, `delete` = `Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = GmailModifyArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        imap_backend: ImapSmtpGmailBackend | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()
        self._imap = imap_backend or ImapSmtpGmailBackend(oauth)

    def effective_risk_tier(self, args: GmailModifyArgs) -> RiskTier:
        if args.action in {"trash", "delete"}:
            return RiskTier.RESTRICTED
        return RiskTier.CONFIRM

    def validate_safety(self, args: GmailModifyArgs) -> str | None:
        if err := _check_single_line(args.message_id, "message_id"):
            return err
        if err := _check_single_line(args.label_name, "label_name"):
            return err
        if args.action in {"add_label", "remove_label"} and not args.label_name.strip():
            return f"'label_name' is required for '{args.action}'."
        return None

    async def execute(self, args: GmailModifyArgs) -> ToolResult:
        try:
            transport = _resolve_gmail_transport(self._oauth, args.message_id)
            if transport == "imap":
                res = await self._imap.modify_message(args.message_id, args.action, args.label_name)
                return ToolResult(success=True, data={**res, "transport": "imap"})

            mid = args.message_id.strip()
            async with self._http_factory() as client:
                if args.action == "trash":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}/trash",
                    )
                elif args.action == "delete":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "DELETE",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}",
                    )
                else:
                    add_ids: list[str] = []
                    remove_ids: list[str] = []
                    if args.action == "mark_read":
                        remove_ids.append("UNREAD")
                    elif args.action == "mark_unread":
                        add_ids.append("UNREAD")
                    elif args.action == "star":
                        add_ids.append("STARRED")
                    elif args.action == "unstar":
                        remove_ids.append("STARRED")
                    elif args.action == "archive":
                        remove_ids.append("INBOX")
                    elif args.action in {"add_label", "remove_label"}:
                        lbl_id = await self._resolve_label_id(
                            client,
                            args.label_name.strip(),
                            create_missing=(args.action == "add_label"),
                        )
                        if args.action == "add_label":
                            add_ids.append(lbl_id)
                        else:
                            remove_ids.append(lbl_id)
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "POST",
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}/modify",
                        json_body={"addLabelIds": add_ids, "removeLabelIds": remove_ids},
                    )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Gmail modify returned HTTP {resp.status_code}."
                )
            return ToolResult(
                success=True,
                data={"id": mid, "action": args.action, "updated": True, "transport": "oauth"},
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))

    async def _resolve_label_id(
        self, client: httpx.AsyncClient, label_name: str, *, create_missing: bool
    ) -> str:
        l_resp = await _google_request(
            self._oauth, client, "GET", "https://gmail.googleapis.com/gmail/v1/users/me/labels"
        )
        if l_resp.status_code < 400:
            for item in l_resp.json().get("labels") or []:
                if (
                    str(item.get("name", "")).lower() == label_name.lower()
                    or str(item.get("id", "")).lower() == label_name.lower()
                ):
                    return str(item["id"])
        if create_missing:
            c_resp = await _google_request(
                self._oauth,
                client,
                "POST",
                "https://gmail.googleapis.com/gmail/v1/users/me/labels",
                json_body={"name": label_name},
            )
            if c_resp.status_code < 400 and c_resp.json().get("id"):
                return str(c_resp.json()["id"])
        return label_name


class GCalListEventsArgs(BaseModel):
    calendar_id: str = Field(default="primary")
    max_results: int = Field(default=10, ge=1, le=25)
    query: str = Field(default="", description="Optional text filter query.")
    time_min: str | None = Field(
        default=None, description="RFC3339 lower bound timestamp (defaults to now UTC)."
    )
    time_max: str | None = Field(
        default=None, description="Optional RFC3339 upper bound timestamp."
    )


class GCalListEventsTool(BaseTool):
    name = "conn_gcal_list_events"
    description = "List upcoming Google Calendar events (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GCalListEventsArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: GCalListEventsArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        if not _SAFE_CAL_ID_RE.match(cid):
            return ToolResult(success=False, error="Invalid Google Calendar ID.")
        time_min = (args.time_min or datetime.now(UTC).isoformat()).strip()
        params: dict[str, Any] = {
            "maxResults": args.max_results,
            "singleEvents": "true",
            "orderBy": "startTime",
            "timeMin": time_min,
        }
        if args.time_max:
            params["timeMax"] = args.time_max.strip()
        if args.query.strip():
            params["q"] = args.query.strip()
        try:
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events",
                    params=params,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Google Calendar returned HTTP {resp.status_code}."
                )
            events = []
            for ev in (resp.json().get("items") or [])[: args.max_results]:
                start = ev.get("start") or {}
                end = ev.get("end") or {}
                events.append(
                    {
                        "id": str(ev.get("id", "")),
                        "summary": _clean_external(str(ev.get("summary", "")), max_len=240),
                        "start": str(start.get("dateTime") or start.get("date") or ""),
                        "end": str(end.get("dateTime") or end.get("date") or ""),
                        "location": _clean_external(str(ev.get("location", "")), max_len=160),
                        "description": _clean_external(str(ev.get("description", "")), max_len=400),
                        "htmlLink": _clean_external(str(ev.get("htmlLink", "")), max_len=300),
                    }
                )
            return ToolResult(
                success=True, data={"calendar_id": cid, "count": len(events), "events": events}
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GCalCreateEventArgs(BaseModel):
    summary: str = Field(..., min_length=1, max_length=240)
    start_iso: str = Field(
        ..., description="RFC3339 start datetime (e.g. '2026-12-25T10:00:00+05:30')."
    )
    end_iso: str = Field(..., description="RFC3339 end datetime.")
    description: str = Field(default="", max_length=2000)
    location: str = Field(default="", max_length=240)
    attendees: list[str] = Field(default_factory=list, max_length=20)
    calendar_id: str = Field(default="primary")


class GCalCreateEventTool(BaseTool):
    name = "conn_gcal_create_event"
    description = "Create a Google Calendar event (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GCalCreateEventArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: GCalCreateEventArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        if not _SAFE_CAL_ID_RE.match(cid):
            return ToolResult(success=False, error="Invalid Google Calendar ID.")
        payload: dict[str, Any] = {
            "summary": args.summary.strip(),
            "description": args.description,
            "start": {"dateTime": args.start_iso.strip()},
            "end": {"dateTime": args.end_iso.strip()},
        }
        if args.location.strip():
            payload["location"] = args.location.strip()
        if args.attendees:
            payload["attendees"] = [
                {"email": a.strip()} for a in args.attendees if a.strip() and "\n" not in a
            ]
        try:
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "POST",
                    f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events",
                    json_body=payload,
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Google Calendar returned HTTP {resp.status_code}."
                )
            created = resp.json()
            return ToolResult(
                success=True,
                data={
                    "id": str(created.get("id", "")),
                    "summary": _clean_external(str(created.get("summary", "")), max_len=240),
                    "htmlLink": _clean_external(str(created.get("htmlLink", "")), max_len=300),
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GCalManageArgs(BaseModel):
    action: Literal["get", "update", "delete", "list_calendars"] = "get"
    event_id: str = Field(default="", max_length=200)
    calendar_id: str = Field(default="primary")
    summary: str = Field(default="", max_length=240)
    start_iso: str = Field(default="", max_length=80)
    end_iso: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=2000)
    location: str = Field(default="", max_length=240)


class GCalManageTool(BaseTool):
    name = "conn_gcal_manage"
    description = (
        "Inspect calendars or get event (`Tier 1 SAFE`), update event (`Tier 2 CONFIRM`), "
        "or delete event (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GCalManageArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    def effective_risk_tier(self, args: GCalManageArgs) -> RiskTier:
        if args.action == "delete":
            return RiskTier.RESTRICTED
        if args.action == "update":
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GCalManageArgs) -> str | None:
        if not _SAFE_CAL_ID_RE.match(args.calendar_id.strip()):
            return "Invalid Google Calendar ID."
        if args.action != "list_calendars" and not args.event_id.strip():
            return f"'event_id' is required for action '{args.action}'."
        if args.event_id.strip() and not _SAFE_GOOGLE_ID_RE.match(args.event_id.strip()):
            return "Invalid Google Calendar event ID."
        return None

    async def execute(self, args: GCalManageArgs) -> ToolResult:
        cid = args.calendar_id.strip()
        eid = args.event_id.strip()
        try:
            async with self._http_factory() as client:
                if args.action == "list_calendars":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://www.googleapis.com/calendar/v3/users/me/calendarList",
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Google Calendar returned HTTP {resp.status_code}.",
                        )
                    cals = [
                        {
                            "id": str(c.get("id", "")),
                            "summary": _clean_external(str(c.get("summary", "")), max_len=200),
                            "primary": bool(c.get("primary", False)),
                        }
                        for c in (resp.json().get("items") or [])[:25]
                    ]
                    return ToolResult(success=True, data={"count": len(cals), "calendars": cals})

                ev_url = f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events/{eid}"
                if args.action == "get":
                    resp = await _google_request(self._oauth, client, "GET", ev_url)
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Google Calendar returned HTTP {resp.status_code}.",
                        )
                    ev = resp.json()
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(ev.get("id", "")),
                            "summary": _clean_external(str(ev.get("summary", "")), max_len=240),
                            "start": str((ev.get("start") or {}).get("dateTime") or ""),
                            "end": str((ev.get("end") or {}).get("dateTime") or ""),
                            "location": _clean_external(str(ev.get("location", "")), max_len=160),
                            "description": _clean_external(
                                str(ev.get("description", "")), max_len=1000
                            ),
                        },
                    )
                if args.action == "update":
                    patch: dict[str, Any] = {}
                    if args.summary.strip():
                        patch["summary"] = args.summary.strip()
                    if args.description:
                        patch["description"] = args.description
                    if args.location.strip():
                        patch["location"] = args.location.strip()
                    if args.start_iso.strip():
                        patch["start"] = {"dateTime": args.start_iso.strip()}
                    if args.end_iso.strip():
                        patch["end"] = {"dateTime": args.end_iso.strip()}
                    resp = await _google_request(
                        self._oauth, client, "PATCH", ev_url, json_body=patch
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Google Calendar returned HTTP {resp.status_code}.",
                        )
                    return ToolResult(success=True, data={"id": eid, "updated": True})

                resp = await _google_request(self._oauth, client, "DELETE", ev_url)
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=f"Google Calendar returned HTTP {resp.status_code}."
                    )
                return ToolResult(success=True, data={"id": eid, "deleted": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GooglePeopleTasksArgs(BaseModel):
    action: Literal[
        "search_contacts",
        "list_tasklists",
        "list_tasks",
        "create_task",
        "complete_task",
        "delete_task",
    ] = "search_contacts"
    query: str = Field(default="", max_length=160)
    tasklist_id: str = Field(default="@default", max_length=120)
    task_id: str = Field(default="", max_length=160)
    title: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=1000)
    due_iso: str = Field(default="", max_length=60)
    max_results: int = Field(default=15, ge=1, le=50)


class GooglePeopleTasksTool(BaseTool):
    name = "conn_google_people_tasks"
    description = (
        "Search Google Contacts or list Google Tasks (`Tier 1 SAFE`), create/complete tasks "
        "(`Tier 2 CONFIRM`), or delete a task (`Tier 3 RESTRICTED`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GooglePeopleTasksArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    def effective_risk_tier(self, args: GooglePeopleTasksArgs) -> RiskTier:
        if args.action == "delete_task":
            return RiskTier.RESTRICTED
        if args.action in {"create_task", "complete_task"}:
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GooglePeopleTasksArgs) -> str | None:
        if not _SAFE_GOOGLE_ID_RE.match(args.tasklist_id.strip() or "@default"):
            return "Invalid Google Tasks list ID."
        if args.action in {"complete_task", "delete_task"} and not args.task_id.strip():
            return f"'task_id' is required for '{args.action}'."
        if args.action == "create_task" and not args.title.strip():
            return "'title' is required for 'create_task'."
        return None

    async def execute(self, args: GooglePeopleTasksArgs) -> ToolResult:
        try:
            async with self._http_factory() as client:
                if args.action == "search_contacts":
                    if args.query.strip():
                        resp = await _google_request(
                            self._oauth,
                            client,
                            "GET",
                            "https://people.googleapis.com/v1/people:searchContacts",
                            params={
                                "query": args.query.strip(),
                                "readMask": "names,emailAddresses,phoneNumbers",
                                "pageSize": args.max_results,
                            },
                        )
                        raw_rows = [
                            (r.get("person") or {}) for r in (resp.json().get("results") or [])
                        ]
                    else:
                        resp = await _google_request(
                            self._oauth,
                            client,
                            "GET",
                            "https://people.googleapis.com/v1/people/me/connections",
                            params={
                                "personFields": "names,emailAddresses,phoneNumbers",
                                "pageSize": args.max_results,
                            },
                        )
                        raw_rows = resp.json().get("connections") or []
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False,
                            error=f"Google Contacts returned HTTP {resp.status_code}.",
                        )
                    contacts = []
                    for p in raw_rows[: args.max_results]:
                        names = p.get("names") or []
                        emails = p.get("emailAddresses") or []
                        phones = p.get("phoneNumbers") or []
                        contacts.append(
                            {
                                "name": _clean_external(
                                    str((names[0] if names else {}).get("displayName", "")),
                                    max_len=120,
                                ),
                                "email": _clean_external(
                                    str((emails[0] if emails else {}).get("value", "")),
                                    max_len=160,
                                ),
                                "phone": _clean_external(
                                    str((phones[0] if phones else {}).get("value", "")),
                                    max_len=40,
                                ),
                            }
                        )
                    return ToolResult(
                        success=True, data={"count": len(contacts), "contacts": contacts}
                    )

                if args.action == "list_tasklists":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://tasks.googleapis.com/tasks/v1/users/@me/lists",
                        params={"maxResults": args.max_results},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=f"Google Tasks returned HTTP {resp.status_code}."
                        )
                    lists = [
                        {
                            "id": str(t.get("id", "")),
                            "title": _clean_external(str(t.get("title", "")), max_len=160),
                        }
                        for t in (resp.json().get("items") or [])
                    ]
                    return ToolResult(success=True, data={"count": len(lists), "tasklists": lists})

                tl = args.tasklist_id.strip() or "@default"
                tasks_base = f"https://tasks.googleapis.com/tasks/v1/lists/{tl}/tasks"
                if args.action == "list_tasks":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        tasks_base,
                        params={"maxResults": args.max_results},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=f"Google Tasks returned HTTP {resp.status_code}."
                        )
                    tasks = [
                        {
                            "id": str(t.get("id", "")),
                            "title": _clean_external(str(t.get("title", "")), max_len=240),
                            "status": str(t.get("status", "needsAction")),
                            "due": str(t.get("due", "")),
                            "notes": _clean_external(str(t.get("notes", "")), max_len=300),
                        }
                        for t in (resp.json().get("items") or [])[: args.max_results]
                    ]
                    return ToolResult(success=True, data={"count": len(tasks), "tasks": tasks})

                if args.action == "create_task":
                    payload: dict[str, Any] = {"title": args.title.strip()}
                    if args.notes.strip():
                        payload["notes"] = args.notes.strip()
                    if args.due_iso.strip():
                        payload["due"] = args.due_iso.strip()
                    resp = await _google_request(
                        self._oauth, client, "POST", tasks_base, json_body=payload
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=f"Google Tasks returned HTTP {resp.status_code}."
                        )
                    created = resp.json()
                    return ToolResult(
                        success=True,
                        data={
                            "id": str(created.get("id", "")),
                            "title": _clean_external(str(created.get("title", "")), max_len=240),
                            "created": True,
                        },
                    )

                tid = args.task_id.strip()
                if args.action == "complete_task":
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "PATCH",
                        f"{tasks_base}/{tid}",
                        json_body={"status": "completed"},
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=f"Google Tasks returned HTTP {resp.status_code}."
                        )
                    return ToolResult(success=True, data={"id": tid, "completed": True})

                resp = await _google_request(self._oauth, client, "DELETE", f"{tasks_base}/{tid}")
                if resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=f"Google Tasks returned HTTP {resp.status_code}."
                    )
                return ToolResult(success=True, data={"id": tid, "deleted": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GoogleDriveFilesArgs(BaseModel):
    action: Literal["list", "get_metadata", "download_text"] = "list"
    query: str = Field(default="", max_length=200)
    file_id: str = Field(default="", max_length=200)
    mime_export: str = Field(default="text/plain", max_length=120)
    save_path: str = Field(
        default="",
        description="Optional destination path inside an allowed folder when downloading text.",
    )
    max_results: int = Field(default=15, ge=1, le=50)


class GoogleDriveFilesTool(BaseTool):
    name = "conn_gdrive_files"
    description = (
        "Search/inspect Google Drive files or read bounded text (`Tier 1 SAFE`), or download "
        "a safe file to an allowed folder (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GoogleDriveFilesArgs
    path_arg_names = ("save_path",)
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    def effective_risk_tier(self, args: GoogleDriveFilesArgs) -> RiskTier:
        if args.save_path.strip():
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def validate_safety(self, args: GoogleDriveFilesArgs) -> str | None:
        if args.action != "list" and not args.file_id.strip():
            return f"'file_id' is required for action '{args.action}'."
        if args.file_id.strip() and not _SAFE_GOOGLE_ID_RE.match(args.file_id.strip()):
            return "Invalid Google Drive file ID."
        return _validate_download_filename_and_path("", args.save_path)

    async def execute(self, args: GoogleDriveFilesArgs) -> ToolResult:
        try:
            async with self._http_factory() as client:
                if args.action == "list":
                    q_clauses = ["trashed = false"]
                    if args.query.strip():
                        safe_q = args.query.strip().replace("'", "\\'")
                        q_clauses.append(f"name contains '{safe_q}'")
                    resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        "https://www.googleapis.com/drive/v3/files",
                        params={
                            "q": " and ".join(q_clauses),
                            "pageSize": args.max_results,
                            "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink)",
                        },
                    )
                    if resp.status_code >= 400:
                        return ToolResult(
                            success=False, error=f"Google Drive returned HTTP {resp.status_code}."
                        )
                    files = [
                        {
                            "id": str(f.get("id", "")),
                            "name": _clean_external(str(f.get("name", "")), max_len=180),
                            "mime_type": str(f.get("mimeType", "")),
                            "size": str(f.get("size", "")),
                            "modified_time": str(f.get("modifiedTime", "")),
                            "web_view_link": _clean_external(
                                str(f.get("webViewLink", "")), max_len=300
                            ),
                        }
                        for f in (resp.json().get("files") or [])[: args.max_results]
                    ]
                    return ToolResult(success=True, data={"count": len(files), "files": files})

                fid = args.file_id.strip()
                meta_resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://www.googleapis.com/drive/v3/files/{fid}",
                    params={"fields": "id,name,mimeType,size,modifiedTime,webViewLink"},
                )
                if meta_resp.status_code >= 400:
                    return ToolResult(
                        success=False, error=f"Google Drive returned HTTP {meta_resp.status_code}."
                    )
                meta = meta_resp.json()
                fname = str(meta.get("name", "drive_file"))
                mime = str(meta.get("mimeType", ""))
                if args.action == "get_metadata":
                    return ToolResult(
                        success=True,
                        data={
                            "id": fid,
                            "name": _clean_external(fname, max_len=180),
                            "mime_type": mime,
                            "size": str(meta.get("size", "")),
                            "modified_time": str(meta.get("modifiedTime", "")),
                            "web_view_link": _clean_external(
                                str(meta.get("webViewLink", "")), max_len=300
                            ),
                        },
                    )

                if err := _validate_download_filename_and_path(fname, args.save_path):
                    return ToolResult(success=False, error=err)
                is_gdoc = mime.startswith("application/vnd.google-apps.")
                if is_gdoc:
                    dl_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://www.googleapis.com/drive/v3/files/{fid}/export",
                        params={"mimeType": args.mime_export.strip() or "text/plain"},
                    )
                else:
                    dl_resp = await _google_request(
                        self._oauth,
                        client,
                        "GET",
                        f"https://www.googleapis.com/drive/v3/files/{fid}",
                        params={"alt": "media"},
                    )
                if dl_resp.status_code >= 400:
                    return ToolResult(
                        success=False,
                        error=f"Google Drive download returned HTTP {dl_resp.status_code}.",
                    )
                raw = dl_resp.content
                saved_path = ""
                if args.save_path.strip():
                    out_p = await GmailReadTool._write_bytes_async(args.save_path.strip(), raw)
                    saved_path = str(out_p)
                text_preview = ""
                if (
                    mime.startswith("text/")
                    or "json" in mime
                    or is_gdoc
                    or args.mime_export.startswith("text/")
                ):
                    text_preview = _clean_external(
                        raw.decode("utf-8", errors="replace"), max_len=8000
                    )
                return ToolResult(
                    success=True,
                    data={
                        "id": fid,
                        "name": _clean_external(fname, max_len=180),
                        "mime_type": mime,
                        "bytes": len(raw),
                        "saved_path": saved_path,
                        "content": text_preview,
                    },
                )
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


def build_native_gallery_tools(
    preset_id: str,
    *,
    settings: JarvisSettings,
    oauth_manager: GoogleOAuthManager,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> Sequence[BaseTool]:
    """Instantiate the built-in `BaseTool` adapters belonging to a Gallery preset."""
    if preset_id == "github":
        return [
            GitHubListReposTool(settings, http_client_factory=http_client_factory),
            GitHubListIssuesTool(settings, http_client_factory=http_client_factory),
            GitHubCreateIssueTool(settings, http_client_factory=http_client_factory),
            GitHubNotificationsTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "telegram":
        return [
            TelegramGetUpdatesTool(settings, http_client_factory=http_client_factory),
            TelegramSendMessageTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "notion":
        return [
            NotionSearchTool(settings, http_client_factory=http_client_factory),
            NotionReadPageTool(settings, http_client_factory=http_client_factory),
            NotionAppendBlockTool(settings, http_client_factory=http_client_factory),
        ]
    if preset_id == "discord_webhook":
        return [DiscordSendWebhookTool(settings, http_client_factory=http_client_factory)]
    if preset_id == "slack_webhook":
        return [SlackSendWebhookTool(settings, http_client_factory=http_client_factory)]
    if preset_id == "google_workspace":
        return [
            GmailListTool(oauth_manager, http_client_factory=http_client_factory),
            GmailReadTool(oauth_manager, http_client_factory=http_client_factory),
            GmailSendTool(oauth_manager, http_client_factory=http_client_factory),
            GmailDraftTool(oauth_manager, http_client_factory=http_client_factory),
            GmailModifyTool(oauth_manager, http_client_factory=http_client_factory),
            GCalListEventsTool(oauth_manager, http_client_factory=http_client_factory),
            GCalCreateEventTool(oauth_manager, http_client_factory=http_client_factory),
            GCalManageTool(oauth_manager, http_client_factory=http_client_factory),
            GooglePeopleTasksTool(oauth_manager, http_client_factory=http_client_factory),
            GoogleDriveFilesTool(oauth_manager, http_client_factory=http_client_factory),
        ]
    raise KeyError(f"Unknown native gallery preset '{preset_id}'.")


__all__ = [
    "DiscordSendWebhookTool",
    "GCalCreateEventTool",
    "GCalListEventsTool",
    "GCalManageTool",
    "GitHubCreateIssueTool",
    "GitHubListIssuesTool",
    "GitHubListReposTool",
    "GitHubNotificationsTool",
    "GmailDraftTool",
    "GmailListTool",
    "GmailModifyTool",
    "GmailReadTool",
    "GmailSendTool",
    "GoogleDriveFilesTool",
    "GooglePeopleTasksTool",
    "NotionAppendBlockTool",
    "NotionReadPageTool",
    "NotionSearchTool",
    "SlackSendWebhookTool",
    "TelegramGetUpdatesTool",
    "TelegramSendMessageTool",
    "build_native_gallery_tools",
]
