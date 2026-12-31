"""Tests for Inch 27 always-on Telegram Bot gateway, pairing, Tier-2/3 approvals & parity."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette

from jarvis.brain.base import SessionEngine
from jarvis.brain.session_manager import SessionManager
from jarvis.cli.parser import build_repl_parser
from jarvis.config.settings import load_settings
from jarvis.connectors.telegram_gateway import (
    TelegramGatewayService,
    resolve_telegram_bot_token,
    save_telegram_bot_token,
)
from jarvis.core.event_bus import EventBus
from jarvis.core.events import (
    ReminderTriggeredEvent,
    SystemAlertEvent,
    TranscriptEvent,
    WorkflowTriggeredEvent,
)
from jarvis.native_app import NativeBridge, ensure_qt_application
from jarvis.security.confirmation import ConfirmationBroker
from jarvis.security.dpapi_secrets import DPAPISecretStore
from jarvis.security.tiers import RiskTier
from jarvis.web.routes_workspace import build_workspace_routes


class _FakeTelegramServer:
    def __init__(self, updates_queue: list[list[dict[str, Any]]] | None = None) -> None:
        self.updates_queue = list(updates_queue or [])
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._msg_seq = 100

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        self.calls.append((method, body))
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "jarvis_test_bot"}})
        if method == "getUpdates":
            batch = self.updates_queue.pop(0) if self.updates_queue else []
            return httpx.Response(200, json={"ok": True, "result": batch})
        if method == "sendMessage":
            self._msg_seq += 1
            return httpx.Response(
                200,
                json={"ok": True, "result": {"message_id": self._msg_seq}},
            )
        if method in {"answerCallbackQuery", "editMessageReplyMarkup"}:
            return httpx.Response(200, json={"ok": True, "result": True})
        return httpx.Response(404, json={"ok": False, "description": "unknown method"})

    def factory(self, timeout: float = 10.0) -> httpx.AsyncClient:
        transport = httpx.MockTransport(self.handler)
        return httpx.AsyncClient(transport=transport, timeout=timeout)


def test_telegram_token_dpapi_and_env_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    store = DPAPISecretStore(
        tmp_path / "data" / "secrets.dpapi",
        protect_fn=lambda b: b[::-1],
        unprotect_fn=lambda b: b[::-1],
    )
    assert resolve_telegram_bot_token(settings, dpapi_store=store) is None

    kind = save_telegram_bot_token(settings, "123456:TEST_TOKEN", dpapi_store=store)
    assert kind == "dpapi"
    assert resolve_telegram_bot_token(settings, dpapi_store=store) == "123456:TEST_TOKEN"

    save_telegram_bot_token(settings, "", dpapi_store=store)
    assert resolve_telegram_bot_token(settings, dpapi_store=store) is None


async def test_telegram_pairing_allowlist_and_command_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.telegram.enabled = True
    bus = EventBus()
    broker = ConfirmationBroker(bus, timeout_seconds=5)
    received_texts: list[str] = []
    fake_tg = _FakeTelegramServer()

    async def _on_text(txt: str) -> None:
        received_texts.append(txt)

    gw = TelegramGatewayService(
        settings,
        event_bus=bus,
        confirmation_broker=broker,
        on_user_text=_on_text,
        on_status_query=lambda: {"state": "LISTENING", "is_offline": False, "session_tokens": 99},
        http_client_factory=fake_tg.factory,
        token_resolver=lambda: "12345:MOCK_BOT",
    )
    await gw.start()
    try:
        # 1. Unauthorized message is rejected and never reaches session text handler
        await gw.process_update(
            {
                "update_id": 1,
                "message": {"chat": {"id": 555}, "from": {"id": 777}, "text": "open notepad"},
            }
        )
        assert received_texts == []
        assert any(
            m == "sendMessage" and "Unauthorized" in b["text"] for m, b in fake_tg.calls
        )

        # 2. Generate 6-digit pairing code and pair via `/pair <code>`
        pair_info = gw.generate_pairing_code()
        code = pair_info["code"]
        assert len(code) == 6 and code.isdigit()

        await gw.process_update(
            {
                "update_id": 2,
                "message": {"chat": {"id": 555}, "from": {"id": 777}, "text": f"/pair {code}"},
            }
        )
        assert 777 in settings.telegram.allowed_user_ids
        assert 555 in settings.telegram.allowed_chat_ids
        assert gw.get_status()["paired_count"] == 1

        # 3. Authorized command `/status` and normal instruction reach JARVIS
        await gw.process_update(
            {
                "update_id": 3,
                "message": {"chat": {"id": 555}, "from": {"id": 777}, "text": "/status"},
            }
        )
        assert any(
            m == "sendMessage" and "LISTENING" in b["text"] and "99" in b["text"]
            for m, b in fake_tg.calls
        )

        await gw.process_update(
            {
                "update_id": 4,
                "message": {"chat": {"id": 555}, "from": {"id": 777}, "text": "check calendar"},
            }
        )
        assert received_texts == ["check calendar"]

        # 4. Outbound EventBus alerts & assistant reply forward cleanly
        await bus.publish(
            TranscriptEvent(speaker="jarvis", text="Meeting at 4 PM.", is_final=True, source="t")
        )
        await bus.publish(
            ReminderTriggeredEvent(
                alert_id=1, kind="timer", title="Tea break", fired_at="10:00", source="t"
            )
        )
        await bus.publish(
            WorkflowTriggeredEvent(
                workflow_id="wf1",
                workflow_name="Morning Briefing",
                trigger_source="schedule",
                status="succeeded",
                summary="2 emails, 1 task",
                source="t",
            )
        )
        await bus.publish(
            SystemAlertEvent(level="warning", message="High memory usage", source="t")
        )
        await asyncio.sleep(0.05)

        sent_texts = [b["text"] for m, b in fake_tg.calls if m == "sendMessage"]
        assert any("Meeting at 4 PM." in t for t in sent_texts)
        assert any("Timer Due: Tea break" in t for t in sent_texts)
        assert any("Morning Briefing" in t for t in sent_texts)
        assert any("High memory usage" in t for t in sent_texts)
    finally:
        await gw.stop()


async def test_telegram_inline_tier2_and_tier3_confirmation_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.telegram.enabled = True
    settings.telegram.allowed_user_ids = [777]
    settings.telegram.allowed_chat_ids = [555]

    bus = EventBus()
    broker = ConfirmationBroker(bus, timeout_seconds=5)
    fake_tg = _FakeTelegramServer()

    gw = TelegramGatewayService(
        settings,
        event_bus=bus,
        confirmation_broker=broker,
        on_user_text=lambda _t: asyncio.sleep(0),
        http_client_factory=fake_tg.factory,
        token_resolver=lambda: "12345:MOCK_BOT",
    )
    await gw.start()
    try:
        # Tier-2 1-tap approval from Telegram inline button
        task_t2 = asyncio.create_task(
            broker.request_confirmation("send_email", "Send status email", RiskTier.CONFIRM)
        )
        await asyncio.sleep(0.05)
        req_id_1 = broker.pending_ids[0]
        send_calls = [b for m, b in fake_tg.calls if m == "sendMessage"]
        assert "reply_markup" in send_calls[-1]
        kb = send_calls[-1]["reply_markup"]["inline_keyboard"][0]
        assert kb[0]["callback_data"] == f"cfm:{req_id_1}:1"

        await gw.process_update(
            {
                "update_id": 10,
                "callback_query": {
                    "id": "cb1",
                    "from": {"id": 777},
                    "message": {"message_id": 101, "chat": {"id": 555}},
                    "data": f"cfm:{req_id_1}:1",
                },
            }
        )
        approved1, chan1 = await task_t2
        assert approved1 is True
        assert chan1 == "telegram"

        # Tier-3 2-step flow: Step 1 approved -> Step 2 warning arrives -> Step 2 denied
        task_s1 = asyncio.create_task(
            broker.request_confirmation(
                "delete_file",
                "Delete secret.txt",
                RiskTier.RESTRICTED,
                step=1,
                total_steps=2,
            )
        )
        await asyncio.sleep(0.05)
        req_s1 = broker.pending_ids[0]
        await gw.process_update(
            {
                "update_id": 11,
                "callback_query": {
                    "id": "cb2",
                    "from": {"id": 777},
                    "message": {"message_id": 102, "chat": {"id": 555}},
                    "data": f"cfm:{req_s1}:1",
                },
            }
        )
        ok_s1, ch_s1 = await task_s1
        assert ok_s1 is True and ch_s1 == "telegram"

        task_s2 = asyncio.create_task(
            broker.request_confirmation(
                "delete_file",
                "Delete secret.txt",
                RiskTier.RESTRICTED,
                step=2,
                total_steps=2,
                warning_message="Confirm permanent recycle bin move.",
            )
        )
        await asyncio.sleep(0.05)
        req_s2 = broker.pending_ids[0]
        send_calls2 = [b for m, b in fake_tg.calls if m == "sendMessage"]
        assert "Step 2/2" in send_calls2[-1]["text"]
        assert "Confirm permanent recycle bin move." in send_calls2[-1]["text"]

        await gw.process_update(
            {
                "update_id": 12,
                "callback_query": {
                    "id": "cb3",
                    "from": {"id": 777},
                    "message": {"message_id": 103, "chat": {"id": 555}},
                    "data": f"cfm:{req_s2}:0",
                },
            }
        )
        ok_s2, ch_s2 = await task_s2
        assert ok_s2 is False and ch_s2 == "telegram"

        # Unauthorized callback query must NOT resolve a pending confirmation
        task_unauth = asyncio.create_task(
            broker.request_confirmation("run_command", "Run dir", RiskTier.CONFIRM)
        )
        await asyncio.sleep(0.05)
        req_unauth = broker.pending_ids[0]
        await gw.process_update(
            {
                "update_id": 13,
                "callback_query": {
                    "id": "cb4",
                    "from": {"id": 999999},
                    "message": {"message_id": 104, "chat": {"id": 999999}},
                    "data": f"cfm:{req_unauth}:1",
                },
            }
        )
        assert req_unauth in broker.pending_ids
        assert await broker.resolve(False, "gui", request_id=req_unauth) is True
        await task_unauth
    finally:
        await gw.stop()


async def test_telegram_polling_loop_and_web_cli_bridge_parity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.ensure_runtime_dirs()

    class _DummyEngine(SessionEngine):
        is_connected = False

        def set_audio_callback(self, cb: Any) -> None:
            pass

        def set_turn_metrics_callback(self, cb: Any) -> None:
            pass

        def set_tool_call_callback(self, cb: Any) -> None:
            pass

        def set_disconnect_callback(self, cb: Any) -> None:
            pass

        def set_session_resumption_callback(self, cb: Any) -> None:
            pass

        def set_go_away_callback(self, cb: Any) -> None:
            pass

        async def connect(self, s: str, tools: Any = None, handle: str | None = None) -> None:
            pass

        async def disconnect(self) -> None:
            pass

        async def send_audio(self, pcm: bytes) -> None:
            pass

        async def send_audio_end(self) -> None:
            pass

        async def send_text(self, text: str) -> None:
            pass

        async def send_system_cue(self, text: str) -> None:
            pass

        async def send_video_frame(self, jpeg: bytes) -> None:
            pass

        async def send_tool_responses(self, responses: Any) -> None:
            pass

        async def update_context(self, s: str | None = None, t: Any = None) -> None:
            pass

        async def cancel_active_turn(self) -> None:
            pass

    class _DummyCapture:
        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

        async def switch_device(self, _d: Any) -> Any:
            return None

        async def frames(self):
            if False:
                yield b""

    class _DummyPlayback:
        class _Ring:
            available_bytes = 0

        ring_buffer = _Ring()

        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

        async def switch_device(self, _d: Any) -> Any:
            return None

        def enqueue(self, d: bytes) -> int:
            return len(d)

        async def drain(self) -> None:
            pass

    bus = EventBus()
    mgr = SessionManager(
        settings,
        event_bus=bus,
        capture=_DummyCapture(),  # type: ignore[arg-type]
        playback=_DummyPlayback(),  # type: ignore[arg-type]
        engine=_DummyEngine(),
        offline_engine=_DummyEngine(),
    )

    # 1. Web API endpoints
    class _FakePanel:
        session_manager = mgr

    app_asgi = Starlette(routes=build_workspace_routes(_FakePanel()))  # type: ignore[arg-type]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_asgi), base_url="http://testserver"
    ) as client:
        r_stat = await client.get("/api/workspace/telegram/status")
        assert r_stat.status_code == 200
        assert r_stat.json()["enabled"] is False

        r_pair = await client.post("/api/workspace/telegram/pair", json={})
        assert r_pair.status_code == 200
        assert len(r_pair.json()["code"]) == 6

        r_cfg = await client.post(
            "/api/workspace/telegram/config",
            json={"enabled": True, "forward_alerts": False},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["enabled"] is True
        assert r_cfg.json()["forward_alerts"] is False

    # 2. CLI parser supports all telegram actions cleanly
    repl = build_repl_parser()
    assert repl.parse_args(["telegram", "status"]).cli_action == "status"
    assert repl.parse_args(["telegram", "pair"]).cli_action == "pair"
    assert repl.parse_args(["telegram", "set-token", "123:ABC"]).token == "123:ABC"

    # 3. NativeBridge properties & slots
    _qt = ensure_qt_application(["--offscreen"])
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    t = threading.Thread(
        target=lambda: (asyncio.set_event_loop(loop), ready.set(), loop.run_forever()),
        daemon=True,
    )
    t.start()
    ready.wait()
    bridge = NativeBridge(settings)
    bridge.attach(mgr, bus, loop)
    try:
        bridge.startTelegramPairing()
        assert len(bridge.telegramPairingCode) == 6
        bridge.unpairTelegramAll()
        assert bridge.telegramPairedCount == 0
    finally:
        bridge.detach()
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=5.0)
