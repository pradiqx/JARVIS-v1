"""Discord & Slack incoming webhook connector tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.adapters._common import _lookup_secret, resolve_http_factory
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult
from jarvis.tools.builtin.web_tools import verify_http_url_safety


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
        self._http_factory = http_client_factory or resolve_http_factory()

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
        self._http_factory = http_client_factory or resolve_http_factory()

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
