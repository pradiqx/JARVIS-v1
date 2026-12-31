"""Unit & integration tests for autonomous GUI controller, tool, WS, REST, and Swarm."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from starlette.testclient import TestClient
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.tools.base import ToolResultPayload
from jarvis.tools.builtin.gui_control import GuiControlArgs, GuiControlTool
from jarvis.web.gui_controller import (
    MAX_SWARM_CONCURRENCY,
    MAX_WIDGETS,
    GuiAutonomousController,
    is_protected_target,
)
from jarvis.web.server import WebControlServer


def _make_manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SessionManager:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.port = 18890
    bus = EventBus()
    return SessionManager(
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


async def test_persistence_roundtrip_and_corrupt_json_ignored(tmp_path: Path) -> None:
    state_file = tmp_path / "gui_state.json"

    # Missing file loads defaults cleanly
    ctrl = GuiAutonomousController(state_file)
    snap = ctrl.get_state()
    assert snap["paused"] is False
    assert snap["has_custom_layout"] is False
    assert snap["layout"] == {
        "active_tab": "home",
        "command_section": "chat",
        "activity_section": "approvals",
        "order": {},
        "spans": {},
        "hidden": [],
        "pinned": [],
        "open_panels": [],
        "panel_slots": {},
    }
    assert snap["widgets"] == []

    # Mutate & verify reload
    await ctrl.set_paused(True)
    await ctrl.navigate(tab="systems", command_section="tools", activity_section="settings")
    await ctrl.layout_move("home", "timers", 0)
    await ctrl.layout_resize("voice", 2)
    await ctrl.layout_hide("activity", True)
    await ctrl.layout_pin("system", True)
    res = await ctrl.spawn_widget(
        widget_type="kpi",
        title="CPU",
        data={"value": "12%"},
        widget_id="w_cpu",
        x=100,
        y=120,
        w=280,
        h=160,
        tone="active",
        pinned=True,
    )
    assert res["ok"] is True

    reloaded = GuiAutonomousController(state_file)
    rs = reloaded.get_state()
    assert rs["paused"] is True
    assert rs["has_custom_layout"] is True
    assert rs["layout"]["active_tab"] == "systems"
    assert rs["layout"]["command_section"] == "tools"
    assert rs["layout"]["activity_section"] == "settings"
    assert rs["layout"]["order"] == {"home": ["timers"]}
    assert rs["layout"]["spans"] == {"voice": 2}
    assert rs["layout"]["hidden"] == ["activity"]
    assert rs["layout"]["pinned"] == ["system"]
    assert len(rs["widgets"]) == 1
    assert rs["widgets"][0]["id"] == "w_cpu"
    assert rs["widgets"][0]["tone"] == "active"

    # Corrupt JSON does not crash load
    state_file.write_text("{not valid json!!!", encoding="utf-8")
    recovered = GuiAutonomousController(state_file)
    assert recovered.paused is False
    assert recovered.get_state()["widgets"] == []


async def test_paused_kill_switch_and_protected_target_guards(tmp_path: Path) -> None:
    ctrl = GuiAutonomousController(tmp_path / "gui_state.json")
    tool = GuiControlTool(controller=ctrl)

    for bad_id in (
        "confirm-approve",
        "confirm-deny",
        "CONFIRM_APPROVE",
        "confirm_deny_btn",
        "confirmation-modal",
        "approval-approve-abc",
        "approval-deny-123",
        "my-protected-btn",
    ):
        assert is_protected_target(bad_id) is True
        err = tool.validate_safety(GuiControlArgs(action="click", target_id=bad_id))
        assert err is not None and "protected" in err.lower()
        res = await tool.execute(GuiControlArgs(action="click", target_id=bad_id))
        assert res.success is False
        assert "protected" in (res.error or "").lower()

    assert is_protected_target("tab-home") is False
    assert is_protected_target("btn-home-send") is False

    # Pause blocks mutating tool actions, keeps read-only & user actions working
    await ctrl.set_paused(True)
    for action_kwargs in (
        {"action": "navigate", "tab": "command"},
        {"action": "layout_move", "section": "home", "item_id": "voice", "position": 0},
        {"action": "widget_spawn", "widget_type": "note", "title": "Hi"},
        {"action": "click", "target_id": "btn-home-send"},
        {"action": "batch", "steps": [{"action": "navigate", "tab": "home"}]},
    ):
        res = await tool.execute(GuiControlArgs(**action_kwargs))
        assert res.success is False
        assert res.error == "GUI autonomous control is paused by user."
        assert res.data.get("ok") is False

    inspect_res = await tool.execute(GuiControlArgs(action="inspect"))
    assert inspect_res.success is True
    assert inspect_res.data["paused"] is True

    status_res = await tool.execute(GuiControlArgs(action="swarm_status"))
    assert status_res.success is True
    assert status_res.data["swarm_tasks"] == []

    # User actions ALWAYS work even while paused
    user_nav = await ctrl.handle_user_action({"action": "navigate", "tab": "activity"})
    assert user_nav["ok"] is True
    user_reset = await ctrl.handle_user_action({"action": "reset_layout"})
    assert user_reset["ok"] is True
    user_unpause = await ctrl.handle_user_action({"action": "set_paused", "paused": False})
    assert user_unpause["ok"] is True
    assert ctrl.paused is False


async def test_layout_crud_and_widget_crud_bounds_clamping(tmp_path: Path) -> None:
    ctrl = GuiAutonomousController(tmp_path / "gui_state.json")
    tool = GuiControlTool(controller=ctrl)

    assert ctrl.get_state()["has_custom_layout"] is False

    assert (
        await tool.execute(
            GuiControlArgs(action="layout_move", section="home", item_id="timers", position="first")
        )
    ).success is True
    assert (
        await tool.execute(
            GuiControlArgs(action="layout_move", section="home", item_id="voice", position="last")
        )
    ).success is True
    assert (
        await tool.execute(GuiControlArgs(action="layout_resize", item_id="voice", span=3))
    ).success is True
    assert (await ctrl.layout_resize("system", 99))["span"] == 3
    assert (await ctrl.layout_resize("system", -2))["span"] == 1
    assert (
        await tool.execute(GuiControlArgs(action="layout_hide", item_id="activity", hidden=True))
    ).success is True
    assert (
        await tool.execute(GuiControlArgs(action="layout_pin", item_id="timers", pinned=True))
    ).success is True
    assert ctrl.get_state()["has_custom_layout"] is True

    # Spawn widget with out-of-range coordinates -> clamped
    w_res = await tool.execute(
        GuiControlArgs(
            action="widget_spawn",
            widget_id="w_test",
            widget_type="markdown",
            title="Notes",
            data={"text": "- line 1"},
            x=-50,
            y=9999,
            w=10,
            h=5000,
            tone="warning",
        )
    )
    assert w_res.success is True
    w = w_res.data["widget"]
    assert w["x"] == 0
    assert w["y"] == 1200
    assert w["w"] == 180
    assert w["h"] == 720
    assert w["tone"] == "warning"

    # Update title without tone -> preserves existing warning tone
    upd = await tool.execute(
        GuiControlArgs(action="widget_update", widget_id="w_test", title="Updated Notes")
    )
    assert upd.success is True
    assert upd.data["widget"]["title"] == "Updated Notes"
    assert upd.data["widget"]["tone"] == "warning"

    # Move, resize, minimize, close
    mv = await tool.execute(
        GuiControlArgs(action="widget_move", widget_id="w_test", x=250, y=300)
    )
    assert mv.data["widget"]["x"] == 250 and mv.data["widget"]["y"] == 300
    rz = await tool.execute(
        GuiControlArgs(action="widget_resize", widget_id="w_test", w=420, h=260)
    )
    assert rz.data["widget"]["w"] == 420 and rz.data["widget"]["h"] == 260
    mn = await ctrl.handle_user_action({"action": "widget_minimize", "id": "w_test"})
    assert mn["widget"]["minimized"] is True
    cl = await tool.execute(GuiControlArgs(action="widget_close", widget_id="w_test"))
    assert cl.success is True

    # Max 32 widgets enforced
    for i in range(MAX_WIDGETS):
        ok_res = await ctrl.spawn_widget(widget_type="note", title=f"N{i}")
        assert ok_res["ok"] is True
    overflow = await ctrl.spawn_widget(widget_type="note", title="Overflow")
    assert overflow["ok"] is False
    assert "32" in overflow["error"]

    cleared = await tool.execute(GuiControlArgs(action="widget_clear"))
    assert cleared.success is True
    assert cleared.data["cleared"] == MAX_WIDGETS

    reset = await tool.execute(GuiControlArgs(action="layout_reset"))
    assert reset.success is True
    assert ctrl.get_state()["has_custom_layout"] is False


async def test_parallel_swarm_runner_concurrency_cancel_retry_and_clear(tmp_path: Path) -> None:
    events: list[tuple[str, dict[str, Any]]] = []
    active = 0
    peak = 0
    tool_calls_seen: list[str] = []

    async def _broadcast(msg_type: str, payload: dict[str, Any]) -> None:
        events.append((msg_type, payload))

    async def _llm_runner(prompt: str) -> str:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.06 if "slow" not in prompt else 2.0)
            if "fail" in prompt:
                raise RuntimeError("boom")
            return f"ok:{prompt}"
        finally:
            active -= 1

    class _FakeExecutor:
        async def execute_batch(self, calls: list[Any]) -> list[ToolResultPayload]:
            call = calls[0]
            tool_calls_seen.append(call.name)
            if call.name == "bad_tool":
                return [
                    ToolResultPayload(
                        call_id=call.call_id,
                        name=call.name,
                        response={"success": False, "error": "Denied by policy"},
                    )
                ]
            return [
                ToolResultPayload(
                    call_id=call.call_id,
                    name=call.name,
                    response={"success": True, "value": 42},
                )
            ]

    ctrl = GuiAutonomousController(
        tmp_path / "gui_state.json",
        max_concurrent=MAX_SWARM_CONCURRENCY,
        broadcast_fn=_broadcast,
        tool_executor=_FakeExecutor(),
        llm_runner=_llm_runner,
    )

    spawn = await ctrl.spawn_swarm(
        [
            {"kind": "llm", "title": "L1", "prompt": "p1"},
            {"kind": "llm", "title": "L2", "prompt": "p2"},
            {"kind": "llm", "title": "L3", "prompt": "p3"},
            {"kind": "llm", "title": "L4", "prompt": "p4"},
            {"kind": "llm", "title": "L5", "prompt": "fail_me"},
            {"kind": "tool", "title": "T1", "tool_name": "get_current_time", "tool_args": {}},
            {"kind": "tool", "title": "T2", "tool_name": "bad_tool", "tool_args": {}},
        ]
    )
    assert spawn["ok"] is True
    assert len(spawn["task_ids"]) == 7

    # Wait for all 7 tasks to settle
    deadline = asyncio.get_running_loop().time() + 4.0
    while asyncio.get_running_loop().time() < deadline:
        tasks = ctrl.get_state()["swarm_tasks"]
        if all(t["status"] in {"completed", "failed", "cancelled"} for t in tasks):
            break
        await asyncio.sleep(0.02)

    by_title = {t["title"]: t for t in ctrl.get_state()["swarm_tasks"]}
    assert 2 <= peak <= MAX_SWARM_CONCURRENCY
    assert by_title["L1"]["status"] == "completed"
    assert by_title["L1"]["result"] == "ok:p1"
    assert by_title["L5"]["status"] == "failed"
    assert "boom" in (by_title["L5"]["error"] or "")
    assert by_title["T1"]["status"] == "completed"
    assert by_title["T1"]["result"]["value"] == 42
    assert by_title["T2"]["status"] == "failed"
    assert "Denied by policy" in (by_title["T2"]["error"] or "")
    assert "get_current_time" in tool_calls_seen
    assert "bad_tool" in tool_calls_seen
    assert any(t == "gui_state" for t, _ in events)

    # Retry failed task & verify cancellation on slow task
    slow_spawn = await ctrl.spawn_swarm([{"kind": "llm", "title": "SLOW", "prompt": "slow_job"}])
    slow_id = slow_spawn["task_ids"][0]
    await asyncio.sleep(0.03)
    cancel_res = await ctrl.cancel_swarm(slow_id)
    assert cancel_res["ok"] is True
    assert slow_id in cancel_res["cancelled"]

    retry_res = await ctrl.retry_swarm(by_title["L1"]["id"])
    assert retry_res["ok"] is True
    await asyncio.sleep(0.15)
    refreshed = {t["title"]: t for t in ctrl.get_state()["swarm_tasks"]}
    assert refreshed["L1"]["status"] == "completed"
    assert refreshed["SLOW"]["status"] == "cancelled"

    clear_res = await ctrl.clear_finished_swarm()
    assert clear_res["ok"] is True
    assert clear_res["cleared"] == 8
    assert ctrl.get_state()["swarm_tasks"] == []

    # Shutdown cancels active jobs cleanly
    s2 = await ctrl.spawn_swarm([{"kind": "llm", "title": "SHUT", "prompt": "slow_shutdown"}])
    await asyncio.sleep(0.02)
    await ctrl.shutdown()
    shut_task = next(t for t in ctrl.get_state()["swarm_tasks"] if t["id"] == s2["task_ids"][0])
    assert shut_task["status"] == "cancelled"


async def test_batch_macro(tmp_path: Path) -> None:
    ctrl = GuiAutonomousController(tmp_path / "gui_state.json")
    tool = GuiControlTool(controller=ctrl)

    # Successful sequential batch
    res = await tool.execute(
        GuiControlArgs(
            action="batch",
            steps=[
                {"action": "navigate", "tab": "command", "command_section": "tools"},
                {"action": "widget_spawn", "widget_id": "w_b", "widget_type": "note", "title": "B"},
                {"action": "layout_pin", "item_id": "voice", "pinned": True},
            ],
        )
    )
    assert res.success is True
    assert res.data["count"] == 3
    assert ctrl.get_state()["layout"]["active_tab"] == "command"

    # Reject nested batch
    nested = await tool.execute(
        GuiControlArgs(
            action="batch",
            steps=[{"action": "batch", "steps": [{"action": "inspect"}]}],
        )
    )
    assert nested.success is False
    assert "nested" in (nested.error or "").lower()

    # Stop immediately on protected target
    blocked = await tool.execute(
        GuiControlArgs(
            action="batch",
            steps=[
                {"action": "navigate", "tab": "home"},
                {"action": "click", "target_id": "confirm-approve"},
                {"action": "navigate", "tab": "systems"},
            ],
        )
    )
    assert blocked.success is False
    assert blocked.data["stopped_at"] == 1
    assert ctrl.get_state()["layout"]["active_tab"] == "home"


def test_offline_allowlist_contains_gui_control(tmp_path: Path) -> None:
    # Verify gui_control in offline.local_tool_allowlist across settings/default/user YAML
    repo_root = Path(__file__).resolve().parents[2]
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    assert "gui_control" in settings.offline.local_tool_allowlist

    default_yaml = yaml.safe_load(
        (repo_root / "config" / "default_config.yaml").read_text(encoding="utf-8")
    )
    assert "gui_control" in default_yaml["offline"]["local_tool_allowlist"]

    user_yaml_path = repo_root / "data" / "user_settings.yaml"
    if user_yaml_path.exists():
        user_yaml = yaml.safe_load(user_yaml_path.read_text(encoding="utf-8"))
        assert "gui_control" in user_yaml["offline"]["local_tool_allowlist"]


def test_ws_bidirectional_and_rest_gui_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    server = mgr.web_server
    assert isinstance(server, WebControlServer)
    token = server.auth.launch_token
    headers = {"Authorization": f"Bearer {token}"}

    # Verify gui_control is registered in ToolRegistry
    assert mgr.tool_registry.get("gui_control") is not None

    with TestClient(server.app, base_url="http://127.0.0.1:18890") as client:
        # Unauthenticated REST rejected
        assert client.get("/api/gui/state").status_code == 401
        assert client.post("/api/gui/action", json={"action": "set_paused"}).status_code == 401

        # Authenticated REST GET/POST
        st = client.get("/api/gui/state", headers=headers)
        assert st.status_code == 200
        assert st.json()["paused"] is False
        assert st.json()["client_count"] == 0

        act = client.post(
            "/api/gui/action",
            headers=headers,
            json={"action": "set_paused", "paused": True},
        )
        assert act.status_code == 200
        assert act.json()["ok"] is True
        assert act.json()["state"]["paused"] is True

        # Reset layout & unpause work cleanly
        unpause = client.post(
            "/api/gui/action",
            headers=headers,
            json={"action": "set_paused", "paused": False},
        )
        assert unpause.status_code == 200
        assert unpause.json()["state"]["paused"] is False

        # No client connected -> dispatch returns clean error
        no_client = client.portal.call(
            lambda: server.gui_controller.dispatch_client_command(
                "click", {"target_id": "tab-home"}
            )
        )
        assert no_client["ok"] is False
        assert no_client["detail"] == "No GUI client connected."

        # Bidirectional WebSocket roundtrip
        with client.websocket_connect(f"/ws?token={token}") as ws:
            snap_pkt = ws.receive_json()
            assert snap_pkt["type"] == "snapshot"
            assert "gui_state" in snap_pkt["payload"]
            assert snap_pkt["payload"]["gui_state"]["client_count"] == 1

            # ping -> pong preserved
            ws.send_text("ping")
            assert ws.receive_json() == {"type": "pong", "payload": {}}

            # gui_client_state strips password values
            ws.send_text(
                json.dumps(
                    {
                        "type": "gui_client_state",
                        "payload": {
                            "active_tab": "home",
                            "elements": [
                                {"id": "btn-search", "label": "Search", "type": "button"},
                                {"id": "api-secret", "type": "password", "value": "topsecret"},
                            ],
                        },
                    }
                )
            )
            # Send user action over WS & wait for gui_state push
            ws.send_text(
                json.dumps(
                    {"type": "gui_user_action", "payload": {"action": "set_paused", "paused": True}}
                )
            )
            pushed = ws.receive_json()
            assert pushed["type"] == "gui_state"
            assert pushed["payload"]["paused"] is True
            elems = pushed["payload"]["live_client_state"]["elements"]
            assert elems[1]["value"] == ""

            # gui_cmd -> gui_ack roundtrip
            import concurrent.futures

            cmd_coro = server.gui_controller.dispatch_client_command(
                "click", {"target_id": "btn-search"}, timeout_s=2.0
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(client.portal.call, lambda: cmd_coro)
                cmd_pkt = ws.receive_json()
                assert cmd_pkt["type"] == "gui_cmd"
                assert cmd_pkt["payload"]["action"] == "click"
                cmd_id = cmd_pkt["payload"]["cmd_id"]
                ws.send_text(
                    json.dumps(
                        {
                            "type": "gui_ack",
                            "payload": {"cmd_id": cmd_id, "ok": True, "detail": "Clicked"},
                        }
                    )
                )
                ack_result = future.result(timeout=3.0)
                assert ack_result == {"ok": True, "detail": "Clicked"}


async def test_spatial_stage_panels_palette_sfx_and_roll_call(tmp_path: Path) -> None:
    from jarvis.config import load_settings

    settings = load_settings(ensure_dirs=False, anchor_caches=False)
    sent: list[tuple[str, dict[str, Any]]] = []

    async def _broadcast(msg_type: str, payload: dict[str, Any]) -> None:
        sent.append((msg_type, payload))
        if msg_type == "gui_cmd":
            ctrl.resolve_ack(payload["cmd_id"], True, f"ack:{payload['action']}")

    ctrl = GuiAutonomousController(
        tmp_path / "gui_state.json",
        broadcast_fn=_broadcast,
        client_count_fn=lambda: 1,
        settings=settings,
    )
    tool = GuiControlTool(controller=ctrl)

    r1 = await tool.execute(GuiControlArgs(action="panel_open", panel_id="system", slot="left"))
    r2 = await tool.execute(GuiControlArgs(action="panel_open", panel_id="roster", slot="right"))
    assert r1.success and r2.success
    assert ctrl.get_state()["layout"]["open_panels"] == ["system", "roster"]
    assert ctrl.get_state()["layout"]["panel_slots"] == {"system": "left", "roster": "right"}
    assert ctrl.get_state()["has_custom_layout"] is True

    # Reload from atomic JSON persistence
    reloaded = GuiAutonomousController(tmp_path / "gui_state.json")
    assert reloaded.get_state()["layout"]["open_panels"] == ["system", "roster"]

    r_pal = await tool.execute(GuiControlArgs(action="set_palette", palette="cyan"))
    assert r_pal.success and settings.web.theme == "cyan"

    r_sfx = await tool.execute(GuiControlArgs(action="set_sfx", enabled=True))
    assert r_sfx.success and settings.web.hud_sfx_enabled is True

    r_roll = await tool.execute(GuiControlArgs(action="roll_call"))
    assert r_roll.success and r_roll.data["ack"]["detail"] == "ack:roll_call"

    r_close = await tool.execute(GuiControlArgs(action="panel_close", panel_id="system"))
    assert r_close.success
    assert ctrl.get_state()["layout"]["open_panels"] == ["roster"]

    r_clear = await tool.execute(GuiControlArgs(action="clear_stage"))
    assert r_clear.success
    assert ctrl.get_state()["layout"]["open_panels"] == []
    assert ctrl.get_state()["layout"]["panel_slots"] == {}
