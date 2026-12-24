"""Native Python REST connector tools (GitHub, Telegram, Notion, Webhooks, Google Workspace)."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.oauth import GoogleOAuthManager
from jarvis.mcp_client.config import load_env_lookup
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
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
        with contextlib_suppress_refresh(oauth):
            refreshed = await oauth.refresh_access_token()
            resp = await client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {refreshed}"},
            )
    return resp


class contextlib_suppress_refresh:
    def __init__(self, _oauth: GoogleOAuthManager) -> None:
        pass

    def __enter__(self) -> None:
        return None

    def __exit__(self, *_args: object) -> bool:
        return False


class GmailListArgs(BaseModel):
    query: str = Field(
        default="", max_length=300, description="Optional Gmail search query (e.g. 'is:unread')."
    )
    max_results: int = Field(default=10, ge=1, le=25)


class GmailListTool(BaseTool):
    name = "conn_gmail_list"
    description = "List recent Gmail messages with subject/sender summaries (`Tier 1 SAFE`)."
    risk_tier = RiskTier.SAFE
    args_schema = GmailListArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    async def execute(self, args: GmailListArgs) -> ToolResult:
        try:
            async with self._http_factory() as client:
                params: dict[str, Any] = {"maxResults": args.max_results}
                if args.query.strip():
                    params["q"] = args.query.strip()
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
                    detail = det_resp.json()
                    headers_map = {
                        str(h.get("name", "")).lower(): str(h.get("value", ""))
                        for h in ((detail.get("payload") or {}).get("headers") or [])
                    }
                    messages.append(
                        {
                            "id": mid,
                            "from": sanitize_untrusted_text(
                                headers_map.get("from", ""), max_len=160
                            ),
                            "subject": sanitize_untrusted_text(
                                headers_map.get("subject", ""), max_len=240
                            ),
                            "date": sanitize_untrusted_text(
                                headers_map.get("date", ""), max_len=80
                            ),
                            "snippet": sanitize_untrusted_text(
                                str(detail.get("snippet", "")), max_len=300
                            ),
                        }
                    )
            return ToolResult(success=True, data={"count": len(messages), "messages": messages})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GmailSendArgs(BaseModel):
    to: str = Field(..., min_length=3, max_length=254)
    subject: str = Field(..., min_length=1, max_length=240)
    body: str = Field(..., min_length=1, max_length=8000)


class GmailSendTool(BaseTool):
    name = "conn_gmail_send"
    description = "Send an email via connected Gmail account (`Tier 2 CONFIRM`)."
    risk_tier = RiskTier.CONFIRM
    args_schema = GmailSendArgs
    untrusted_external_output = True

    def __init__(
        self,
        oauth: GoogleOAuthManager,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    ) -> None:
        self._oauth = oauth
        self._http_factory = http_client_factory or _default_http_factory()

    def validate_safety(self, args: GmailSendArgs) -> str | None:
        if any(c in args.to or c in args.subject for c in ("\r", "\n")):
            return "Blocked newline characters in email recipient or subject."
        return None

    async def execute(self, args: GmailSendArgs) -> ToolResult:
        try:
            msg = EmailMessage()
            msg["To"] = args.to.strip()
            msg["Subject"] = args.subject.strip()
            msg.set_content(args.body)
            raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "POST",
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json_body={"raw": raw_b64},
                )
            if resp.status_code >= 400:
                return ToolResult(
                    success=False, error=f"Gmail send returned HTTP {resp.status_code}."
                )
            return ToolResult(success=True, data={"id": resp.json().get("id"), "sent": True})
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


class GCalListEventsArgs(BaseModel):
    calendar_id: str = Field(default="primary")
    max_results: int = Field(default=10, ge=1, le=25)
    time_min: str | None = Field(
        default=None, description="RFC3339 lower bound timestamp (defaults to now UTC)."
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
        try:
            async with self._http_factory() as client:
                resp = await _google_request(
                    self._oauth,
                    client,
                    "GET",
                    f"https://www.googleapis.com/calendar/v3/calendars/{cid}/events",
                    params={
                        "maxResults": args.max_results,
                        "singleEvents": "true",
                        "orderBy": "startTime",
                        "timeMin": time_min,
                    },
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
                        "summary": sanitize_untrusted_text(str(ev.get("summary", "")), max_len=240),
                        "start": str(start.get("dateTime") or start.get("date") or ""),
                        "end": str(end.get("dateTime") or end.get("date") or ""),
                        "location": sanitize_untrusted_text(
                            str(ev.get("location", "")), max_len=160
                        ),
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
        payload = {
            "summary": args.summary.strip(),
            "description": args.description,
            "start": {"dateTime": args.start_iso.strip()},
            "end": {"dateTime": args.end_iso.strip()},
        }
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
                    "summary": sanitize_untrusted_text(
                        str(created.get("summary", "")), max_len=240
                    ),
                    "htmlLink": sanitize_untrusted_text(
                        str(created.get("htmlLink", "")), max_len=300
                    ),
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
            GmailSendTool(oauth_manager, http_client_factory=http_client_factory),
            GCalListEventsTool(oauth_manager, http_client_factory=http_client_factory),
            GCalCreateEventTool(oauth_manager, http_client_factory=http_client_factory),
        ]
    raise KeyError(f"Unknown native gallery preset '{preset_id}'.")


__all__ = [
    "DiscordSendWebhookTool",
    "GCalCreateEventTool",
    "GCalListEventsTool",
    "GitHubCreateIssueTool",
    "GitHubListIssuesTool",
    "GitHubListReposTool",
    "GitHubNotificationsTool",
    "GmailListTool",
    "GmailSendTool",
    "NotionAppendBlockTool",
    "NotionReadPageTool",
    "NotionSearchTool",
    "SlackSendWebhookTool",
    "TelegramGetUpdatesTool",
    "TelegramSendMessageTool",
    "build_native_gallery_tools",
]
