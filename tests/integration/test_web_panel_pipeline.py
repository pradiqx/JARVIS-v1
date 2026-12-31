"""Integration tests for SessionManager <-> WebControlServer WS, Tool Playground & Panic."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
import websockets
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.core.events import AssistantState


class _RecordingTextEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.sent_texts: list[str] = []

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)


async def test_session_manager_web_server_ws_tool_playground_confirmation_and_panic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.safety_preset = "balanced"
    settings.web.port = 18870

    bus = EventBus()
    engine = _RecordingTextEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=True,
    )

    await mgr.start(start_sleeping=False)
    try:
        base_url = mgr.web_url
        assert base_url.startswith("http://127.0.0.1:")
        token = mgr.web_server.auth.launch_token
        headers = {"Authorization": f"Bearer {token}"}
        ws_url = base_url.replace("http://", "ws://") + f"/ws?token={token}"

        async with (
            httpx.AsyncClient(base_url=base_url, headers=headers) as client,
            websockets.connect(ws_url) as ws,
        ):
            # 1. Initial WebSocket snapshot frame
            first_pkt = json.loads(await asyncio.wait_for(ws.recv(), timeout=3.0))
            assert first_pkt["type"] == "snapshot"
            assert first_pkt["payload"]["state"] == AssistantState.LISTENING.value

            # 2. Send text message -> recorded in engine & broadcast over WS
            post_txt = await client.post("/api/session/text", json={"text": "Hello Web Panel"})
            assert post_txt.status_code == 200
            assert "Hello Web Panel" in engine.sent_texts

            # 3. Interactive Tool Playground Tier-2 enforcement on write_text_file
            target_file = tmp_path / "web_tool_test.txt"
            exec_task = asyncio.create_task(
                client.post(
                    "/api/tools/execute",
                    json={
                        "tool_name": "write_text_file",
                        "args": {"path": str(target_file), "content": "Approved from Web Studio"},
                    },
                )
            )

            # Wait for confirm_req frame over live WebSocket, then approve via REST
            confirm_req_id = None
            deadline = asyncio.get_running_loop().time() + 4.0
            while asyncio.get_running_loop().time() < deadline:
                raw = await asyncio.wait_for(ws.recv(), timeout=4.0)
                pkt = json.loads(raw)
                if pkt["type"] == "confirm_req":
                    confirm_req_id = pkt["payload"]["request_id"]
                    assert pkt["payload"]["tool_name"] == "write_text_file"
                    break
            assert confirm_req_id is not None

            res_ack = await client.post(
                f"/api/confirmations/{confirm_req_id}/resolve",
                json={"approved": True},
            )
            assert res_ack.status_code == 200
            assert res_ack.json()["resolved"] is True

            exec_resp = await asyncio.wait_for(exec_task, timeout=4.0)
            assert exec_resp.status_code == 200
            assert exec_resp.json()["response"]["success"] is True
            assert target_file.read_text(encoding="utf-8") == "Approved from Web Studio"

            # Audit log recorded the Web Tool Playground execution
            audit_data = (await client.get("/api/audit?q=write_text_file")).json()
            assert any(
                e["tool_name"] == "write_text_file" and e["decision"] == "allowed"
                for e in audit_data["entries"]
            )

            # 4. Privacy Lockdown Panic Button disables Vision, turns Incognito ON, and mutes Mic
            await mgr.vision_controller.enable(target="primary", streaming=False, reason="test")
            assert mgr.vision_controller.enabled is True
            panic = (
                await client.post("/api/session/action", json={"action": "panic_privacy"})
            ).json()
            assert panic["vision_enabled"] is False
            assert panic["incognito"] is True
            assert panic["muted"] is True
            # 5. Live PC Deck window close MUST go through ToolExecutor Tier-2 confirmation
            from jarvis.tools.builtin.apps_launcher import RunningWindow, WindowsAppLauncherBackend

            closed_hwnds: list[int] = []
            monkeypatch.setattr(
                WindowsAppLauncherBackend,
                "list_running_windows",
                lambda _self: [
                    RunningWindow(
                        pid=1234, process_name="notepad.exe", title="Notes - Notepad", hwnd=999
                    )
                ],
            )
            monkeypatch.setattr(
                WindowsAppLauncherBackend,
                "close_window",
                lambda _self, hwnd: closed_hwnds.append(hwnd) or True,
            )
            close_task = asyncio.create_task(
                client.post("/api/pc/windows/close", json={"target": "notepad.exe"})
            )
            close_req_id = None
            close_deadline = asyncio.get_running_loop().time() + 4.0
            while asyncio.get_running_loop().time() < close_deadline:
                pkt = json.loads(await asyncio.wait_for(ws.recv(), timeout=4.0))
                if pkt["type"] == "confirm_req" and pkt["payload"]["tool_name"] == "close_app":
                    close_req_id = pkt["payload"]["request_id"]
                    break
            assert close_req_id is not None
            await client.post(
                f"/api/confirmations/{close_req_id}/resolve",
                json={"approved": True},
            )
            close_resp = await asyncio.wait_for(close_task, timeout=4.0)
            assert close_resp.status_code == 200
            assert close_resp.json()["response"]["success"] is True
            assert 999 in closed_hwnds
            # 6. Structured ToolResultEvent data broadcast over WebSocket for UI cards
            sys_resp = await client.post(
                "/api/tools/execute",
                json={"tool_name": "get_system_status", "args": {}},
            )
            assert sys_resp.status_code == 200
            tool_res_pkt = None
            res_deadline = asyncio.get_running_loop().time() + 4.0
            while asyncio.get_running_loop().time() < res_deadline:
                pkt = json.loads(await asyncio.wait_for(ws.recv(), timeout=4.0))
                if (
                    pkt["type"] == "tool_res"
                    and pkt["payload"].get("tool_name") == "get_system_status"
                ):
                    tool_res_pkt = pkt["payload"]
                    break
            assert tool_res_pkt is not None
            assert tool_res_pkt["success"] is True
            assert "cpu_percent" in tool_res_pkt["data"]
    finally:
        await mgr.stop()


async def test_web_pc_power_tier3_double_confirm_and_clipboard_pipeline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    from typing import Any

    import httpx
    import websockets
    from tests.integration.test_state_machine_and_session import (
        _ControllableCapture,
        _FakePlayback,
        _LifecycleEngine,
    )

    from jarvis.audio import SileroVADDetector, WakeWordDetector
    from jarvis.brain.session_manager import SessionManager
    from jarvis.config import load_settings
    from jarvis.core import EventBus
    from jarvis.tools.builtin.apps_launcher import WindowsAppLauncherBackend
    from jarvis.tools.builtin.files_clipboard import (
        WindowsClipboardBackend,
        WindowsFileOpsBackend,
    )
    from jarvis.tools.builtin.system_control import WindowsSystemBackend

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.port = 18779
    bus = EventBus()

    power_calls: list[tuple[str, int]] = []
    clipboard_writes: list[str] = []
    recycled_paths: list[str] = []
    launched_apps: list[str] = []

    monkeypatch.setattr(
        WindowsSystemBackend,
        "power_action",
        lambda _self, action, delay=0: power_calls.append((action, delay)) or f"{action} ok",
    )
    monkeypatch.setattr(
        WindowsClipboardBackend,
        "write_text",
        lambda _self, text: clipboard_writes.append(text),
    )
    monkeypatch.setattr(
        WindowsFileOpsBackend,
        "recycle_path",
        lambda _self, target: recycled_paths.append(str(target)),
    )
    monkeypatch.setattr(
        WindowsAppLauncherBackend,
        "launch_target",
        lambda _self, target: launched_apps.append(target),
    )

    victim_file = tmp_path / "trash_me.txt"
    victim_file.write_text("temporary artifact", encoding="utf-8")

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=_LifecycleEngine(),
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=True,
    )
    await mgr.start()
    server = mgr.web_server
    assert server is not None
    try:
        headers = {"Authorization": f"Bearer {server.auth.launch_token}"}
        ws_url = server.base_url.replace("http://", "ws://", 1) + (
            f"/ws?token={server.auth.launch_token}"
        )

        async def _next_confirm(ws: Any) -> dict[str, Any]:
            async with asyncio.timeout(5.0):
                while True:
                    pkt = json.loads(await ws.recv())
                    if pkt["type"] == "confirm_req":
                        return dict(pkt["payload"])

        async with (
            websockets.connect(ws_url) as ws,
            httpx.AsyncClient(base_url=server.base_url, headers=headers, timeout=8.0) as client,
        ):
            # 1. PC Power Action must trigger Tier-3 2x confirmation before executing
            power_task = asyncio.create_task(
                client.post("/api/pc/power", json={"action": "lock", "delay_seconds": 0})
            )
            req1 = await _next_confirm(ws)
            assert req1["tool_name"] == "power_control"
            assert req1["risk_tier"] == "restricted"
            assert req1["step"] == 1
            assert req1["total_steps"] == 2
            assert req1["warning_message"]
            assert power_calls == []

            r1 = await client.post(
                f"/api/confirmations/{req1['request_id']}/resolve",
                json={"approved": True},
            )
            assert r1.status_code == 200

            req2 = await _next_confirm(ws)
            assert req2["tool_name"] == "power_control"
            assert req2["risk_tier"] == "restricted"
            assert req2["step"] == 2
            assert req2["total_steps"] == 2
            assert "FINAL WARNING" in req2["warning_message"]
            assert power_calls == []

            r2 = await client.post(
                f"/api/confirmations/{req2['request_id']}/resolve",
                json={"approved": True},
            )
            assert r2.status_code == 200

            power_resp = await power_task
            assert power_resp.status_code == 200
            assert power_resp.json()["response"]["success"] is True
            assert power_calls == [("lock", 0)]

            # 2. Recycle Bin deletion triggers Tier-2 confirmation via ToolExecutor
            del_task = asyncio.create_task(
                client.post("/api/pc/files/delete", json={"path": str(victim_file)})
            )
            del_req = await _next_confirm(ws)
            assert del_req["tool_name"] == "delete_file"
            assert del_req["step"] == 1
            assert del_req["total_steps"] == 1
            assert recycled_paths == []

            r_del = await client.post(
                f"/api/confirmations/{del_req['request_id']}/resolve",
                json={"approved": True},
            )
            assert r_del.status_code == 200
            del_resp = await del_task
            assert del_resp.status_code == 200
            assert del_resp.json()["response"]["success"] is True
            assert len(recycled_paths) == 1

            # 3. Under Strict preset, clipboard write triggers Tier-2 confirmation
            strict_resp = await client.patch(
                "/api/settings",
                json={"web": {"safety_preset": "strict"}},
            )
            assert strict_resp.status_code == 200

            clip_task = asyncio.create_task(
                client.post("/api/pc/clipboard", json={"text": "Vanakkam JARVIS"})
            )
            clip_req = await _next_confirm(ws)
            assert clip_req["tool_name"] == "clipboard"
            assert clip_req["step"] == 1
            assert clip_req["total_steps"] == 1
            assert clipboard_writes == []

            r_clip = await client.post(
                f"/api/confirmations/{clip_req['request_id']}/resolve",
                json={"approved": True},
            )
            assert r_clip.status_code == 200
            clip_resp = await clip_task
            assert clip_resp.status_code == 200
            assert clip_resp.json()["response"]["success"] is True
            assert clipboard_writes == ["Vanakkam JARVIS"]

            # 4. Aliased App Launch runs through ToolExecutor (requires confirmation in strict mode)
            app_task = asyncio.create_task(
                client.post("/api/pc/apps/launch", json={"app_name": "notepad"})
            )
            app_req = await _next_confirm(ws)
            assert app_req["tool_name"] == "open_app"
            assert (
                await client.post(
                    f"/api/confirmations/{app_req['request_id']}/resolve",
                    json={"approved": True},
                )
            ).status_code == 200
            app_resp = await app_task
            assert app_resp.status_code == 200
            assert app_resp.json()["response"]["success"] is True
            assert len(launched_apps) == 1

            # 5. Google Workspace Gmail Send (Tier-2 1-step) & Trash (Tier-3 2-step) over WS
            monkeypatch.setattr(
                "jarvis.connectors.builtin_adapters._default_http_factory",
                lambda timeout=20.0: (
                    lambda: httpx.AsyncClient(
                        transport=httpx.MockTransport(
                            lambda req: httpx.Response(200, json={"id": "msg-ok"})
                        )
                    )
                ),
            )
            mgr.connector_manager.oauth_manager._store.set_secret("GOOGLE_ACCESS_TOKEN", "int-tok")
            mgr.connector_manager.oauth_manager._store.set_secret("GMAIL_ADDRESS", "int@gmail.com")
            await mgr.connector_manager.toggle_gallery_preset("google_workspace", enabled=True)

            send_task = asyncio.create_task(
                client.post(
                    "/api/workspace/gmail/send",
                    json={"to": "user@example.com", "subject": "Hello", "body": "Approved"},
                )
            )
            send_req = await _next_confirm(ws)
            assert send_req["tool_name"] == "conn_gmail_send"
            assert send_req["step"] == 1
            assert send_req["total_steps"] == 1
            assert (
                await client.post(
                    f"/api/confirmations/{send_req['request_id']}/resolve",
                    json={"approved": True},
                )
            ).status_code == 200
            send_resp = await send_task
            assert send_resp.status_code == 200
            assert send_resp.json()["sent"] is True

            trash_task = asyncio.create_task(
                client.post(
                    "/api/workspace/gmail/modify",
                    json={"message_id": "msg-ok", "action": "trash"},
                )
            )
            tr1 = await _next_confirm(ws)
            assert tr1["tool_name"] == "conn_gmail_modify"
            assert tr1["step"] == 1
            assert tr1["total_steps"] == 2
            await client.post(
                f"/api/confirmations/{tr1['request_id']}/resolve",
                json={"approved": True},
            )
            tr2 = await _next_confirm(ws)
            assert tr2["step"] == 2
            assert tr2["total_steps"] == 2
            await client.post(
                f"/api/confirmations/{tr2['request_id']}/resolve",
                json={"approved": True},
            )
            trash_resp = await trash_task
            assert trash_resp.status_code == 200
            assert trash_resp.json()["updated"] is True
    finally:
        await mgr.stop()
