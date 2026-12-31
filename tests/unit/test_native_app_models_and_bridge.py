"""Hermetic tests for native_app models, hotkeys, tray icon, CLI dispatch, and NativeBridge."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from jarvis.brain.base import (
    AudioChunkCallback,
    DisconnectCallback,
    GoAwayCallback,
    ResumptionCallback,
    SessionEngine,
    ToolCallCallback,
    ToolResultPayload,
    TurnMetricsCallback,
)
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import (
    AssistantState,
    AssistantStateChangedEvent,
    AudioLevelEvent,
    ConfirmationRequiredEvent,
    TranscriptEvent,
)
from jarvis.main import build_parser, main
from jarvis.native_app import (
    NativeBridge,
    NativeTrayManager,
    RecordListModel,
    TranscriptListModel,
    build_studio_tray_icon,
    ensure_qt_application,
    parse_hotkey,
)
from jarvis.security.dpapi_secrets import DPAPISecretStore


class _DummyCapture:
    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def switch_device(self, _dev: Any) -> Any:
        return None

    async def frames(self) -> AsyncIterator[bytes]:
        if False:
            yield b""


class _DummyRing:
    available_bytes = 0


class _DummyPlayback:
    ring_buffer = _DummyRing()

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    async def switch_device(self, _dev: Any) -> Any:
        return None

    def enqueue(self, data: bytes) -> int:
        return len(data)

    async def drain(self) -> None:
        return None


class _DummyEngine(SessionEngine):
    def __init__(self) -> None:
        self._connected = False
        self.sent_texts: list[str] = []

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        pass

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        pass

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        pass

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        pass

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        pass

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        pass

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._connected = True

    async def send_audio(self, pcm_16khz: bytes) -> None:
        pass

    async def send_audio_end(self) -> None:
        pass

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        pass

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)

    async def send_system_cue(self, text: str) -> None:
        pass

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        pass

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        pass

    async def cancel_active_turn(self) -> None:
        pass

    async def disconnect(self) -> None:
        self._connected = False


def _pump_until(app: Any, predicate: Any, timeout: float = 4.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.015)
    app.processEvents()
    return bool(predicate())


def test_transcript_and_record_models() -> None:
    app = ensure_qt_application(["--offscreen"])
    assert app is not None

    tm = TranscriptListModel(max_entries=10)
    tm.add_transcript(speaker="jarvis", text="Vanakkam ", language="ta", is_final=False)
    tm.add_transcript(speaker="jarvis", text="நண்பா!", language="ta", is_final=False)
    assert tm.rowCount() == 1
    assert tm.entries()[0].text == "Vanakkam நண்பா!"
    tm.add_transcript(speaker="jarvis", text="Vanakkam நண்பா!", language="ta", is_final=True)
    assert tm.entries()[0].is_final is True

    tm.clear_all()
    assert tm.rowCount() == 0

    rm = RecordListModel(["itemId", "name", "isEnabled"])
    rm.set_items([{"itemId": "p1", "name": "Demo", "isEnabled": True}])
    assert rm.rowCount() == 1
    assert rm.getRow(0) == {"itemId": "p1", "name": "Demo", "isEnabled": True}
    assert rm.getRow(99) == {}


def test_hotkey_parser_and_studio_tray_icon() -> None:
    app = ensure_qt_application(["--offscreen"])
    assert app is not None

    mods, vk = parse_hotkey("Ctrl+Shift+J")
    assert vk == ord("J")
    assert mods != 0

    icon = build_studio_tray_icon("listening")
    assert not icon.isNull()
    settings = load_settings(anchor_caches=False)
    tray_mgr = NativeTrayManager(NativeBridge(settings))
    tray_mgr.hide()


def test_native_bridge_lifecycle_and_domains(tmp_path: Path, monkeypatch: Any) -> None:
    app = ensure_qt_application(["--offscreen"])
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))

    settings = load_settings(anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.plugins.auto_load_enabled_on_startup = False
    settings.mcp.auto_connect_on_startup = False
    settings.connectors.auto_load_on_startup = False
    settings.workflows.auto_start_scheduler = False
    settings.ensure_runtime_dirs()

    note_file = tmp_path / "docs" / "handbook.txt"
    note_file.parent.mkdir(parents=True, exist_ok=True)
    note_file.write_text("JARVIS studio handbook: Tamil and English support.\n", encoding="utf-8")

    loop_holder: dict[str, Any] = {}
    ready = threading.Event()

    def _worker() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        bus = EventBus()
        engine = _DummyEngine()
        mgr = SessionManager(
            settings=settings,
            event_bus=bus,
            engine=engine,
            capture=_DummyCapture(),  # type: ignore[arg-type]
            playback=_DummyPlayback(),  # type: ignore[arg-type]
            offline_engine=engine,
            start_offline=True,
            text_only=True,
            enable_web_panel=False,
        )
        loop.run_until_complete(mgr.start(start_sleeping=True))
        loop_holder["loop"] = loop
        loop_holder["bus"] = bus
        loop_holder["mgr"] = mgr
        ready.set()
        loop.run_forever()
        loop.run_until_complete(mgr.stop())
        loop.close()

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    assert ready.wait(timeout=10.0)

    loop: asyncio.AbstractEventLoop = loop_holder["loop"]
    bus: EventBus = loop_holder["bus"]
    mgr: SessionManager = loop_holder["mgr"]

    bridge = NativeBridge(settings)
    bridge.attach(mgr, bus, loop)

    try:
        # 1. Dark mode preference persists into user_settings.yaml
        assert bridge.isDark is False
        bridge.setDarkMode(True)
        assert bridge.isDark is True
        reloaded = load_settings(anchor_caches=False)
        assert reloaded.gui.native_dark is True

        # 2. DPAPI Secret round-trip stores encrypted without leaking value (offloaded async)
        bridge.saveDpapiSecret("TEST_CONNECTOR_TOKEN", "super-secret-123")
        assert _pump_until(app, lambda: bridge.secretsModel.rowCount() >= 1)
        row_keys = [
            bridge.secretsModel.getRow(i)["key"] for i in range(bridge.secretsModel.rowCount())
        ]
        assert "TEST_CONNECTOR_TOKEN" in row_keys
        assert (
            DPAPISecretStore(settings.secrets_dpapi_path).get_secret("TEST_CONNECTOR_TOKEN")
            == "super-secret-123"
        )
        bridge.deleteDpapiSecret("TEST_CONNECTOR_TOKEN")
        assert _pump_until(app, lambda: bridge.secretsModel.rowCount() == 0)

        # 3. Transcript streaming across threads (including Tamil UTF-8)
        asyncio.run_coroutine_threadsafe(
            bus.publish(
                TranscriptEvent(
                    speaker="user",
                    text="வணக்கம் JARVIS",
                    language="ta",
                    is_final=True,
                    source="test",
                )
            ),
            loop,
        )
        assert _pump_until(app, lambda: bridge.transcriptModel.rowCount() == 1)
        assert "வணக்கம்" in bridge.transcriptModel.entries()[0].text

        # 4. Safety preset update applies real PolicyEngine preset baseline
        bridge.applySafetyPreset("strict")
        assert _pump_until(app, lambda: bridge.safetyPreset == "strict")
        assert mgr.policy_engine.get_preset_tier_override("open_app") == "confirm"

        # 5. Memory remember + recall + forget
        bridge.rememberFact("preference", "coffee", "Filter coffee low sugar")
        assert _pump_until(app, lambda: bridge.memoryFactsModel.rowCount() >= 1)
        bridge.searchMemory("Filter coffee")
        assert _pump_until(app, lambda: bridge.memorySearchModel.rowCount() >= 1)
        fact_id = int(bridge.memoryFactsModel.getRow(0)["itemId"])
        bridge.forgetFact(fact_id)
        assert _pump_until(app, lambda: bridge.memoryFactsModel.rowCount() == 0)

        # 6. Local RAG index + search
        bridge.indexRagPath(str(note_file))
        assert _pump_until(app, lambda: bridge.ragDocsModel.rowCount() == 1)
        bridge.searchRag("Tamil handbook")
        assert _pump_until(app, lambda: bridge.ragMatchesModel.rowCount() >= 1)

        # 7. Real folder browsing without dummy placeholders (offloaded async)
        bridge.openFolder(str(tmp_path / "docs"))
        assert _pump_until(app, lambda: bridge.filesModel.rowCount() == 1)
        assert bridge.filesModel.getRow(0)["name"] == "handbook.txt"

        # 8. Tier-3 confirmation prompt queued & resolved cleanly
        asyncio.run_coroutine_threadsafe(
            bus.publish(
                ConfirmationRequiredEvent(
                    request_id="req-99",
                    tool_name="power_control",
                    summary="Restart computer now",
                    risk_tier="restricted",
                    arguments={"action": "restart"},
                    step=2,
                    total_steps=2,
                    warning_message="Save all open documents first.",
                    source="test",
                )
            ),
            loop,
        )
        assert _pump_until(app, lambda: bridge.hasPendingConfirmation)
        assert bridge.pendingStep == 2
        assert bridge.pendingRiskTier == "restricted"
        bridge.resolveConfirmation("req-99", False)

        # 9. Privacy emergency lockdown mutes & shuts off vision
        bridge.runPanicPrivacyLockdown()
        assert _pump_until(app, lambda: bridge.muted and not bridge.visionEnabled)

        # 10. State change marshaling & local Notes/Tasks & Hydration
        asyncio.run_coroutine_threadsafe(
            bus.publish(
                AssistantStateChangedEvent(
                    previous=AssistantState.SLEEPING,
                    current=AssistantState.LISTENING,
                    reason="test",
                    source="test",
                )
            ),
            loop,
        )
        assert _pump_until(
            app, lambda: bridge.stateName == "LISTENING" and bridge.stateLabel == "Listening"
        )

        bridge.addNoteOrTask("task", "Verify native control panel")
        assert bridge.notesModel.rowCount() == 1
        note_id = int(bridge.notesModel.getRow(0)["itemId"])
        bridge.completeTask(note_id)
        assert bridge.notesModel.getRow(0)["completed"] is True
        bridge.deleteNoteTask(note_id)
        assert bridge.notesModel.rowCount() == 0

        bridge.initial_hydrate()
        assert _pump_until(
            app, lambda: bridge.ramTotalGb > 0 and bridge.workflowTemplatesModel.rowCount() >= 1
        )
        assert bridge.uptimeText != ""
        assert bridge.geminiKeyStatus != ""

        # 11. 7-tab clamping, live audio spectrum, toast signal & Ctrl+K Command Palette
        bridge.setActiveTab(6)
        assert bridge.activeTab == 6
        bridge.setActiveTab(99)
        assert bridge.activeTab == 6

        toasts: list[tuple[str, str]] = []
        bridge.toastAdded.connect(lambda m, k: toasts.append((m, k)))
        bridge._set_banner("Saved preference", "success")
        assert toasts == [("Saved preference", "success")]

        asyncio.run_coroutine_threadsafe(
            bus.publish(AudioLevelEvent(rms=0.2, direction="input", source="test")),
            loop,
        )
        assert _pump_until(app, lambda: bridge.micLevel > 0.0)
        assert len(bridge.audioSpectrum) == 16 and bridge.audioSpectrum[-1] > 0.0

        asyncio.run_coroutine_threadsafe(
            bus.publish(AudioLevelEvent(rms=0.35, direction="output", source="test")),
            loop,
        )
        assert _pump_until(app, lambda: bridge.speakerLevel > 0.0)

        # 12. Guardrail policy params & per-tool permission override flow
        bridge.saveSecurityGuardrails("restricted", 45, False)
        assert bridge.defaultMcpTier == "restricted"
        assert bridge.confirmationTimeout == 45
        assert bridge.requireVisionOptIn is False

        bridge.setToolTierOverride("open_app", "safe")
        assert _pump_until(
            app, lambda: mgr.policy_engine.get_tool_tier_override("open_app") == "safe"
        )
        bridge.resetAllToolTiers()
        assert _pump_until(
            app, lambda: mgr.policy_engine.get_tool_tier_override("open_app") is None
        )

        jumped: list[str] = []
        bridge.toolJumpRequested.connect(lambda name: jumped.append(name))
        tool_matches = bridge.searchCommandPalette("status")
        assert len(tool_matches) >= 1
        bridge.executeCommandPaletteItem("tool", "get_system_status")
        assert bridge.activeTab == 4
        assert jumped == ["get_system_status"]
    finally:
        bridge.detach()
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=6.0)


def test_cli_app_flag_parsing_and_dispatch(monkeypatch: Any) -> None:
    parser = build_parser()
    args_app = parser.parse_args(["--app", "--serve-web", "--offline", "--no-tray"])
    assert args_app.app is True
    assert args_app.serve_web is True
    assert args_app.offline is True
    assert args_app.no_tray is True

    args_gui = parser.parse_args(["--gui", "--no-tray"])
    assert args_gui.gui is True
    assert args_gui.app is False

    args_cli = parser.parse_args(["--cli", "--text-only"])
    assert args_cli.cli is True

    called: dict[str, Any] = {}

    def _fake_native(**kwargs: Any) -> int:
        called.update(kwargs)
        return 0

    monkeypatch.setattr("jarvis.main.run_native_app", _fake_native)
    monkeypatch.setattr("jarvis.main.configure_logging", lambda *_a, **_kw: None)
    code = main(["--app", "--serve-web", "--text-only", "--no-tray", "--headphones"])
    assert code == 0
    assert called["serve_web"] is True
    assert called["text_only"] is True
    assert called["no_tray"] is True
    assert called["echo_guard_mode"] == "full_duplex"


def test_bridge_inch26_offline_ai_settings_and_token_properties(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    app = ensure_qt_application(["--offscreen"])
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.ensure_runtime_dirs()

    async def _noop_async(*_a: Any, **_kw: Any) -> Any:
        return None

    async def _fake_list_models(*_a: Any, **_kw: Any) -> list[str]:
        return ["gemma3:4b", "qwen2.5vl:3b"]

    monkeypatch.setattr(
        "jarvis.native_app._bridge_audio_pc.list_local_ollama_models", _fake_list_models
    )

    bus = EventBus()
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    t = threading.Thread(
        target=lambda: (asyncio.set_event_loop(loop), ready.set(), loop.run_forever()),
        daemon=True,
    )
    t.start()
    ready.wait()

    mgr = SessionManager(
        settings,
        event_bus=bus,
        capture=_DummyCapture(),
        playback=_DummyPlayback(),
        engine=_DummyEngine(),
        offline_engine=_DummyEngine(),
    )
    monkeypatch.setattr(mgr, "reconnect_with_updated_config", _noop_async)
    mgr._last_turn_tokens = 25
    mgr._session_tokens = 120

    bridge = NativeBridge(settings)
    bridge.attach(mgr, bus, loop)
    try:
        bridge.refreshOllamaModels()
        assert _pump_until(app, lambda: "qwen2.5vl:3b" in bridge.ollamaModelsList)

        bridge.saveOfflineAiSettings("gemma3:4b", "qwen2.5vl:3b", "winrt_warm", True)
        assert _pump_until(app, lambda: bridge.affectiveDialogEnabled is True)
        assert bridge.offlineModel == "gemma3:4b"
        assert bridge.offlineVisionModel == "qwen2.5vl:3b"
        assert bridge.offlineTtsBackend == "winrt_warm"

        bridge.refreshTelemetryOnly()
        assert _pump_until(app, lambda: bridge.sessionTokens == 120)
        assert bridge.lastTurnTokens == 25

        # Inch 29: Mini-Orb, Rich Chat Cards, and 24h Sparkline arrays
        assert bridge.miniOrbVisible is False
        bridge.toggleMiniOrb()
        assert bridge.miniOrbVisible is True
        bridge.executeCommandPaletteItem("action", "toggle_mini_orb")
        assert bridge.miniOrbVisible is False

        bridge._on_main_tool_activity(
            "result",
            "rag_search",
            True,
            "Found 2 cited chunks",
            '{"query": "voice", "count": 2, "matches": [{"citation": "doc.md", "content": "ok"}]}',
        )
        last_idx = bridge.transcriptModel.index(bridge.transcriptModel.rowCount() - 1, 0)
        assert bridge.transcriptModel.data(last_idx, TranscriptListModel.CardTypeRole) == "rag"
        assert "doc.md" in bridge.transcriptModel.data(last_idx, TranscriptListModel.CardJsonRole)

        bridge.openRichCardSection("rag")
        assert bridge.activeTab == 6
        assert len(bridge.cpuHistory) == 24
        assert len(bridge.ramHistory) == 24
        assert len(bridge.hourlyAuditCounts) == 24

        # Direct persona, Gemini safety mode, custom instructions & autonomous preset
        bridge.setPersonaRegister("direct")
        assert _pump_until(app, lambda: bridge.personaRegister == "direct")

        bridge.saveResponseSafetySettings("relaxed", "No preamble.")
        assert _pump_until(app, lambda: bridge.geminiSafetyMode == "relaxed")
        assert bridge.customInstructions == "No preamble."

        bridge.applySafetyPreset("autonomous")
        assert _pump_until(
            app, lambda: mgr.policy_engine.get_preset_tier_override("run_powershell") == "safe"
        )
        assert mgr.policy_engine.get_preset_tier_override("delete_file") is None
        assert mgr.policy_engine.get_preset_tier_override("power_control") is None

        # Dedicated Action Tiers: manual override survives preset switch + bulk category + filter
        bridge.setToolTierOverride("delete_file", "safe")
        assert _pump_until(app, lambda: bridge.customTierOverrideCount == 1)
        bridge.applySafetyPreset("strict")
        assert _pump_until(app, lambda: bridge.safetyPreset == "strict")
        assert mgr.policy_engine.get_tool_tier_override("delete_file") == "safe"
        assert mgr.policy_engine.get_preset_tier_override("write_text_file") == "confirm"

        bridge.setActionTierFilter("", "custom")
        assert len(bridge.actionTierGroups) == 1
        assert bridge.actionTierGroups[0]["tools"][0]["name"] == "delete_file"

        bridge.setActionTierFilter("", "all")
        bridge.setCategoryToolTier("Shell & Scripts", "restricted")
        assert _pump_until(app, lambda: bridge.customTierOverrideCount >= 2)
        assert mgr.policy_engine.get_tool_tier_override("run_powershell") == "restricted"

        bridge.resetAllToolTiers()
        assert _pump_until(app, lambda: bridge.customTierOverrideCount == 0)
        assert mgr.policy_engine.get_preset_tier_override("write_text_file") == "confirm"

        bridge.allowUserHomeRoot()
        assert str(Path.home()) in mgr.policy_engine.get_guardrails()["allowed_roots"]

        # UX Transform: logger defined, Feature Guide, Undo toast, unfiltered palette cache,
        # reducedMotion, and live hotkey reloader rollback
        import jarvis.native_app.bridge as bridge_mod

        assert hasattr(bridge_mod, "logger")

        # Feature Guide answers offline and navigates directly
        bridge.askFeatureGuide("where do I change action tiers to tier 1?")
        assert _pump_until(app, lambda: bridge.guideMessagesModel.rowCount() >= 2)
        guide_row = bridge.guideMessagesModel.getRow(1)
        assert "Action Tiers" in guide_row["text"]
        assert bridge.guideOpen is True

        jumped: list[tuple[int, int, str]] = []
        bridge.featureJumpRequested.connect(lambda t, s, tgt: jumped.append((t, s, tgt)))
        bridge.navigateToFeature(5, 1, "")
        assert bridge.activeTab == 5
        assert jumped[-1] == (5, 1, "")

        # Undo toast restores forgotten memory fact
        bridge.rememberFact("preference", "tea_pref", "Masala Chai")
        assert _pump_until(app, lambda: bridge.memoryFactsModel.rowCount() >= 1)
        fact_id = int(bridge.memoryFactsModel.getRow(0)["itemId"])
        undo_ids: list[str] = []
        bridge.toastAddedEx.connect(
            lambda _tid, _msg, _kind, _lbl, aid, _st: undo_ids.append(aid) if aid else None
        )
        bridge.forgetFact(fact_id)
        assert _pump_until(app, lambda: bridge.memoryFactsModel.rowCount() == 0 and bool(undo_ids))
        bridge.executeToastAction(undo_ids[-1])
        assert _pump_until(app, lambda: bridge.memoryFactsModel.rowCount() >= 1)

        # Tool Studio search must NOT drop non-matching tools from Ctrl+K palette
        bridge.searchTools("weather")
        palette_all = bridge.searchCommandPalette("powershell")
        assert any(item["payload"] == "run_powershell" for item in palette_all)

        # Live hotkey reloader rejects conflicting hotkey and preserves previous one
        mgr.settings.gui.hotkey = "Ctrl+Shift+J"
        bridge.setHotkeyReloader(lambda hk: (False, f"{hk} in use"))
        bridge.saveAudioVoiceSettings(0.5, 650, 0.5, 90, "minimal", False, False, True, "", "Alt+Z")
        assert _pump_until(app, lambda: "unchanged" in bridge.statusBannerText)
        assert mgr.settings.gui.hotkey == "Ctrl+Shift+J"

        # _run_bg supports on_error callback for async failures
        captured_errors: list[str] = []

        async def _boom(_mgr: Any) -> None:
            raise RuntimeError("hfp_test_failure")

        bridge._run_bg(
            _boom,
            on_error=lambda exc: captured_errors.append(str(exc)),
            error_prefix="Connect test",
            track_busy=False,
        )
        assert _pump_until(app, lambda: bool(captured_errors))
        assert captured_errors == ["hfp_test_failure"]
    finally:
        bridge.detach()
        loop.call_soon_threadsafe(loop.stop)
        t.join(timeout=5.0)
