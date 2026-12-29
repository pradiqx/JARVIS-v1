"""Telegram Bot connector tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, Field

from jarvis.config.settings import JarvisSettings
from jarvis.connectors.adapters._common import (
    _lookup_secret,
    resolve_http_factory,
    sanitize_untrusted_text,
)
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult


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
        self._http_factory = http_client_factory or resolve_http_factory()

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
        self._http_factory = http_client_factory or resolve_http_factory()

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
