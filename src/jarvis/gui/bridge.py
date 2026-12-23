"""Thread-safe Qt/QML bridge connecting SessionManager and Command Center HUD views."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore

from jarvis.audio.devices import list_audio_devices
from jarvis.brain.voices import list_prebuilt_voices
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings, save_user_settings
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import (
    AssistantState,
    AssistantStateChangedEvent,
    AudioLevelEvent,
    ConfirmationRequiredEvent,
    ConfirmationResponseEvent,
    MemoryUpdatedEvent,
    ReminderTriggeredEvent,
    ScreenVisionStatusEvent,
    SystemAlertEvent,
    ToolCallRequestedEvent,
    ToolResultEvent,
    TranscriptEvent,
)
from jarvis.gui.models import (
    AuditListModel,
    MemoryListItem,
    MemoryListModel,
    TranscriptEntry,
    TranscriptListModel,
)
from jarvis.security.audit_logger import AuditEntry

if TYPE_CHECKING:
    from jarvis.audio.echo_guard import EchoGuardMode
    from jarvis.brain.base import TurnMetrics
    from jarvis.brain.session_manager import SessionManager

logger = get_logger("jarvis.gui.bridge")

_STATE_LABELS: dict[str, str] = {
    AssistantState.SLEEPING.value: "SLEEPING",
    AssistantState.WAKING.value: "WAKING",
    AssistantState.LISTENING.value: "LISTENING",
    AssistantState.THINKING_SPEAKING.value: "SPEAKING",
    AssistantState.WARM_STANDBY.value: "STANDBY",
    AssistantState.OFFLINE_MODE.value: "OFFLINE",
    AssistantState.ERROR.value: "ERROR",
}

_VALID_TABS = frozenset({"live", "memory", "audit", "settings"})

_DEFAULT_VOICE_PRESETS: tuple[dict[str, str], ...] = (
    {"id": "ta-in-techagent-2", "label": "ta-in-techagent-2 (Tamil/Tanglish Default)"},
    {"id": "ta-in-concierge-11", "label": "ta-in-concierge-11 (ta-IN Concierge)"},
    {"id": "en-in-concierge-11", "label": "en-in-concierge-11 (en-IN Concierge)"},
    {"id": "en-in-advisor-1", "label": "en-in-advisor-1 (en-IN Advisor)"},
    {"id": "en-in-techagent-2", "label": "en-in-techagent-2 (en-IN Tech Agent)"},
    {"id": "en-gb-butler-1", "label": "en-gb-butler-1 (en-GB Butler)"},
    {"id": "en-us-techagent-1", "label": "en-us-techagent-1 (en-US Tech Agent)"},
)


@dataclass
class _PendingPrompt:
    request_id: str
    tool_name: str
    risk_tier: str
    summary: str
    arguments_text: str
    timeout_seconds: int
    remaining_seconds: int


class JarvisBridge(QtCore.QObject):
    """Reactive QObject binding SessionManager state, Command Center models, and actions."""

    stateChanged = QtCore.Signal()
    audioLevelsChanged = QtCore.Signal()
    ttfaChanged = QtCore.Signal()
    mutedChanged = QtCore.Signal()
    halfDuplexChanged = QtCore.Signal()
    incognitoChanged = QtCore.Signal()
    visionChanged = QtCore.Signal()
    languageChanged = QtCore.Signal()
    expandedChanged = QtCore.Signal()
    activeTabChanged = QtCore.Signal()
    confirmationChanged = QtCore.Signal()
    memoryInfoChanged = QtCore.Signal()
    auditInfoChanged = QtCore.Signal()
    settingsChanged = QtCore.Signal()
    quitRequested = QtCore.Signal()

    # Cross-thread signals marshaling EventBus / worker updates onto Qt thread
    _evState = QtCore.Signal(str, str)
    _evAudio = QtCore.Signal(str, float)
    _evTranscript = QtCore.Signal(str, str, str, bool)
    _evAlert = QtCore.Signal(str, str)
    _evConfirmReq = QtCore.Signal(str, str, str, str, int, str)
    _evConfirmResp = QtCore.Signal(str, bool, str)
    _evToolReq = QtCore.Signal(str, str)
    _evToolRes = QtCore.Signal(str, bool, str)
    _evVision = QtCore.Signal(bool, bool, str, str)
    _evMemory = QtCore.Signal(str, int)
    _evReminder = QtCore.Signal(str, int, str)
    _evTtfa = QtCore.Signal(int)
    _evMemoryRows = QtCore.Signal(object, str)
    _evAuditRows = QtCore.Signal(object, str)
    _evVoicesLoaded = QtCore.Signal(object, str)
    _evSettingsFeedback = QtCore.Signal(str, bool)

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        on_quit: Callable[[], None] | None = None,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._on_quit = on_quit
        self._transcript_model = TranscriptListModel(parent=self)
        self._memory_model = MemoryListModel(parent=self)
        self._audit_model = AuditListModel(parent=self)

        self._session_manager: SessionManager | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._event_bus: EventBus | None = None
        self._subscriptions: list[Subscription] = []

        initial_state = (
            AssistantState.SLEEPING.value
            if settings.lifecycle.start_sleeping
            else AssistantState.WAKING.value
        )
        self._state_name = initial_state
        self._input_level = 0.0
        self._output_level = 0.0
        self._ttfa_ms = -1
        self._muted = False
        self._half_duplex = settings.audio.echo_guard_mode == "half_duplex"
        self._incognito = settings.memory.incognito_default
        self._vision_enabled = False
        self._vision_streaming = False
        self._vision_target = settings.vision.default_target
        self._language_mode = settings.brain.language_mode
        self._expanded = False  # Orb-first startup per Inch 11 design
        self._active_tab = "live"

        # Confirmation queue for ConfirmationModal.qml
        self._pending_queue: list[_PendingPrompt] = []

        # Memory inspector & audit filters
        self._memory_query = ""
        self._memory_status_text = "Ready"
        self._audit_query = ""
        self._audit_tier = "all"
        self._audit_decision = "all"
        self._audit_summary_text = "No audit entries loaded."

        # Settings catalog & status
        self._input_devices: list[dict[str, str]] = [{"label": "Default (OS)", "spec": ""}]
        self._output_devices: list[dict[str, str]] = [{"label": "Default (OS)", "spec": ""}]
        self._voice_options: list[dict[str, str]] = self._build_initial_voices()
        self._loading_voices = False
        self._settings_status_text = "Settings loaded."

        self._confirm_timer = QtCore.QTimer(self)
        self._confirm_timer.setInterval(1000)
        self._confirm_timer.timeout.connect(self._tick_confirmation_countdown)

        self._connect_internal_signals()

    def _build_initial_voices(self) -> list[dict[str, str]]:
        options = [dict(item) for item in _DEFAULT_VOICE_PRESETS]
        current = (self._settings.brain.voice_name or "").strip()
        if current and all(opt["id"] != current for opt in options):
            options.insert(0, {"id": current, "label": f"{current} (Configured)"})
        return options

    def _connect_internal_signals(self) -> None:
        self._evState.connect(self._apply_state)
        self._evAudio.connect(self._apply_audio_level)
        self._evTranscript.connect(self._apply_transcript)
        self._evAlert.connect(self._apply_alert)
        self._evConfirmReq.connect(self._apply_confirm_req)
        self._evConfirmResp.connect(self._apply_confirm_resp)
        self._evToolReq.connect(self._apply_tool_req)
        self._evToolRes.connect(self._apply_tool_res)
        self._evVision.connect(self._apply_vision)
        self._evMemory.connect(self._apply_memory)
        self._evReminder.connect(self._apply_reminder)
        self._evTtfa.connect(self._apply_ttfa)
        self._evMemoryRows.connect(self._apply_memory_rows)
        self._evAuditRows.connect(self._apply_audit_rows)
        self._evVoicesLoaded.connect(self._apply_voices_loaded)
        self._evSettingsFeedback.connect(self._apply_settings_feedback)

    @property
    def transcript_model(self) -> TranscriptListModel:
        """Expose reactive QAbstractListModel for TranscriptPanel."""
        return self._transcript_model

    @property
    def memory_model(self) -> MemoryListModel:
        """Expose reactive QAbstractListModel for MemoryInspector."""
        return self._memory_model

    @property
    def audit_model(self) -> AuditListModel:
        """Expose reactive QAbstractListModel for AuditViewer."""
        return self._audit_model

    # ---- Reactive QML Properties ----

    @QtCore.Property(str, notify=stateChanged)
    def stateName(self) -> str:
        return self._state_name

    @QtCore.Property(str, notify=stateChanged)
    def stateLabel(self) -> str:
        return _STATE_LABELS.get(self._state_name, self._state_name.upper())

    @QtCore.Property(float, notify=audioLevelsChanged)
    def inputLevel(self) -> float:
        return self._input_level

    @QtCore.Property(float, notify=audioLevelsChanged)
    def outputLevel(self) -> float:
        return self._output_level

    @QtCore.Property(int, notify=ttfaChanged)
    def ttfaMs(self) -> int:
        return self._ttfa_ms

    @QtCore.Property(bool, notify=mutedChanged)
    def muted(self) -> bool:
        return self._muted

    @QtCore.Property(bool, notify=halfDuplexChanged)
    def halfDuplex(self) -> bool:
        return self._half_duplex

    @QtCore.Property(str, notify=settingsChanged)
    def echoGuardMode(self) -> str:
        return self._settings.audio.echo_guard_mode

    @QtCore.Property(bool, notify=incognitoChanged)
    def incognito(self) -> bool:
        return self._incognito

    @QtCore.Property(bool, notify=visionChanged)
    def visionEnabled(self) -> bool:
        return self._vision_enabled

    @QtCore.Property(bool, notify=visionChanged)
    def visionStreaming(self) -> bool:
        return self._vision_streaming

    @QtCore.Property(str, notify=visionChanged)
    def visionTarget(self) -> str:
        return self._vision_target

    @QtCore.Property(str, notify=languageChanged)
    def languageMode(self) -> str:
        return self._language_mode

    @QtCore.Property(str, notify=settingsChanged)
    def voiceName(self) -> str:
        return self._settings.brain.voice_name or "default"

    @QtCore.Property(str, constant=True)
    def tamilFont(self) -> str:
        return self._settings.gui.tamil_font

    @QtCore.Property(bool, notify=settingsChanged)
    def orbAlwaysOnTop(self) -> bool:
        return self._settings.gui.orb_always_on_top

    @QtCore.Property(str, constant=True)
    def hotkeyText(self) -> str:
        return self._settings.gui.hotkey

    @QtCore.Property(bool, notify=expandedChanged)
    def expanded(self) -> bool:
        return self._expanded

    @QtCore.Property(str, notify=activeTabChanged)
    def activeTab(self) -> str:
        return self._active_tab

    # ---- Confirmation Queue Properties ----

    @QtCore.Property(bool, notify=confirmationChanged)
    def hasPendingConfirmation(self) -> bool:
        return bool(self._pending_queue)

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingCount(self) -> int:
        return len(self._pending_queue)

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingToolName(self) -> str:
        return self._pending_queue[0].tool_name if self._pending_queue else ""

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingRiskTier(self) -> str:
        return self._pending_queue[0].risk_tier if self._pending_queue else ""

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingSummary(self) -> str:
        return self._pending_queue[0].summary if self._pending_queue else ""

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingArgumentsText(self) -> str:
        return self._pending_queue[0].arguments_text if self._pending_queue else ""

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingTimeoutSeconds(self) -> int:
        return self._pending_queue[0].timeout_seconds if self._pending_queue else 30

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingRemainingSeconds(self) -> int:
        return self._pending_queue[0].remaining_seconds if self._pending_queue else 0

    # ---- Inspector & Settings Properties ----

    @QtCore.Property(str, notify=memoryInfoChanged)
    def memoryStatusText(self) -> str:
        return self._memory_status_text

    @QtCore.Property(str, notify=auditInfoChanged)
    def auditSummaryText(self) -> str:
        return self._audit_summary_text

    @QtCore.Property("QVariantList", notify=settingsChanged)
    def inputDevices(self) -> list[dict[str, str]]:
        return list(self._input_devices)

    @QtCore.Property("QVariantList", notify=settingsChanged)
    def outputDevices(self) -> list[dict[str, str]]:
        return list(self._output_devices)

    @QtCore.Property("QVariantList", notify=settingsChanged)
    def voiceOptions(self) -> list[dict[str, str]]:
        return list(self._voice_options)

    @QtCore.Property(str, notify=settingsChanged)
    def selectedInputDevice(self) -> str:
        val = self._settings.audio.input_device
        return "" if val is None else str(val)

    @QtCore.Property(str, notify=settingsChanged)
    def selectedOutputDevice(self) -> str:
        val = self._settings.audio.output_device
        return "" if val is None else str(val)

    @QtCore.Property(str, notify=settingsChanged)
    def thinkingLevel(self) -> str:
        return self._settings.brain.thinking_level

    @QtCore.Property(str, notify=settingsChanged)
    def personaRegister(self) -> str:
        return self._settings.brain.persona_register

    @QtCore.Property(bool, notify=settingsChanged)
    def googleSearchEnabled(self) -> bool:
        return self._settings.brain.enable_google_search

    @QtCore.Property(str, notify=settingsChanged)
    def visionDefaultTarget(self) -> str:
        return self._settings.vision.default_target

    @QtCore.Property(str, notify=settingsChanged)
    def visionResolution(self) -> str:
        return self._settings.vision.media_resolution

    @QtCore.Property(float, notify=settingsChanged)
    def visionMaxFps(self) -> float:
        return float(self._settings.vision.max_fps)

    @QtCore.Property(bool, notify=settingsChanged)
    def loadingVoices(self) -> bool:
        return self._loading_voices

    @QtCore.Property(str, notify=settingsChanged)
    def settingsStatusText(self) -> str:
        return self._settings_status_text

    # ---- SessionManager & EventBus Wiring ----

    def attach(
        self,
        *,
        event_bus: EventBus,
        session_manager: SessionManager | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        """Subscribe to EventBus streams and bind SessionManager command dispatch."""
        self.detach()
        self._event_bus = event_bus
        self._session_manager = session_manager
        self._loop = loop

        if session_manager is not None:
            self._state_name = session_manager.state.value
            self._muted = session_manager.muted
            self._half_duplex = session_manager.echo_guard.mode == "half_duplex"
            self._incognito = session_manager.memory_manager.incognito
            self._vision_enabled = session_manager.vision_controller.enabled
            self._vision_streaming = session_manager.vision_controller.streaming_active
            self._vision_target = session_manager.vision_controller.target
            self.stateChanged.emit()
            self.mutedChanged.emit()
            self.halfDuplexChanged.emit()
            self.incognitoChanged.emit()
            self.visionChanged.emit()
            self.refreshMemory("")
            self.refreshAudit("", "all", "all")

        self.refreshAudioDevices()

        self._subscriptions = [
            event_bus.subscribe(
                AssistantStateChangedEvent,
                lambda e: self._evState.emit(e.current.value, e.reason),
            ),
            event_bus.subscribe(
                AudioLevelEvent,
                lambda e: self._evAudio.emit(e.direction, float(e.rms)),
            ),
            event_bus.subscribe(
                TranscriptEvent,
                lambda e: self._evTranscript.emit(e.speaker, e.text, e.language or "", e.is_final),
            ),
            event_bus.subscribe(
                SystemAlertEvent,
                lambda e: self._evAlert.emit(e.level, e.message),
            ),
            event_bus.subscribe(
                ConfirmationRequiredEvent,
                lambda e: self._evConfirmReq.emit(
                    e.request_id,
                    e.tool_name,
                    e.risk_tier,
                    e.summary,
                    int(e.timeout_seconds),
                    json.dumps(e.arguments, indent=2, ensure_ascii=False) if e.arguments else "",
                ),
            ),
            event_bus.subscribe(
                ConfirmationResponseEvent,
                lambda e: self._evConfirmResp.emit(e.request_id, e.approved, e.channel),
            ),
            event_bus.subscribe(
                ToolCallRequestedEvent,
                lambda e: self._evToolReq.emit(e.tool_name, e.risk_tier),
            ),
            event_bus.subscribe(
                ToolResultEvent,
                lambda e: self._evToolRes.emit(e.tool_name, e.success, e.summary),
            ),
            event_bus.subscribe(
                ScreenVisionStatusEvent,
                lambda e: self._evVision.emit(e.enabled, e.streaming, e.target, e.reason),
            ),
            event_bus.subscribe(
                MemoryUpdatedEvent,
                lambda e: self._evMemory.emit(e.operation, int(e.count)),
            ),
            event_bus.subscribe(
                ReminderTriggeredEvent,
                lambda e: self._evReminder.emit(e.kind, int(e.alert_id), e.title),
            ),
        ]

    def detach(self) -> None:
        """Unsubscribe EventBus handlers cleanly."""
        self._confirm_timer.stop()
        for sub in self._subscriptions:
            sub.unsubscribe()
        self._subscriptions.clear()
        self._event_bus = None
        self._session_manager = None
        self._loop = None

    def notify_turn_metrics(self, metrics: TurnMetrics) -> None:
        """Callback safe to pass to SessionManager metrics_callback."""
        if metrics.ttfa_ms is not None:
            self._evTtfa.emit(int(round(metrics.ttfa_ms)))

    def _dispatch(self, coro: Coroutine[Any, Any, Any]) -> None:
        if self._loop is None:
            coro.close()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            self._loop.create_task(coro)
        else:
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    # ---- Qt Main-Thread Signal Applicators ----

    @QtCore.Slot(str, str)
    def _apply_state(self, current: str, _reason: str) -> None:
        if self._state_name != current:
            self._state_name = current
            if current in {AssistantState.SLEEPING.value, AssistantState.WARM_STANDBY.value}:
                self._input_level = 0.0
                self._output_level = 0.0
                self.audioLevelsChanged.emit()
            self.stateChanged.emit()

    @QtCore.Slot(str, float)
    def _apply_audio_level(self, direction: str, rms: float) -> None:
        clamped = max(0.0, min(1.0, rms))
        if direction == "input":
            self._input_level = clamped
        else:
            self._output_level = clamped
        self.audioLevelsChanged.emit()

    @QtCore.Slot(str, str, str, bool)
    def _apply_transcript(self, speaker: str, text: str, language: str, is_final: bool) -> None:
        self._transcript_model.add_transcript(
            speaker=speaker,
            text=text,
            language=language or None,
            is_final=is_final,
        )

    @QtCore.Slot(str, str)
    def _apply_alert(self, level: str, message: str) -> None:
        self._transcript_model.add_system_note(
            speaker="system",
            text=message,
            kind="alert",
            meta=level.upper(),
        )

    @QtCore.Slot(str, str, str, str, int, str)
    def _apply_confirm_req(
        self,
        request_id: str,
        tool_name: str,
        risk_tier: str,
        summary: str,
        timeout_seconds: int,
        args_text: str,
    ) -> None:
        prompt = _PendingPrompt(
            request_id=request_id,
            tool_name=tool_name,
            risk_tier=risk_tier,
            summary=summary,
            arguments_text=args_text,
            timeout_seconds=max(1, timeout_seconds),
            remaining_seconds=max(1, timeout_seconds),
        )
        self._pending_queue.append(prompt)
        self.confirmationChanged.emit()
        if not self._confirm_timer.isActive():
            self._confirm_timer.start()
        if not self._expanded:
            self.setExpanded(True)

    @QtCore.Slot(str, bool, str)
    def _apply_confirm_resp(self, request_id: str, approved: bool, channel: str) -> None:
        idx = next(
            (i for i, p in enumerate(self._pending_queue) if p.request_id == request_id),
            0 if self._pending_queue else -1,
        )
        if idx >= 0:
            self._pending_queue.pop(idx)
            self.confirmationChanged.emit()
        if not self._pending_queue:
            self._confirm_timer.stop()
        verdict = "APPROVED" if approved else "DENIED"
        self._transcript_model.add_system_note(
            speaker="system",
            text=f"Action {verdict.lower()} via {channel}",
            kind="alert",
            meta=verdict,
        )

    @QtCore.Slot(str, str)
    def _apply_tool_req(self, tool_name: str, risk_tier: str) -> None:
        self._transcript_model.add_system_note(
            speaker="tool",
            text=f"Running {tool_name}...",
            kind="tool",
            meta=risk_tier.upper(),
        )

    @QtCore.Slot(str, bool, str)
    def _apply_tool_res(self, tool_name: str, success: bool, summary: str) -> None:
        status = "OK" if success else "BLOCKED"
        self._transcript_model.add_system_note(
            speaker="tool",
            text=f"{tool_name}: {summary}",
            kind="tool",
            meta=status,
        )
        if self._active_tab == "audit" and self._session_manager is not None:
            self.refreshAudit(self._audit_query, self._audit_tier, self._audit_decision)

    @QtCore.Slot(bool, bool, str, str)
    def _apply_vision(self, enabled: bool, streaming: bool, target: str, reason: str) -> None:
        self._vision_enabled = enabled
        self._vision_streaming = streaming
        self._vision_target = target
        self.visionChanged.emit()
        label = "ON" if enabled else "OFF"
        mode = "streaming" if streaming else "snapshot"
        suffix = f" ({reason})" if reason else ""
        self._transcript_model.add_system_note(
            speaker="system",
            text=f"Screen Vision {label} [{mode}, {target}]{suffix}",
            kind="alert",
            meta="VISION",
        )

    @QtCore.Slot(str, int)
    def _apply_memory(self, operation: str, count: int) -> None:
        if operation in {"consolidate", "delete"}:
            self._transcript_model.add_system_note(
                speaker="system",
                text=f"Memory {operation} ({count} item(s))",
                kind="alert",
                meta="MEMORY",
            )
        if self._active_tab == "memory" and self._session_manager is not None:
            self.refreshMemory(self._memory_query)

    @QtCore.Slot(str, int, str)
    def _apply_reminder(self, kind: str, alert_id: int, title: str) -> None:
        self._transcript_model.add_system_note(
            speaker="system",
            text=f"{kind.upper()} #{alert_id}: {title}",
            kind="alert",
            meta="ALERT",
        )

    @QtCore.Slot(int)
    def _apply_ttfa(self, ttfa_ms: int) -> None:
        self._ttfa_ms = ttfa_ms
        self.ttfaChanged.emit()

    @QtCore.Slot(object, str)
    def _apply_memory_rows(self, items: list[MemoryListItem], status_text: str) -> None:
        self._memory_model.set_items(items)
        self._memory_status_text = status_text
        self.memoryInfoChanged.emit()

    @QtCore.Slot(object, str)
    def _apply_audit_rows(self, entries: list[AuditEntry], summary_text: str) -> None:
        self._audit_model.set_entries(entries)
        self._audit_summary_text = summary_text
        self.auditInfoChanged.emit()

    @QtCore.Slot(object, str)
    def _apply_voices_loaded(self, options: list[dict[str, str]], status_text: str) -> None:
        self._loading_voices = False
        if options:
            self._voice_options = options
        self._settings_status_text = status_text
        self.settingsChanged.emit()

    @QtCore.Slot(str, bool)
    def _apply_settings_feedback(self, status_text: str, half_duplex_val: bool) -> None:
        self._half_duplex = half_duplex_val
        self._settings_status_text = status_text
        self.halfDuplexChanged.emit()
        self.languageChanged.emit()
        self.settingsChanged.emit()

    @QtCore.Slot()
    def _tick_confirmation_countdown(self) -> None:
        if not self._pending_queue:
            self._confirm_timer.stop()
            return
        for item in self._pending_queue:
            if item.remaining_seconds > 0:
                item.remaining_seconds -= 1
        self.confirmationChanged.emit()
        if all(item.remaining_seconds <= 0 for item in self._pending_queue):
            self._confirm_timer.stop()

    # ---- Navigation & Core HUD Slots ----

    @QtCore.Slot(bool)
    def setExpanded(self, value: bool) -> None:
        """Expand to MainHUD (True) or collapse back into FloatingOrb (False)."""
        target = bool(value)
        if self._expanded != target:
            self._expanded = target
            self.expandedChanged.emit()

    @QtCore.Slot()
    def toggleExpanded(self) -> None:
        """Toggle between FloatingOrb and MainHUD."""
        self.setExpanded(not self._expanded)

    @QtCore.Slot(str)
    def setActiveTab(self, tab: str) -> None:
        """Switch MainHUD workspace tab ('live', 'memory', 'audit', 'settings')."""
        clean = tab.strip().lower()
        if clean not in _VALID_TABS or self._active_tab == clean:
            return
        self._active_tab = clean
        self.activeTabChanged.emit()
        if clean == "memory":
            self.refreshMemory(self._memory_query)
        elif clean == "audit":
            self.refreshAudit(self._audit_query, self._audit_tier, self._audit_decision)
        elif clean == "settings":
            self.refreshAudioDevices()

    @QtCore.Slot()
    def onGlobalHotkey(self) -> None:
        """Toggle Orb <-> MainHUD on Ctrl+Shift+J and auto-wake if sleeping."""
        next_expanded = not self._expanded
        self.setExpanded(next_expanded)
        if (
            next_expanded
            and self._session_manager is not None
            and self._session_manager.state == AssistantState.SLEEPING
        ):
            self._dispatch(self._session_manager.wake_up(reason="hotkey"))

    @QtCore.Slot()
    def toggleSleepWake(self) -> None:
        """Put awake JARVIS to sleep or wake sleeping JARVIS."""
        if self._session_manager is None:
            return
        if self._state_name == AssistantState.SLEEPING.value:
            self._dispatch(self._session_manager.wake_up(reason="gui_toggle"))
        else:
            self._dispatch(self._session_manager.go_to_sleep(reason="gui_toggle"))

    @QtCore.Slot()
    def toggleMute(self) -> None:
        """Toggle microphone forwarding mute state."""
        next_muted = not self._muted
        self._muted = next_muted
        if self._session_manager is not None:
            self._session_manager.muted = next_muted
        self.mutedChanged.emit()

    @QtCore.Slot()
    def toggleHalfDuplex(self) -> None:
        """Toggle EchoGuard between speaker-safe half_duplex and full_duplex."""
        next_hd = not self._half_duplex
        self._half_duplex = next_hd
        mode: EchoGuardMode = "half_duplex" if next_hd else "full_duplex"
        self._settings.audio.echo_guard_mode = mode
        if self._session_manager is not None:
            self._session_manager.echo_guard.mode = mode
        self.halfDuplexChanged.emit()
        self.settingsChanged.emit()

    @QtCore.Slot()
    def toggleVision(self) -> None:
        """Toggle Tier-3 screen vision opt-in ON/OFF from explicit HUD/Tray action."""
        if self._session_manager is None:
            self._vision_enabled = not self._vision_enabled
            self.visionChanged.emit()
            return
        vc = self._session_manager.vision_controller
        if vc.enabled:
            self._dispatch(vc.disable(reason="gui_toggle"))
        else:
            self._dispatch(
                vc.enable(
                    target=self._settings.vision.default_target,
                    streaming=True,
                    reason="gui_toggle",
                )
            )

    @QtCore.Slot()
    def snapVision(self) -> None:
        """Trigger a single forced screen capture frame from explicit HUD click."""
        if self._session_manager is None:
            return
        self._dispatch(self._snap_vision_async())

    async def _snap_vision_async(self) -> None:
        assert self._session_manager is not None
        vc = self._session_manager.vision_controller
        if not vc.enabled:
            await vc.enable(
                target=self._settings.vision.default_target,
                streaming=False,
                reason="gui_snap",
            )
        outcome = await vc.capture_and_send(force=True)
        if outcome.status != "captured":
            self._evAlert.emit("warning", f"Vision snapshot {outcome.status}: {outcome.reason}")

    @QtCore.Slot()
    def toggleIncognito(self) -> None:
        """Toggle read-only Incognito memory mode."""
        if self._session_manager is None:
            self._incognito = not self._incognito
            self.incognitoChanged.emit()
            return
        next_val = not self._incognito
        self._incognito = next_val
        self.incognitoChanged.emit()
        self._dispatch(self._session_manager.memory_manager.set_incognito(next_val))

    @QtCore.Slot(str)
    def setLanguageMode(self, mode: str) -> None:
        """Switch live conversation language ('adaptive', 'english', or 'tamil')."""
        clean = mode.strip().lower()
        if clean not in {"adaptive", "english", "tamil"}:
            return
        self._language_mode = clean
        self._settings.brain.language_mode = clean  # type: ignore[assignment]
        self.languageChanged.emit()
        if self._session_manager is not None:
            self._dispatch(self._session_manager.update_language_mode(clean))

    @QtCore.Slot()
    def cycleLanguageMode(self) -> None:
        """Cycle between adaptive -> english -> tamil in HUD quick pill."""
        order = ("adaptive", "english", "tamil")
        try:
            next_idx = (order.index(self._language_mode) + 1) % len(order)
        except ValueError:
            next_idx = 0
        self.setLanguageMode(order[next_idx])

    @QtCore.Slot()
    def stopSpeaking(self) -> None:
        """Immediately interrupt active output playback (barge-in)."""
        if self._session_manager is not None:
            self._dispatch(self._session_manager.stop_speaking())

    @QtCore.Slot(bool)
    def resolveConfirmation(self, approved: bool) -> None:
        """Resolve the front queued Tier-2/3 confirmation prompt from the HUD."""
        req_id = self._pending_queue[0].request_id if self._pending_queue else None
        if self._session_manager is not None:
            self._dispatch(
                self._session_manager.confirmation_broker.resolve(
                    approved=bool(approved),
                    channel="gui",
                    request_id=req_id,
                )
            )
            return
        self._apply_confirm_resp(req_id or "", bool(approved), "gui")

    # ---- Memory Inspector Slots ----

    @QtCore.Slot(str)
    def refreshMemory(self, query: str = "") -> None:
        """Load persistent profile/episode overview or hybrid recall matches."""
        self._memory_query = query.strip()
        if self._session_manager is None:
            return
        self._dispatch(self._refresh_memory_async(self._memory_query))

    async def _refresh_memory_async(self, query: str) -> None:
        assert self._session_manager is not None
        mm = self._session_manager.memory_manager
        items: list[MemoryListItem] = []
        if query:
            matches = await mm.recall(query, limit=30, include_turns=True)
            for m in matches:
                title = (
                    str(m.metadata.get("fact_key") or f"Profile #{m.record_id}")
                    if m.source_type == "profile"
                    else f"{m.source_type.capitalize()} #{m.record_id}"
                )
                cat = str(m.metadata.get("category") or m.source_type)
                conf = float(m.metadata.get("confidence", 1.0))
                src = str(m.metadata.get("source") or "recall")
                items.append(
                    MemoryListItem(
                        record_id=m.record_id,
                        kind=m.source_type,
                        category=cat,
                        title=title,
                        content=m.text,
                        score=m.score,
                        confidence=conf,
                        source=src,
                        timestamp=m.timestamp_utc,
                    )
                )
            status = f"{len(items)} recall match(es) for '{query}'"
        else:
            facts, episodes = await asyncio.to_thread(
                mm.list_overview, max_facts=60, max_episodes=15
            )
            for f in facts:
                items.append(
                    MemoryListItem(
                        record_id=f.id,
                        kind="profile",
                        category=f.category,
                        title=f.key,
                        content=f.value,
                        score=0.0,
                        confidence=f.confidence,
                        source=f.source,
                        timestamp=f.updated_at_utc,
                    )
                )
            for ep in episodes:
                items.append(
                    MemoryListItem(
                        record_id=ep.id,
                        kind="episode",
                        category=", ".join(ep.topics) if ep.topics else "episode",
                        title=f"Session Episode #{ep.id}",
                        content=ep.summary,
                        score=0.0,
                        confidence=1.0,
                        source=f"{ep.turn_count} turns",
                        timestamp=ep.ended_at_utc,
                    )
                )
            status = f"{len(facts)} fact(s), {len(episodes)} episode(s)"
        self._evMemoryRows.emit(items, status)

    @QtCore.Slot(str, str, str)
    def saveMemoryFact(self, category: str, key: str, value: str) -> None:
        """Create or update a persistent user profile fact from MemoryInspector."""
        clean_cat = category.strip().lower() or "general"
        clean_key = key.strip()
        clean_val = value.strip()
        if not clean_key or not clean_val:
            self._memory_status_text = "Enter both a fact key and value."
            self.memoryInfoChanged.emit()
            return
        if self._session_manager is None:
            return
        self._dispatch(self._save_memory_fact_async(clean_cat, clean_key, clean_val))

    async def _save_memory_fact_async(self, category: str, key: str, value: str) -> None:
        assert self._session_manager is not None
        mm = self._session_manager.memory_manager
        fact = await mm.remember_fact(key=key, value=value, category=category, source="gui")
        if fact is None:
            self._evAlert.emit("warning", "Cannot save fact while Incognito mode is ON.")
            return
        await self._refresh_memory_async(self._memory_query)

    @QtCore.Slot(str, int)
    def deleteMemoryItem(self, kind: str, record_id: int) -> None:
        """Delete a single profile fact, episode, or recalled turn by ID."""
        if self._session_manager is None:
            return
        norm_kind = kind.strip().lower()
        if norm_kind not in {"profile", "episode", "turn"}:
            return
        self._dispatch(self._delete_memory_item_async(norm_kind, int(record_id)))

    async def _delete_memory_item_async(self, kind: str, record_id: int) -> None:
        assert self._session_manager is not None
        await self._session_manager.memory_manager.forget(
            memory_id=record_id,
            kind=kind,  # type: ignore[arg-type]
        )
        await self._refresh_memory_async(self._memory_query)

    @QtCore.Slot()
    def consolidateMemoryNow(self) -> None:
        """Manually consolidate the active working session transcript."""
        if self._session_manager is None:
            return
        self._dispatch(self._consolidate_now_async())

    async def _consolidate_now_async(self) -> None:
        assert self._session_manager is not None
        payload = await self._session_manager.memory_manager.consolidate_session()
        await self._refresh_memory_async(self._memory_query)
        if payload is None:
            self._evAlert.emit("info", "Nothing consolidated (incognito ON or fewer than 2 turns).")
        else:
            self._evAlert.emit(
                "info",
                f"Consolidated {len(payload.facts)} fact(s): {payload.episode_summary}",
            )

    # ---- Audit Viewer Slots ----

    @QtCore.Slot(str, str, str)
    def refreshAudit(self, query: str = "", risk_tier: str = "all", decision: str = "all") -> None:
        """Filter and load SQLite audit_log rows into AuditListModel."""
        self._audit_query = query.strip()
        self._audit_tier = risk_tier.strip().lower() or "all"
        self._audit_decision = decision.strip().lower() or "all"
        if self._session_manager is None:
            return
        self._dispatch(
            self._refresh_audit_async(self._audit_query, self._audit_tier, self._audit_decision)
        )

    async def _refresh_audit_async(self, query: str, tier: str, decision: str) -> None:
        assert self._session_manager is not None
        audit = self._session_manager.audit_logger
        entries, counts = await asyncio.to_thread(
            lambda: (
                audit.search(query=query, risk_tier=tier, decision=decision, limit=120),
                audit.summary_counts(),
            )
        )
        summary = (
            f"Showing {len(entries)} | Total: {counts['total']} "
            f"(Allowed: {counts['allowed']}, Denied: {counts['denied']})"
        )
        self._evAuditRows.emit(entries, summary)

    # ---- Settings Drawer Slots ----

    @QtCore.Slot()
    def refreshAudioDevices(self) -> None:
        """Enumerate OS microphones and speakers into inputDevices / outputDevices."""
        in_list = [{"label": "Default (OS)", "spec": ""}]
        out_list = [{"label": "Default (OS)", "spec": ""}]
        with contextlib.suppress(Exception):
            for dev in list_audio_devices():
                tag = f"[{dev.index}] {dev.name} ({dev.hostapi})"
                if dev.max_input_channels > 0:
                    in_list.append({"label": tag, "spec": str(dev.index)})
                if dev.max_output_channels > 0:
                    out_list.append({"label": tag, "spec": str(dev.index)})
        self._input_devices = in_list
        self._output_devices = out_list
        self.settingsChanged.emit()

    @QtCore.Slot(str, str)
    def loadRemoteVoices(self, language_filter: str = "", query: str = "") -> None:
        """Fetch prebuilt Gemini Live voices asynchronously without blocking UI."""
        if self._loading_voices or self._loop is None:
            return
        self._loading_voices = True
        self._settings_status_text = "Fetching Gemini Live preset voices..."
        self.settingsChanged.emit()
        self._dispatch(self._load_remote_voices_async(language_filter.strip(), query.strip()))

    async def _load_remote_voices_async(self, language_filter: str, query: str) -> None:
        try:
            voices = await asyncio.to_thread(
                list_prebuilt_voices,
                self._settings,
                language_filter or None,
                query or None,
            )
            options = [
                {
                    "id": v.voice_id,
                    "label": f"{v.voice_id} ({v.language_code or 'multi'}, {v.gender})",
                }
                for v in voices[:120]
            ]
            current = (self._settings.brain.voice_name or "").strip()
            if current and all(opt["id"] != current for opt in options):
                options.insert(0, {"id": current, "label": f"{current} (Current)"})
            self._evVoicesLoaded.emit(
                options, f"Loaded {len(voices)} voice(s) (showing top {len(options)})."
            )
        except Exception as exc:
            self._evVoicesLoaded.emit([], f"Voice lookup failed: {exc}")

    @QtCore.Slot(str, str, str)
    def applyAudioSettings(self, input_spec: str, output_spec: str, echo_mode: str) -> None:
        """Apply microphone/speaker selection and EchoGuard mode cleanly live."""
        norm_in: str | int | None = (
            int(input_spec) if input_spec.isdigit() else (input_spec or None)
        )
        norm_out: str | int | None = (
            int(output_spec) if output_spec.isdigit() else (output_spec or None)
        )
        mode = echo_mode.strip().lower()
        if mode not in {"half_duplex", "adaptive_vad", "full_duplex"}:
            mode = self._settings.audio.echo_guard_mode

        if self._session_manager is None:
            self._settings.audio.input_device = norm_in
            self._settings.audio.output_device = norm_out
            self._settings.audio.echo_guard_mode = mode  # type: ignore[assignment]
            self._apply_settings_feedback("Audio settings updated.", mode == "half_duplex")
            return
        self._dispatch(self._apply_audio_async(norm_in, norm_out, mode))

    async def _apply_audio_async(
        self,
        input_spec: str | int | None,
        output_spec: str | int | None,
        echo_mode: str,
    ) -> None:
        assert self._session_manager is not None
        self._settings.audio.echo_guard_mode = echo_mode  # type: ignore[assignment]
        self._session_manager.echo_guard.mode = echo_mode  # type: ignore[assignment]
        try:
            await self._session_manager.switch_audio_devices(
                input_device=input_spec,
                output_device=output_spec,
            )
            msg = f"Audio active (EchoGuard: {echo_mode})."
        except Exception as exc:
            msg = f"Audio switch error: {exc}"
            self._evAlert.emit("error", msg)
        self._evSettingsFeedback.emit(msg, echo_mode == "half_duplex")

    @QtCore.Slot(str, str, str, str, bool)
    def applyBrainSettings(
        self,
        voice_name: str,
        language_mode: str,
        thinking_level: str,
        persona_register: str,
        google_search: bool,
    ) -> None:
        """Apply brain/voice/persona settings live and reconnect when needed."""
        clean_voice = voice_name.strip() or self._settings.brain.voice_name
        clean_lang = language_mode.strip().lower()
        clean_think = thinking_level.strip().lower()
        clean_reg = persona_register.strip().lower()

        reconnect_needed = (
            clean_voice != self._settings.brain.voice_name
            or clean_think != self._settings.brain.thinking_level
            or clean_reg != self._settings.brain.persona_register
            or bool(google_search) != self._settings.brain.enable_google_search
        )
        lang_changed = clean_lang != self._language_mode

        self._settings.brain.voice_name = clean_voice
        if clean_lang in {"adaptive", "english", "tamil"}:
            self._settings.brain.language_mode = clean_lang  # type: ignore[assignment]
            self._language_mode = clean_lang
        if clean_think in {"minimal", "low", "medium", "high"}:
            self._settings.brain.thinking_level = clean_think  # type: ignore[assignment]
        if clean_reg in {"respectful_tanglish", "casual_buddy", "formal_butler"}:
            self._settings.brain.persona_register = clean_reg  # type: ignore[assignment]
        self._settings.brain.enable_google_search = bool(google_search)

        self.languageChanged.emit()
        self.settingsChanged.emit()

        if self._session_manager is None:
            self._settings_status_text = "Brain settings applied."
            self.settingsChanged.emit()
            return
        self._dispatch(self._apply_brain_async(reconnect_needed, lang_changed))

    async def _apply_brain_async(self, reconnect_needed: bool, lang_changed: bool) -> None:
        assert self._session_manager is not None
        try:
            if reconnect_needed:
                await self._session_manager.reconnect_with_updated_config()
                msg = f"Reconnected live session ({self._settings.brain.voice_name})."
            elif lang_changed:
                await self._session_manager.update_language_mode(self._language_mode)
                msg = f"Updated live language mode to {self._language_mode}."
            else:
                msg = "Brain settings synced."
        except Exception as exc:
            msg = f"Brain update failed: {exc}"
            self._evAlert.emit("error", msg)
        self._evSettingsFeedback.emit(msg, self._half_duplex)

    @QtCore.Slot(str, str, float, bool)
    def applyVisionSettings(
        self,
        default_target: str,
        media_resolution: str,
        max_fps: float,
        orb_always_on_top: bool,
    ) -> None:
        """Apply Screen Vision and HUD settings cleanly."""
        clean_target = default_target.strip().lower()
        clean_res = media_resolution.strip().lower()
        clamped_fps = max(0.2, min(2.0, float(max_fps)))
        if clean_target in {"primary", "active_window"}:
            self._settings.vision.default_target = clean_target  # type: ignore[assignment]
        if clean_res in {"low", "medium", "high"}:
            self._settings.vision.media_resolution = clean_res  # type: ignore[assignment]
        self._settings.vision.max_fps = clamped_fps
        self._settings.gui.orb_always_on_top = bool(orb_always_on_top)
        self._settings_status_text = (
            f"Vision updated ({self._settings.vision.default_target}, "
            f"{self._settings.vision.media_resolution}, {clamped_fps:.1f} FPS)."
        )
        self.settingsChanged.emit()
        if self._session_manager is not None and clean_target in {"primary", "active_window"}:
            self._dispatch(self._session_manager.vision_controller.set_target(clean_target))

    @QtCore.Slot()
    def saveDefaults(self) -> None:
        """Persist non-secret runtime defaults to gitignored data/user_settings.yaml."""
        try:
            saved_path = save_user_settings(self._settings)
            self._settings_status_text = f"Saved defaults to {saved_path}"
        except Exception as exc:
            self._settings_status_text = f"Failed to save defaults: {exc}"
        self.settingsChanged.emit()

    # ---- Text / Slash Command Dispatch ----

    @QtCore.Slot(str)
    def sendText(self, raw_text: str) -> None:
        """Dispatch typed English/Tamil/Tanglish message or HUD slash command."""
        text = raw_text.strip()
        if not text:
            return
        if text.startswith("/"):
            self._handle_slash_command(text)
            return
        if self._session_manager is not None:
            self._dispatch(self._session_manager.send_text(text))
        else:
            self._transcript_model.add_transcript(speaker="user", text=text, is_final=True)

    def _handle_slash_command(self, line: str) -> None:
        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd in {"/quit", "/exit"}:
            self.requestQuit()
            return
        if cmd == "/sleep" and self._session_manager is not None:
            self._dispatch(self._session_manager.go_to_sleep(reason="gui_command"))
            return
        if cmd == "/wake" and self._session_manager is not None:
            self._dispatch(self._session_manager.wake_up(reason="gui_command"))
            return
        if cmd == "/stop":
            self.stopSpeaking()
            return
        if cmd in {"/mute", "/unmute"}:
            want_mute = cmd == "/mute"
            if self._muted != want_mute:
                self.toggleMute()
            return
        if cmd == "/lang":
            if arg in {"adaptive", "english", "tamil"}:
                self.setLanguageMode(arg)
            else:
                self._apply_alert("info", "Usage: /lang <adaptive|english|tamil>")
            return
        if cmd == "/vision":
            vis_arg = arg.lower()
            should_toggle = (vis_arg == "off" and self._vision_enabled) or (
                vis_arg.startswith("on") and not self._vision_enabled
            )
            if should_toggle:
                self.toggleVision()
            elif vis_arg.startswith("snap"):
                self.snapVision()
            else:
                self._apply_alert(
                    "info",
                    f"Vision: enabled={self._vision_enabled}, target={self._vision_target}",
                )
            return
        if cmd == "/incognito":
            desired = arg.lower()
            should_toggle = (
                desired in {"", "toggle"}
                or (desired in {"on", "true", "1"} and not self._incognito)
                or (desired in {"off", "false", "0"} and self._incognito)
            )
            if should_toggle:
                self.toggleIncognito()
            return
        if cmd in {"/memory", "/audit", "/settings", "/live"}:
            self.setActiveTab(cmd.lstrip("/"))
            if cmd == "/memory" and arg:
                self.refreshMemory(arg)
            return
        self._apply_alert("info", f"Unknown GUI command: {cmd}")

    @QtCore.Slot()
    def requestQuit(self) -> None:
        """Request graceful JARVIS shutdown from HUD or Tray menu."""
        self.quitRequested.emit()
        if self._on_quit is not None:
            self._on_quit()


__all__ = [
    "AuditListModel",
    "JarvisBridge",
    "MemoryListItem",
    "MemoryListModel",
    "TranscriptEntry",
    "TranscriptListModel",
]
