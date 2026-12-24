"""Unit and offscreen QML verification tests for Inch 11 PySide6 HUD & Floating Orb."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest
from PySide6 import QtCore, QtWidgets
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
    _StubVAD,
    _StubWake,
)

from jarvis.brain.base import TurnMetrics
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import (
    AssistantState,
    AssistantStateChangedEvent,
    AudioLevelEvent,
    EventBus,
    ScreenVisionStatusEvent,
    ToolCallRequestedEvent,
    ToolResultEvent,
    TranscriptEvent,
)
from jarvis.gui import (
    CustomConnectorListItem,
    GalleryPresetListItem,
    JarvisBridge,
    JarvisGuiApp,
    MCPServerListItem,
    PluginListItem,
    TranscriptListModel,
    build_orb_icon,
    create_qml_engine,
    parse_hotkey,
)
from jarvis.gui.hotkeys import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, MOD_WIN


def _get_offscreen_qt_app() -> QtWidgets.QApplication:
    existing = QtWidgets.QApplication.instance()
    if isinstance(existing, QtWidgets.QApplication):
        return existing
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication(["jarvis-test"])
    app.setQuitOnLastWindowClosed(False)
    return app


def test_parse_hotkey_and_validation() -> None:
    mods, vk = parse_hotkey("Ctrl+Shift+J")
    assert mods == (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
    assert vk == ord("J")

    mods2, vk2 = parse_hotkey("Win+Alt+Space")
    assert mods2 == (MOD_WIN | MOD_ALT | MOD_NOREPEAT)
    assert vk2 == 0x20

    mods3, vk3 = parse_hotkey("Ctrl+F12")
    assert mods3 == (MOD_CONTROL | MOD_NOREPEAT)
    assert vk3 == 0x7B

    for bad in ("", "J", "Ctrl+Shift", "Ctrl+UnknownKey", "Ctrl+A+B"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_transcript_list_model_streaming_tamil_and_overflow() -> None:
    _get_offscreen_qt_app()
    model = TranscriptListModel(max_entries=10)

    model.add_transcript(speaker="jarvis", text="வணக்கம் ", language="ta-IN", is_final=False)
    model.add_transcript(speaker="jarvis", text="Sir!", language="ta-IN", is_final=False)
    assert model.count == 1
    assert model.entries()[0].text == "வணக்கம் Sir!"
    assert model.entries()[0].is_final is False

    model.add_transcript(
        speaker="jarvis",
        text="வணக்கம் Sir! Epdi irukkeenga?",
        language="ta-IN",
        is_final=True,
    )
    assert model.count == 1
    assert model.entries()[0].text == "வணக்கம் Sir! Epdi irukkeenga?"
    assert model.entries()[0].is_final is True
    assert model.entries()[0].language == "ta-IN"

    model.add_system_note(
        speaker="tool", text="Running get_current_time...", kind="tool", meta="SAFE"
    )
    assert model.count == 2

    # Trigger overflow trimming (>10 items) while preserving streaming index invariants
    model.add_transcript(speaker="user", text="Streaming...", is_final=False)
    for i in range(10):
        model.add_system_note(speaker="system", text=f"Note {i}", kind="alert", meta="INFO")
    assert model.count == 10


async def test_jarvis_bridge_events_confirmation_and_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qt_app = _get_offscreen_qt_app()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    bus = EventBus()
    engine = _LifecycleEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )
    await mgr.start(start_sleeping=False)

    loop = asyncio.get_running_loop()
    bridge = JarvisBridge(settings)
    bridge.attach(event_bus=bus, session_manager=mgr, loop=loop)

    assert bridge.expanded is False
    assert bridge.stateName == "listening"

    # Simulate telemetry & bilingual transcript events
    await bus.publish(AudioLevelEvent(rms=0.72, direction="output"))
    await bus.publish(
        AssistantStateChangedEvent(
            previous=AssistantState.LISTENING,
            current=AssistantState.THINKING_SPEAKING,
            reason="audio_out",
        )
    )
    await bus.publish(
        TranscriptEvent(speaker="user", text="வணக்கம் JARVIS", language="ta-IN", is_final=True)
    )
    await bus.publish(ScreenVisionStatusEvent(enabled=True, streaming=True, target="primary"))
    await bus.publish(ToolCallRequestedEvent(call_id="c1", tool_name="get_time", risk_tier="safe"))
    await bus.publish(
        ToolResultEvent(call_id="c1", tool_name="get_time", success=True, summary="ok")
    )
    bridge.notify_turn_metrics(
        TurnMetrics(
            turn_index=1,
            ttfa_ms=215.4,
            user_transcript="hi",
            jarvis_transcript="hello",
        )
    )
    qt_app.processEvents()

    assert bridge.stateName == "thinking_speaking"
    assert bridge.stateLabel == "SPEAKING"
    assert bridge.outputLevel == pytest.approx(0.72)
    assert bridge.visionEnabled is True
    assert bridge.ttfaMs == 215
    assert any("வணக்கம் JARVIS" in e.text for e in bridge.transcript_model.entries())

    # Pending confirmation auto-expands FloatingOrb -> MainHUD and resolves cleanly
    confirm_task = asyncio.create_task(
        mgr.confirmation_broker.request_confirmation("write_text_file", "Write demo.txt")
    )
    await asyncio.sleep(0.03)
    qt_app.processEvents()
    assert bridge.hasPendingConfirmation is True
    assert bridge.pendingToolName == "write_text_file"
    assert bridge.expanded is True

    bridge.resolveConfirmation(True)
    await asyncio.sleep(0.03)
    qt_app.processEvents()
    approved, channel = await confirm_task
    assert (approved, channel) == (True, "gui")
    assert bridge.hasPendingConfirmation is False

    # Test quick controls & hotkey wake behavior
    bridge.toggleMute()
    assert mgr.muted is True
    bridge.toggleIncognito()
    await asyncio.sleep(0.02)
    assert mgr.memory_manager.incognito is True
    bridge.cycleLanguageMode()
    await asyncio.sleep(0.02)
    assert settings.brain.language_mode == "english"

    bridge.toggleOfflineMode()
    await asyncio.sleep(0.03)
    qt_app.processEvents()
    assert mgr.state == AssistantState.OFFLINE_MODE
    assert bridge.isOffline is True
    bridge.toggleOfflineMode()
    await asyncio.sleep(0.03)
    qt_app.processEvents()
    assert mgr.state == AssistantState.LISTENING
    assert bridge.isOffline is False

    await mgr.go_to_sleep(reason="test")
    qt_app.processEvents()
    assert bridge.stateName == "sleeping"
    bridge.setExpanded(False)
    bridge.onGlobalHotkey()
    await asyncio.sleep(0.05)
    qt_app.processEvents()
    assert bridge.expanded is True
    assert mgr.state == AssistantState.LISTENING

    bridge.detach()
    await mgr.stop()


def test_qml_orb_and_main_hud_load_cleanly_offscreen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qt_app = _get_offscreen_qt_app()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bridge = JarvisBridge(settings)
    bridge.transcript_model.add_transcript(
        speaker="user", text="Vanakkam, இன்னைக்கு வானிலை எப்படி இருக்கு?", language="ta-IN"
    )
    bridge.transcript_model.add_transcript(
        speaker="jarvis", text="Vanakkam Sir! Chennai 30°C sunny.", language="ta-IN"
    )
    bridge.plugin_model.set_items(
        [
            PluginListItem(
                plugin_id="example_hello",
                name="Example Hello Plugin",
                version="0.1.0",
                description="Bilingual greeting plugin",
                author="JARVIS",
                enabled=False,
                status="disabled",
                requested_tier="safe",
                tier_override="default",
                effective_tier="confirm",
                permissions_text="plugin_data_dir",
                tools_summary="hello_plugin_greet (confirm)",
                tool_count=1,
                error_message="",
                plugin_dir=str(tmp_path / "plugins" / "example_hello"),
            )
        ]
    )
    bridge.mcp_model.set_items(
        [
            MCPServerListItem(
                server_id="demo_mcp",
                name="Demo MCP Server",
                transport="stdio",
                enabled=True,
                status="connected",
                risk_tier="confirm",
                endpoint_summary="stdio: python demo.py",
                tools_summary="mcp_demo_mcp_echo (confirm)",
                tool_count=1,
                error_message="",
                command_text="python",
                args_text="demo.py",
                url_text="",
                env_json="{}",
                headers_json="{}",
                timeout_seconds=30.0,
            )
        ]
    )
    bridge.gallery_model.set_items(
        [
            GalleryPresetListItem(
                preset_id="github",
                name="GitHub",
                kind="native",
                category="Developer",
                description="GitHub REST connector",
                docs_hint="PAT",
                enabled=True,
                configured=True,
                missing_summary="",
                secret_fields_json='[{"key":"GITHUB_TOKEN","label":"Token","required":true,"is_secret":true,"placeholder":"","has_value":true,"value":""}]',
                supports_oauth=False,
                oauth_connected=False,
                tools_summary="conn_github_list_repos",
                tool_count=1,
                mcp_server_id="",
                mcp_installed=False,
                mcp_status="",
                error_message="",
            )
        ]
    )
    bridge.rest_connector_model.set_items(
        [
            CustomConnectorListItem(
                connector_id="demo_api",
                name="Demo REST",
                description="Sample API",
                base_url="https://api.example.com",
                enabled=True,
                allow_local=False,
                risk_tier="auto",
                secret_keys_summary="DEMO_KEY",
                missing_summary="",
                actions_count=1,
                tools_summary="conn_demo_api_ping",
                tool_count=1,
                error_message="",
                config_json='{"id":"demo_api","name":"Demo REST","base_url":"https://api.example.com","actions":[]}',
            )
        ]
    )

    warnings: list[str] = []
    engine = create_qml_engine(bridge, warnings_sink=warnings)
    try:
        roots = engine.rootObjects()
        assert len(roots) == 2
        orb_win, hud_win = roots[0], roots[1]

        qt_app.processEvents()
        assert orb_win.property("visible") is True
        assert hud_win.property("visible") is False
        assert orb_win.property("width") == 122
        assert orb_win.property("height") == 132
        assert hud_win.property("width") == 540
        assert hud_win.property("height") == 760

        # Toggle expand -> FloatingOrb hides, MainHUD becomes visible cleanly
        bridge.setExpanded(True)
        qt_app.processEvents()
        assert orb_win.property("visible") is False
        assert hud_win.property("visible") is True

        # Switch across all Command Center tabs and MCP/Gallery/REST sub-tabs cleanly
        for tab_name in ("memory", "workflows", "audit", "plugins", "settings", "live"):
            bridge.setActiveTab(tab_name)
            if tab_name == "plugins":
                for sub in ("mcp", "gallery", "rest", "plugins"):
                    bridge.setPluginsSubTab(sub)
                    qt_app.processEvents()
                    assert bridge.pluginsSubTab == sub
            qt_app.processEvents()
            assert bridge.activeTab == tab_name

        # Vector icon generator produces non-empty QIcon (including offline_mode amethyst state)
        icon = build_orb_icon("listening", vision_enabled=True)
        offline_icon = build_orb_icon("offline_mode", vision_enabled=False)
        assert not icon.isNull()
        assert not offline_icon.isNull()
        assert warnings == []
    finally:
        for obj in engine.rootObjects():
            obj.deleteLater()
        engine.deleteLater()
        qt_app.processEvents()


def test_gui_app_worker_thread_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    qt_app = _get_offscreen_qt_app()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    class _RecordingEngine(_LifecycleEngine):
        def __init__(self) -> None:
            super().__init__()
            self.sent_texts: list[str] = []

        async def send_text(self, text: str) -> None:
            self.sent_texts.append(text)

    created_engines: list[_RecordingEngine] = []

    def _factory(_cfg: Any, _bus: EventBus) -> _RecordingEngine:
        eng = _RecordingEngine()
        created_engines.append(eng)
        return eng

    gui = JarvisGuiApp(
        settings=settings,
        text_only=True,
        start_sleeping=False,
        engine_factory=_factory,
        enable_tray=False,
        enable_hotkey=False,
    )
    gui.start()
    try:
        assert gui.bridge is not None
        assert gui.qml_engine is not None
        qt_app.processEvents()
        assert gui.bridge.stateName == "listening"
        gui.bridge.sendText("Vanakkam from GUI test")
        # Allow worker thread event loop a moment to process run_coroutine_threadsafe
        QtCore.QThread.msleep(50)
        qt_app.processEvents()
        assert created_engines[0].sent_texts == ["Vanakkam from GUI test"]
    finally:
        gui.shutdown()
        if gui.qml_engine is not None:
            for obj in gui.qml_engine.rootObjects():
                obj.deleteLater()
        qt_app.processEvents()


async def test_command_center_queue_memory_audit_and_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config import user_settings_path
    from jarvis.security.tiers import RiskTier

    qt_app = _get_offscreen_qt_app()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    bus = EventBus()
    engine = _LifecycleEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )
    await mgr.start(start_sleeping=False)

    bridge = JarvisBridge(settings)
    bridge.attach(event_bus=bus, session_manager=mgr, loop=asyncio.get_running_loop())

    async def _wait_until(predicate: Any, timeout_s: float = 1.5) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_s
        while asyncio.get_running_loop().time() < deadline:
            qt_app.processEvents()
            if predicate():
                return
            await asyncio.sleep(0.01)
        qt_app.processEvents()
        assert predicate()

    # 1. Queued confirmations with redacted args formatting
    t1 = asyncio.create_task(
        mgr.confirmation_broker.request_confirmation(
            "write_text_file",
            "Write file a.txt",
            RiskTier.CONFIRM,
            arguments={"path": "a.txt"},
        )
    )
    t2 = asyncio.create_task(
        mgr.confirmation_broker.request_confirmation(
            "set_screen_vision",
            "Enable screen vision",
            RiskTier.RESTRICTED,
            arguments={"enabled": True},
        )
    )
    await _wait_until(lambda: bridge.pendingCount == 2)
    assert bridge.pendingToolName == "write_text_file"
    assert '"path": "a.txt"' in bridge.pendingArgumentsText

    bridge.resolveConfirmation(True)
    await _wait_until(lambda: bridge.pendingCount == 1)
    assert await t1 == (True, "gui")
    assert bridge.pendingToolName == "set_screen_vision"

    bridge.resolveConfirmation(False)
    await _wait_until(lambda: not bridge.hasPendingConfirmation)
    assert await t2 == (False, "gui")

    # 2. Memory Inspector CRUD & hybrid recall
    bridge.saveMemoryFact("personal", "home_city", "Madurai")
    await _wait_until(
        lambda: any(item.title == "home_city" for item in bridge.memory_model.items())
    )

    bridge.refreshMemory("Madurai")
    await _wait_until(lambda: bridge.memory_model.count >= 1)

    fact_id = bridge.memory_model.items()[0].record_id
    bridge.deleteMemoryItem(bridge.memory_model.items()[0].kind, fact_id)
    await _wait_until(
        lambda: all(item.title != "home_city" for item in bridge.memory_model.items())
    )

    # 3. Audit Viewer filtering & counts
    mgr.audit_logger.record(
        session_id="gui-test",
        tool_name="write_text_file",
        arguments={"path": "a.txt"},
        risk_tier="confirm",
        decision="allowed",
        channel="gui",
        outcome="ok",
        duration_ms=5.2,
    )
    bridge.refreshAudit("write_text", "confirm", "allowed")
    await _wait_until(lambda: bridge.audit_model.count == 1)
    assert "Total: 1" in bridge.auditSummaryText

    # 4. Settings apply + saveDefaults YAML roundtrip
    bridge.applyBrainSettings("en-in-concierge-11", "tamil", "medium", "formal_butler", False)
    bridge.applyVisionSettings("active_window", "low", 0.5, False)
    saved_file = user_settings_path(settings)
    await _wait_until(
        lambda: (
            settings.brain.voice_name == "en-in-concierge-11"
            and settings.vision.default_target == "active_window"
        )
    )
    bridge.saveDefaults()
    qt_app.processEvents()

    assert saved_file.exists()
    reloaded = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    assert reloaded.brain.voice_name == "en-in-concierge-11"
    assert reloaded.brain.language_mode == "tamil"
    assert reloaded.vision.default_target == "active_window"
    assert reloaded.gui.orb_always_on_top is False

    # 5. Plugins tab slots (discover, enable, tier override, reload, disable)
    from jarvis.config.settings import PROJECT_ROOT

    settings.plugins.plugins_dir = str((PROJECT_ROOT / "plugins").resolve())
    mgr.plugin_manager._loader._plugins_dir = (PROJECT_ROOT / "plugins").resolve()
    bridge.refreshPlugins()
    await _wait_until(
        lambda: any(
            p.plugin_id == "example_hello" and not p.enabled for p in bridge.plugin_model.items()
        )
    )

    bridge.togglePluginEnabled("example_hello", True)
    await _wait_until(
        lambda: any(
            p.plugin_id == "example_hello"
            and p.status == "loaded"
            and p.effective_tier == "confirm"
            for p in bridge.plugin_model.items()
        )
    )

    bridge.setPluginTier("example_hello", "safe")
    await _wait_until(
        lambda: any(
            p.plugin_id == "example_hello" and p.effective_tier == "safe"
            for p in bridge.plugin_model.items()
        )
    )

    bridge.reloadPlugins("example_hello")
    await _wait_until(lambda: mgr.tool_registry.get("hello_plugin_greet") is not None)

    bridge.togglePluginEnabled("example_hello", False)
    await _wait_until(lambda: mgr.tool_registry.get("hello_plugin_greet") is None)

    # 6. MCP Servers tab slots (add disabled, toggle tier, remove)
    bridge.sendText("/mcp")
    qt_app.processEvents()
    assert bridge.activeTab == "plugins"
    assert bridge.pluginsSubTab == "mcp"

    bridge.saveMcpServer(
        "demo_cli",
        "Demo CLI MCP",
        "streamable-http",
        "",
        "",
        "https://mcp.example.com/mcp",
        "{}",
        '{"Authorization": "Bearer ${MCP_TOKEN}"}',
        "confirm",
        False,
    )
    await _wait_until(lambda: any(m.server_id == "demo_cli" for m in bridge.mcp_model.items()))
    bridge.setMcpServerTier("demo_cli", "safe")
    await _wait_until(
        lambda: any(
            m.server_id == "demo_cli" and m.risk_tier == "safe" for m in bridge.mcp_model.items()
        )
    )
    bridge.removeMcpServer("demo_cli")
    await _wait_until(lambda: all(m.server_id != "demo_cli" for m in bridge.mcp_model.items()))

    # 6b. Gallery & Custom REST Builder bridge slots & slash commands
    bridge.sendText("/gallery")
    qt_app.processEvents()
    assert bridge.activeTab == "plugins"
    assert bridge.pluginsSubTab == "gallery"
    assert len(bridge.gallery_model.items()) >= 6

    bridge.configureGallerySecret("github", '{"GITHUB_TOKEN":"ghp_gui_test"}', True)
    await _wait_until(lambda: mgr.tool_registry.get("conn_github_list_repos") is not None)
    bridge.toggleGalleryPreset("github", False)
    await _wait_until(lambda: mgr.tool_registry.get("conn_github_list_repos") is None)

    bridge.sendText("/rest")
    qt_app.processEvents()
    assert bridge.pluginsSubTab == "rest"
    rest_cfg = '{"id":"gui_api","name":"GUI API","base_url":"http://127.0.0.1:8888","allow_local":true,"default_headers":{"X-Key":"${GUI_KEY}"},"actions":[{"id":"status","method":"GET","path":"/status","params":[]}]}'
    bridge.saveRestConnector(rest_cfg, '{"GUI_KEY":"gui-secret"}')
    await _wait_until(lambda: mgr.tool_registry.get("conn_gui_api_status") is not None)
    bridge.toggleRestConnector("gui_api", False)
    await _wait_until(lambda: mgr.tool_registry.get("conn_gui_api_status") is None)
    bridge.removeRestConnector("gui_api")
    await _wait_until(lambda: len(bridge.rest_connector_model.items()) == 0)

    # 6c. Scheduled Workflows HUD tab & bridge slots
    bridge.sendText("/workflows")
    qt_app.processEvents()
    assert bridge.activeTab == "workflows"
    assert len(bridge.workflowTemplates) == 6

    bridge.installWorkflowTemplate("pomodoro_focus_break")
    await _wait_until(
        lambda: any(w.workflow_id == "pomodoro_focus_break" for w in bridge.workflow_model.items())
    )
    bridge.setWorkflowUnattended("pomodoro_focus_break", True)
    await _wait_until(
        lambda: any(
            w.workflow_id == "pomodoro_focus_break" and w.allow_unattended_tier2
            for w in bridge.workflow_model.items()
        )
    )
    bridge.runWorkflowNow("pomodoro_focus_break")
    await _wait_until(
        lambda: any(
            r.workflow_id == "pomodoro_focus_break" for r in bridge.workflow_run_model.items()
        )
    )
    bridge.removeWorkflow("pomodoro_focus_break")
    await _wait_until(
        lambda: all(w.workflow_id != "pomodoro_focus_break" for w in bridge.workflow_model.items())
    )

    # 7. Custom PC Control Risk Ranking, DPAPI Key & Memory Backup slots
    bridge.refreshToolRisks("time")
    qt_app.processEvents()
    assert any(t.tool_name == "get_current_time" for t in bridge.tool_risk_model.items())

    bridge.setToolRiskTier("get_current_time", "restricted")
    await _wait_until(
        lambda: mgr.policy_engine.get_tool_tier_override("get_current_time") == "restricted"
    )
    bridge.resetToolRiskTiers()
    await _wait_until(lambda: mgr.policy_engine.get_tool_tier_override("get_current_time") is None)

    bridge.exportMemoryBackup("")
    await _wait_until(lambda: (tmp_path / "data" / "memory_backup.json").exists())

    bridge.detach()
    await mgr.stop()


async def test_rag_workspace_and_onboarding_wizard_gui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.onboarding import DesktopOnboardingService

    qt_app = _get_offscreen_qt_app()
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    docs_dir = tmp_path / "workspace_docs"
    docs_dir.mkdir(parents=True)
    (docs_dir / "mission.md").write_text(
        "# Propulsion\nIon thruster uses Xenon fuel at 3200s Isp.\n", encoding="utf-8"
    )

    bus = EventBus()
    engine = _LifecycleEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )
    bridge = JarvisBridge(settings)

    async def _wait_until(predicate: Any, timeout_s: float = 1.5) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_s
        while asyncio.get_running_loop().time() < deadline:
            qt_app.processEvents()
            if predicate():
                return
            await asyncio.sleep(0.01)
        qt_app.processEvents()
        assert predicate()

    class _FakeReg:
        def __init__(self) -> None:
            self.data: dict[str, str] = {}

        def get_run_command(self, name: str) -> str | None:
            return self.data.get(name)

        def set_run_command(self, name: str, command: str) -> None:
            self.data[name] = command

        def delete_run_command(self, name: str) -> bool:
            return self.data.pop(name, None) is not None

    fake_desk = tmp_path / "Desktop"
    fake_sm = tmp_path / "StartMenu"

    def _fake_ps(_cmd: list[str]) -> tuple[int, str]:
        fake_desk.mkdir(parents=True, exist_ok=True)
        fake_sm.mkdir(parents=True, exist_ok=True)
        (fake_desk / "JARVIS.lnk").write_bytes(b"lnk")
        (fake_sm / "JARVIS.lnk").write_bytes(b"lnk")
        return (0, "ok")

    onb_svc = DesktopOnboardingService(
        settings,
        command_runner=_fake_ps,
        registry_backend=_FakeReg(),
        ollama_probe=lambda _url: True,
        audio_probe=lambda: (1, 1),
        desktop_dir=fake_desk,
        start_menu_dir=fake_sm,
    )
    bridge.set_onboarding_service(onb_svc)

    warnings: list[str] = []
    qml_engine = create_qml_engine(bridge, warnings_sink=warnings)
    loop = asyncio.get_running_loop()
    bridge.attach(event_bus=bus, session_manager=mgr, loop=loop)
    await mgr.start(start_sleeping=False)

    try:
        # 1. Docs RAG sub-tab via /docs command + indexing + cited search + remove
        bridge.sendText(f"/docs index {docs_dir}")
        qt_app.processEvents()
        assert bridge.activeTab == "memory"
        assert bridge.memorySubTab == "docs"
        await _wait_until(lambda: bridge.ragDocCount == 1)

        bridge.searchRagDocuments("Xenon thruster")
        await _wait_until(lambda: len(bridge.rag_match_model.items()) == 1)
        assert "mission.md · Propulsion" in bridge.rag_match_model.items()[0].citation

        bridge.setRagAutoInject(True)
        assert bridge.ragAutoInject is True

        doc_id = bridge.rag_doc_model.items()[0].doc_id
        bridge.removeRagDocument(doc_id)
        await _wait_until(lambda: bridge.ragDocCount == 0)

        # 2. Onboarding Wizard lifecycle & shortcut/autostart controls
        bridge.maybeOpenOnboardingOnFirstRun()
        qt_app.processEvents()
        assert bridge.expanded is True
        assert bridge.onboardingOpen is True
        assert len(bridge.onboardingChecks) == 5

        bridge.createDesktopShortcuts(True, True)
        bridge.setWindowsAutostart(True)
        qt_app.processEvents()
        assert bridge.desktopShortcutExists is True
        assert bridge.autostartEnabled is True

        bridge.completeOnboarding()
        qt_app.processEvents()
        assert bridge.onboardingOpen is False
        assert bridge.onboardingCompleted is True
        assert warnings == []
    finally:
        bridge.detach()
        await mgr.stop()
        for obj in qml_engine.rootObjects():
            obj.deleteLater()
        qt_app.processEvents()
