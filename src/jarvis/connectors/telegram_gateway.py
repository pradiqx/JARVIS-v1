"""Always-on Telegram Bot long-polling gateway with DPAPI token & mobile inline approvals."""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import sys
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from dotenv import dotenv_values

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings, save_user_settings
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import (
    ConfirmationRequiredEvent,
    ConfirmationResponseEvent,
    ReminderTriggeredEvent,
    SystemAlertEvent,
    TranscriptEvent,
    WorkflowTriggeredEvent,
)
from jarvis.security.confirmation import ConfirmationBroker
from jarvis.security.dpapi_secrets import DPAPISecretStore

logger = get_logger("jarvis.connectors.telegram_gateway")

TELEGRAM_BOT_SECRET_KEY = "TELEGRAM_BOT_TOKEN"  # noqa: S105 - env/DPAPI lookup key name
HttpClientFactory = Callable[[float], httpx.AsyncClient]


def _default_http_factory(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


def resolve_telegram_bot_token(
    settings: JarvisSettings,
    *,
    dpapi_store: DPAPISecretStore | None = None,
) -> str | None:
    """Resolve TELEGRAM_BOT_TOKEN from env, Windows DPAPI, or `.env` without logging it."""
    env_tok = os.environ.get(TELEGRAM_BOT_SECRET_KEY, "").strip()
    if env_tok:
        return env_tok

    store = dpapi_store
    if store is None and settings.secrets_dpapi_path.exists():
        store = DPAPISecretStore(settings.secrets_dpapi_path)
    if store is not None:
        dpapi_tok = store.get_secret(TELEGRAM_BOT_SECRET_KEY)
        if dpapi_tok:
            return dpapi_tok

    env_path = settings.env_file_path
    if env_path.exists():
        with contextlib.suppress(Exception):
            dotenv_tok = str(dotenv_values(env_path).get(TELEGRAM_BOT_SECRET_KEY) or "").strip()
            if dotenv_tok:
                return dotenv_tok
    return None


def save_telegram_bot_token(
    settings: JarvisSettings,
    token: str,
    *,
    dpapi_store: DPAPISecretStore | None = None,
) -> str:
    """Persist or clear TELEGRAM_BOT_TOKEN using DPAPI on Windows (or env fallback off-Win32)."""
    clean = token.strip()
    if dpapi_store is not None or sys.platform == "win32":
        store = dpapi_store or DPAPISecretStore(settings.secrets_dpapi_path)
        if clean:
            store.set_secret(TELEGRAM_BOT_SECRET_KEY, clean)
            return "dpapi"
        store.delete_secret(TELEGRAM_BOT_SECRET_KEY)
        return "deleted"

    if clean:
        os.environ[TELEGRAM_BOT_SECRET_KEY] = clean
        return "env"
    os.environ.pop(TELEGRAM_BOT_SECRET_KEY, None)
    return "deleted"


class TelegramGatewayService:
    """Long-polling Telegram Bot bridge for chat commands, alerts, and interactive approvals."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        event_bus: EventBus,
        confirmation_broker: ConfirmationBroker,
        on_user_text: Callable[[str], Awaitable[None]],
        on_status_query: Callable[[], dict[str, Any]] | None = None,
        on_wake_sleep: Callable[[bool], Awaitable[None]] | None = None,
        http_client_factory: HttpClientFactory | None = None,
        token_resolver: Callable[[], str | None] | None = None,
        dpapi_store: DPAPISecretStore | None = None,
    ) -> None:
        self._settings = settings
        self._bus = event_bus
        self._broker = confirmation_broker
        self._on_user_text = on_user_text
        self._on_status_query = on_status_query
        self._on_wake_sleep = on_wake_sleep
        self._http_factory = http_client_factory or _default_http_factory
        self._dpapi_store = dpapi_store
        self._token_resolver = token_resolver or (
            lambda: resolve_telegram_bot_token(self._settings, dpapi_store=self._dpapi_store)
        )

        self._started = False
        self._subs: list[Subscription] = []
        self._poll_task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._offset: int = 0
        self._last_error: str = ""
        self._messages_in: int = 0
        self._messages_out: int = 0
        self._pairing_code: str = ""
        self._pairing_expires_mono: float = 0.0
        self._pairing_expires_iso: str = ""
        self._pending_confirm_msgs: dict[str, tuple[int, int]] = {}
        self._resolved_confirm_ids: set[str] = set()
        self._last_forwarded_reply: str = ""

    def _spawn_bg(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _token(self) -> str | None:
        tok = self._token_resolver()
        return tok.strip() if tok and tok.strip() else None

    def _can_send(self) -> bool:
        cfg = self._settings.telegram
        return bool(cfg.enabled and cfg.allowed_chat_ids and self._token())

    def generate_pairing_code(self, *, ttl_seconds: int = 300) -> dict[str, Any]:
        """Generate a 6-digit single-use pairing code valid for desktop-to-phone link."""
        bounded = max(60, min(900, int(ttl_seconds)))
        code = f"{secrets.randbelow(900000) + 100000:06d}"
        self._pairing_code = code
        self._pairing_expires_mono = time.monotonic() + float(bounded)
        exp_dt = datetime.now(UTC) + timedelta(seconds=bounded)
        self._pairing_expires_iso = exp_dt.isoformat()
        return {
            "code": code,
            "expires_in_seconds": bounded,
            "expires_at": self._pairing_expires_iso,
        }

    def unpair_all(self) -> int:
        """Revoke all paired Telegram user & chat IDs."""
        count = len(self._settings.telegram.allowed_user_ids)
        self._settings.telegram.allowed_user_ids.clear()
        self._settings.telegram.allowed_chat_ids.clear()
        save_user_settings(self._settings)
        return count

    def get_status(self) -> dict[str, Any]:
        cfg = self._settings.telegram
        pairing_left = 0
        if self._pairing_code and time.monotonic() < self._pairing_expires_mono:
            pairing_left = max(0, int(self._pairing_expires_mono - time.monotonic()))
        elif self._pairing_code:
            self._pairing_code = ""
            self._pairing_expires_iso = ""
        return {
            "enabled": bool(cfg.enabled),
            "running": self._poll_task is not None and not self._poll_task.done(),
            "has_token": self._token() is not None,
            "bot_username": str(cfg.bot_username or ""),
            "allowed_user_ids": list(cfg.allowed_user_ids),
            "allowed_chat_ids": list(cfg.allowed_chat_ids),
            "paired_count": len(cfg.allowed_user_ids),
            "pairing_code": self._pairing_code if pairing_left > 0 else "",
            "pairing_expires_in": pairing_left,
            "forward_assistant_replies": bool(cfg.forward_assistant_replies),
            "forward_alerts": bool(cfg.forward_alerts),
            "forward_confirmations": bool(cfg.forward_confirmations),
            "messages_in": self._messages_in,
            "messages_out": self._messages_out,
            "last_error": self._last_error,
        }

    async def start(self) -> None:
        if self._started:
            await self.reload()
            return
        self._started = True
        self._subs = [
            self._bus.subscribe(TranscriptEvent, self._on_transcript_event),
            self._bus.subscribe(ConfirmationRequiredEvent, self._on_confirmation_required),
            self._bus.subscribe(ConfirmationResponseEvent, self._on_confirmation_resolved),
            self._bus.subscribe(ReminderTriggeredEvent, self._on_reminder_triggered),
            self._bus.subscribe(WorkflowTriggeredEvent, self._on_workflow_triggered),
            self._bus.subscribe(SystemAlertEvent, self._on_system_alert),
        ]
        await self.reload()

    async def reload(self) -> None:
        """Start or stop polling dynamically whenever enabled state or token changes."""
        if self._poll_task is not None:
            self._poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poll_task
            self._poll_task = None

        if not self._started:
            return
        if self._settings.telegram.enabled and self._token():
            self._last_error = ""
            self._poll_task = asyncio.create_task(self._poll_loop())
            logger.info("telegram_gateway_polling_started")

    async def stop(self) -> None:
        self._started = False
        if self._poll_task is not None:
            self._poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poll_task
            self._poll_task = None
        for sub in self._subs:
            sub.unsubscribe()
        self._subs.clear()
        for task in list(self._bg_tasks):
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*list(self._bg_tasks), return_exceptions=True)
        self._bg_tasks.clear()

    async def _api_call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        request_timeout: float = 12.0,
    ) -> dict[str, Any] | None:
        tok = self._token()
        if not tok:
            return None
        base = self._settings.telegram.api_base_url.rstrip("/")
        url = f"{base}/bot{tok}/{method}"
        try:
            async with self._http_factory(request_timeout) as client:
                resp = await client.post(url, json=payload or {})
                if resp.status_code >= 400:
                    self._last_error = f"Telegram HTTP {resp.status_code} on {method}"
                    return None
                data = resp.json()
            if isinstance(data, dict) and data.get("ok"):
                self._last_error = ""
                return data
            if isinstance(data, dict):
                self._last_error = str(data.get("description") or f"{method} returned ok=false")
            return None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._last_error = str(exc)
            return None

    async def _fetch_bot_identity(self) -> None:
        res = await self._api_call("getMe", request_timeout=8.0)
        if res and isinstance(res.get("result"), dict):
            uname = str(res["result"].get("username") or "").strip()
            if uname and uname != self._settings.telegram.bot_username:
                self._settings.telegram.bot_username = uname
                with contextlib.suppress(Exception):
                    save_user_settings(self._settings)

    async def _poll_loop(self) -> None:
        await self._fetch_bot_identity()
        backoff = 1.0
        while self._started and self._settings.telegram.enabled:
            poll_sec = int(self._settings.telegram.poll_timeout_seconds)
            res = await self._api_call(
                "getUpdates",
                {
                    "offset": self._offset,
                    "timeout": poll_sec,
                    "allowed_updates": ["message", "callback_query"],
                },
                request_timeout=float(poll_sec + 8),
            )
            if res is None:
                await asyncio.sleep(backoff)
                backoff = min(20.0, backoff * 2.0)
                continue
            backoff = 1.0
            updates = res.get("result")
            if isinstance(updates, list) and updates:
                for upd in updates:
                    if isinstance(upd, dict):
                        try:
                            await self.process_update(upd)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            logger.warning("telegram_update_error", error=str(exc))
            else:
                await asyncio.sleep(0.15)

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
    ) -> int | None:
        clean = text.strip()
        if not clean:
            return None
        if len(clean) > 3900:
            clean = clean[:3897] + "..."
        body: dict[str, Any] = {"chat_id": int(chat_id), "text": clean}
        if reply_markup is not None:
            body["reply_markup"] = reply_markup
        res = await self._api_call("sendMessage", body, request_timeout=10.0)
        if res and isinstance(res.get("result"), dict):
            self._messages_out += 1
            mid = res["result"].get("message_id")
            return int(mid) if mid is not None else None
        return None

    async def _broadcast_text(
        self, text: str, *, reply_markup: dict[str, Any] | None = None
    ) -> dict[int, int]:
        sent: dict[int, int] = {}
        for cid in list(self._settings.telegram.allowed_chat_ids):
            mid = await self.send_message(cid, text, reply_markup=reply_markup)
            if mid is not None:
                sent[int(cid)] = mid
        return sent

    def _is_authorized(self, user_id: int, chat_id: int) -> bool:
        cfg = self._settings.telegram
        if user_id not in cfg.allowed_user_ids:
            return False
        return not (cfg.allowed_chat_ids and chat_id not in cfg.allowed_chat_ids)

    async def process_update(self, update: dict[str, Any]) -> None:
        """Process a single Telegram update dictionary (message or inline callback_query)."""
        if "update_id" in update:
            with contextlib.suppress(TypeError, ValueError):
                self._offset = max(self._offset, int(update["update_id"]) + 1)

        cb = update.get("callback_query")
        if isinstance(cb, dict):
            await self._handle_callback_query(cb)
            return

        msg = update.get("message")
        if isinstance(msg, dict):
            await self._handle_message(msg)

    async def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        text = str(msg.get("text") or "").strip()
        if not chat or not sender or not text:
            return
        try:
            chat_id = int(chat["id"])
            user_id = int(sender["id"])
        except (KeyError, TypeError, ValueError):
            return

        if await self._try_pairing(text=text, user_id=user_id, chat_id=chat_id):
            return

        if not self._is_authorized(user_id, chat_id):
            await self.send_message(
                chat_id,
                "Unauthorized device. Open JARVIS Desktop -> Workspace -> Telegram Gateway "
                "to generate a 6-digit pairing code and reply `/pair <code>`.",
            )
            return

        self._messages_in += 1
        lowered = text.lower()
        if lowered in {"/start", "/help"}:
            await self.send_message(
                chat_id,
                "JARVIS Telegram Gateway connected.\n"
                "Commands: /status, /briefing, /approve, /deny, /wake, /sleep\n"
                "Or type any natural instruction for JARVIS.",
            )
            return
        if lowered == "/status":
            info = self._on_status_query() if self._on_status_query else {}
            state_val = info.get("state", "unknown")
            brain_val = "offline" if info.get("is_offline") else "online"
            tok_val = info.get("session_tokens", 0)
            await self.send_message(
                chat_id,
                f"JARVIS Status: {state_val} ({brain_val}) · Session tokens: {tok_val}",
            )
            return
        if lowered in {"/approve", "/deny"}:
            approved = lowered == "/approve"
            ok = await self._broker.resolve(approved=approved, channel="telegram")
            reply = (
                f"{'Approved' if approved else 'Denied'} active confirmation."
                if ok
                else "No confirmation is currently awaiting approval."
            )
            await self.send_message(chat_id, reply)
            return
        if lowered in {"/wake", "/sleep"}:
            if self._on_wake_sleep is not None:
                await self._on_wake_sleep(lowered == "/wake")
            await self.send_message(
                chat_id,
                "JARVIS waking up." if lowered == "/wake" else "JARVIS entering warm standby.",
            )
            return
        if lowered == "/briefing":
            await self._on_user_text("Give me my morning briefing now.")
            return

        await self._on_user_text(text)

    async def _try_pairing(self, *, text: str, user_id: int, chat_id: int) -> bool:
        if not self._pairing_code or time.monotonic() > self._pairing_expires_mono:
            return False
        candidate = text.strip()
        if candidate.lower().startswith("/pair"):
            candidate = candidate[5:].strip()
        if not candidate or not candidate.isdigit() or len(candidate) != 6:
            return False
        if not secrets.compare_digest(candidate, self._pairing_code):
            return False

        cfg = self._settings.telegram
        if user_id not in cfg.allowed_user_ids:
            cfg.allowed_user_ids.append(user_id)
        if chat_id not in cfg.allowed_chat_ids:
            cfg.allowed_chat_ids.append(chat_id)
        self._pairing_code = ""
        self._pairing_expires_iso = ""
        save_user_settings(self._settings)
        await self.send_message(
            chat_id,
            f"Paired cleanly! User {user_id} is now authorized for JARVIS alerts and approvals.",
        )
        return True

    async def _handle_callback_query(self, cb: dict[str, Any]) -> None:
        cb_id = str(cb.get("id") or "").strip()
        sender = cb.get("from") or {}
        msg = cb.get("message") or {}
        chat = msg.get("chat") or {}
        data = str(cb.get("data") or "").strip()
        try:
            user_id = int(sender["id"])
            chat_id = int(chat["id"])
        except (KeyError, TypeError, ValueError):
            if cb_id:
                await self._api_call(
                    "answerCallbackQuery",
                    {"callback_query_id": cb_id, "text": "Invalid request.", "show_alert": True},
                )
            return

        if not self._is_authorized(user_id, chat_id):
            if cb_id:
                await self._api_call(
                    "answerCallbackQuery",
                    {"callback_query_id": cb_id, "text": "Unauthorized.", "show_alert": True},
                )
            return

        parts = data.split(":")
        if len(parts) != 3 or parts[0] != "cfm" or parts[2] not in {"0", "1"}:
            if cb_id:
                await self._api_call(
                    "answerCallbackQuery",
                    {"callback_query_id": cb_id, "text": "Unsupported button action."},
                )
            return

        req_id = parts[1]
        approved = parts[2] == "1"
        resolved = await self._broker.resolve(
            approved=approved, channel="telegram", request_id=req_id
        )
        ack = (
            ("Approved via Telegram." if approved else "Denied via Telegram.")
            if resolved
            else "Already resolved or expired."
        )
        if cb_id:
            await self._api_call(
                "answerCallbackQuery", {"callback_query_id": cb_id, "text": ack}
            )
        msg_id = msg.get("message_id")
        if msg_id is not None:
            await self._api_call(
                "editMessageReplyMarkup",
                {
                    "chat_id": chat_id,
                    "message_id": int(msg_id),
                    "reply_markup": {"inline_keyboard": []},
                },
            )

    def _on_transcript_event(self, event: TranscriptEvent) -> None:
        if not self._settings.telegram.forward_assistant_replies or not self._can_send():
            return
        if event.speaker != "jarvis" or not event.is_final:
            return
        clean = event.text.strip()
        if not clean or clean == self._last_forwarded_reply:
            return
        self._last_forwarded_reply = clean
        self._spawn_bg(self._broadcast_text(f"JARVIS: {clean}"))

    def _on_confirmation_required(self, event: ConfirmationRequiredEvent) -> None:
        if not self._settings.telegram.forward_confirmations or not self._can_send():
            return
        lines = [
            f"Approval Required (Step {event.step}/{event.total_steps})",
            f"Tool: {event.tool_name} [{event.risk_tier.upper()}]",
            f"Action: {event.summary}",
        ]
        if event.warning_message:
            lines.append(f"WARNING: {event.warning_message}")
        markup = {
            "inline_keyboard": [
                [
                    {"text": "Approve", "callback_data": f"cfm:{event.request_id}:1"},
                    {"text": "Deny", "callback_data": f"cfm:{event.request_id}:0"},
                ]
            ]
        }

        async def _send() -> None:
            sent = await self._broadcast_text("\n".join(lines), reply_markup=markup)
            for cid, mid in sent.items():
                self._pending_confirm_msgs[event.request_id] = (cid, mid)

        self._spawn_bg(_send())

    def _on_confirmation_resolved(self, event: ConfirmationResponseEvent) -> None:
        self._resolved_confirm_ids.add(event.request_id)
        pair = self._pending_confirm_msgs.pop(event.request_id, None)
        if pair is None or not self._token():
            return
        cid, mid = pair
        self._spawn_bg(
            self._api_call(
                "editMessageReplyMarkup",
                {
                    "chat_id": cid,
                    "message_id": mid,
                    "reply_markup": {"inline_keyboard": []},
                },
            )
        )

    def _on_reminder_triggered(self, event: ReminderTriggeredEvent) -> None:
        if not self._settings.telegram.forward_alerts or not self._can_send():
            return
        self._spawn_bg(
            self._broadcast_text(f"{event.kind.title()} Due: {event.title}")
        )

    def _on_workflow_triggered(self, event: WorkflowTriggeredEvent) -> None:
        if not self._settings.telegram.forward_alerts or not self._can_send():
            return
        self._spawn_bg(
            self._broadcast_text(f"Routine '{event.workflow_name}': {event.summary}")
        )

    def _on_system_alert(self, event: SystemAlertEvent) -> None:
        if not self._settings.telegram.forward_alerts or not self._can_send():
            return
        if event.level in {"warning", "error"}:
            self._spawn_bg(self._broadcast_text(f"[{event.level.upper()}] {event.message}"))


__all__ = [
    "TELEGRAM_BOT_SECRET_KEY",
    "TelegramGatewayService",
    "resolve_telegram_bot_token",
    "save_telegram_bot_token",
]
