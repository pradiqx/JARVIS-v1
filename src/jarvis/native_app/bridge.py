"""Qt 6 QObject bridge connecting JARVIS EventBus/SessionManager directly to QML views."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable, Coroutine
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6 import QtCore

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings, save_user_settings
from jarvis.core.events import (
    AssistantStateChangedEvent,
    AudioLevelEvent,
    ConfirmationRequiredEvent,
    ConfirmationResponseEvent,
    ConnectorsUpdatedEvent,
    MCPUpdatedEvent,
    MemoryUpdatedEvent,
    PluginsUpdatedEvent,
    RagUpdatedEvent,
    ReminderTriggeredEvent,
    ScreenVisionStatusEvent,
    SystemAlertEvent,
    ToolCallRequestedEvent,
    ToolResultEvent,
    TranscriptEvent,
    WorkflowTriggeredEvent,
    WorkflowUpdatedEvent,
)
from jarvis.native_app._bridge_audio_pc import _BridgeAudioPcMixin
from jarvis.native_app._bridge_extensions import _BridgeExtensionsMixin
from jarvis.native_app._bridge_security_schedules import _BridgeSecuritySchedulesMixin
from jarvis.native_app._bridge_workspace import _BridgeWorkspaceMixin
from jarvis.native_app._collectors import (
    format_workflow_template_rows,
    friendly_state_summary,
)
from jarvis.native_app.models import RecordListModel, TranscriptListModel
from jarvis.tools.base import ToolCallPayload
from jarvis.workflows.templates import list_workflow_templates

if TYPE_CHECKING:
    from jarvis.brain.session_manager import SessionManager
    from jarvis.core.event_bus import EventBus, Subscription

logger = get_logger("jarvis.native_app.bridge")


class NativeBridge(
    _BridgeAudioPcMixin,
    _BridgeWorkspaceMixin,
    _BridgeExtensionsMixin,
    _BridgeSecuritySchedulesMixin,
    QtCore.QObject,
):
    """Thread-safe in-process bridge backing the Warm Everyday Studio QML application."""

    # Window / lifecycle signals consumed by MainApp.qml & tray
    showRequested = QtCore.Signal()
    hideRequested = QtCore.Signal()
    toggleRequested = QtCore.Signal()
    quitRequested = QtCore.Signal()

    # Property change signals
    themeChanged = QtCore.Signal()
    activeTabChanged = QtCore.Signal()
    conversationOpenChanged = QtCore.Signal()
    stateChanged = QtCore.Signal()
    audioLevelChanged = QtCore.Signal()
    windowVisibleChanged = QtCore.Signal()
    mutedChanged = QtCore.Signal()
    visionChanged = QtCore.Signal()
    incognitoChanged = QtCore.Signal()
    settingsChanged = QtCore.Signal()
    busyChanged = QtCore.Signal()
    bannerChanged = QtCore.Signal()
    toastAdded = QtCore.Signal(str, str)
    toolJumpRequested = QtCore.Signal(str)
    confirmationChanged = QtCore.Signal()
    voiceStatusChanged = QtCore.Signal()
    pcChanged = QtCore.Signal()
    filesChanged = QtCore.Signal()
    browserChanged = QtCore.Signal()
    workspaceChanged = QtCore.Signal()
    extensionsChanged = QtCore.Signal()
    securityMemoryChanged = QtCore.Signal()
    schedulesHealthChanged = QtCore.Signal()

    # Internal cross-thread marshaling signals (EventBus -> Qt Main Thread)
    _sigStateEvent = QtCore.Signal(str)
    _sigAudioLevelEvent = QtCore.Signal(float, str)
    _sigTranscriptEvent = QtCore.Signal(str, str, str, bool)
    _sigConfirmRequired = QtCore.Signal(str, str, str, str, str, int, int, str)
    _sigConfirmResolved = QtCore.Signal(str)
    _sigToolActivity = QtCore.Signal(str, str, bool, str)
    _sigAlertEvent = QtCore.Signal(str, str, str)
    _sigVisionEvent = QtCore.Signal(bool, str)
    _sigDomainRefresh = QtCore.Signal(str)
    _sigAsyncCallback = QtCore.Signal(object)

    def __init__(
        self,
        settings: JarvisSettings,
        parent: QtCore.QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._manager: SessionManager | None = None
        self._bus: EventBus | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subs: list[Subscription] = []
        self._pending_futures: set[Any] = set()
        self._closing = False
        self._main_window: QtCore.QObject | None = None

        # Global shell state
        self._is_dark: bool = bool(settings.gui.native_dark)
        self._active_tab: int = 0
        self._conversation_open: bool = False
        self._state_name: str = "SLEEPING"
        self._state_label: str = "Asleep"
        self._state_explanation: str = (
            "JARVIS is starting up. Use Ask JARVIS or Wake Up whenever you are ready."
        )
        self._is_offline: bool = bool(settings.offline.enabled)
        self._window_visible: bool = True
        self._muted: bool = False
        self._vision_enabled: bool = False
        self._private_mode: bool = bool(settings.memory.incognito_default)
        self._mic_level: float = 0.0
        self._speaker_level: float = 0.0
        self._audio_spectrum: list[float] = [0.0] * 16
        self._busy_count: int = 0
        self._status_banner_text: str = ""
        self._status_banner_kind: str = "info"
        self._telemetry_timer = QtCore.QTimer(self)
        self._telemetry_timer.setInterval(3000)
        self._telemetry_timer.timeout.connect(self._on_telemetry_tick)

        # Confirmation queue
        self._pending_prompts: list[dict[str, Any]] = []

        # Tab 1: Audio & Voice
        self._input_device_name: str = "System Default Microphone"
        self._output_device_name: str = "System Default Speaker"
        self._voice_fetch_status: str = ""

        # Tab 2: PC & Browser
        self._system_volume: int = 0
        self._system_muted: bool = False
        self._screen_brightness: int = 0
        self._media_title: str = ""
        self._media_artist: str = ""
        self._media_status: str = ""
        self._media_app: str = ""
        self._vision_target: str = settings.vision.default_target
        self._vision_frames_sent: int = 0
        self._vision_preview_url: str = ""
        self._vision_blocked_reason: str = ""
        self._current_folder: str = str((Path.home() / "Desktop").resolve())
        self._file_filter: str = ""
        self._selected_file_path: str = ""
        self._selected_file_name: str = ""
        self._selected_file_content: str = ""
        self._selected_file_meta: str = ""
        self._clipboard_text: str = ""
        self._browser_status_text: str = "Browser idle — open a tab or connect when needed."

        # Tab 3: Workspace
        self._google_oauth_connected: bool = False
        self._google_app_pw_configured: bool = False
        self._google_client_id_configured: bool = False
        self._gmail_address: str = ""
        self._workspace_auth_method: str = "none"
        self._workspace_can_write: bool = False
        self._selected_email_id: str = ""
        self._selected_email_subject: str = ""
        self._selected_email_from: str = ""
        self._selected_email_to: str = ""
        self._selected_email_date: str = ""
        self._selected_email_body: str = ""
        self._selected_email_unread: bool = False
        self._selected_email_starred: bool = False
        self._workspace_summary_text: str = ""

        # Tab 4: Tools & Extensions
        self._last_tool_result_title: str = ""
        self._last_tool_result_json: str = ""

        # Tab 5: Security & Memory
        self._safety_preset: str = str(settings.web.safety_preset)
        self._autostart_enabled: bool = False
        self._memory_count_summary: str = "0 saved facts · 0 episodes"
        self._audit_summary_text: str = "0 logged actions"

        # Tab 6: Schedules & Health
        self._cpu_percent: float = 0.0
        self._ram_percent: float = 0.0
        self._ram_used_gb: float = 0.0
        self._ram_total_gb: float = 0.0
        self._battery_percent: int = -1
        self._battery_plugged: bool = False
        self._uptime_text: str = "0m 0s"
        self._os_summary: str = ""
        self._ollama_reachable: bool = False
        self._ollama_model: str = settings.offline.ollama_model
        self._gemini_key_status: str = "Checking..."
        self._ttfa_ms: int = 0
        self._rag_stats_text: str = "0 documents · 0 chunks"
        self._env_check_summary: str = ""

        # QAbstractListModels
        self._transcript_model = TranscriptListModel(max_entries=240, parent=self)
        self._activity_model = RecordListModel(["timestamp", "tool", "status", "summary"], self)

        self._audio_inputs_model = RecordListModel(
            ["deviceId", "name", "hostapi", "rate", "isDefault", "selected"], self
        )
        self._audio_outputs_model = RecordListModel(
            ["deviceId", "name", "hostapi", "rate", "isDefault", "selected"], self
        )
        self._voices_model = RecordListModel(
            [
                "voiceId",
                "displayName",
                "languageCode",
                "gender",
                "accent",
                "persona",
                "description",
                "selected",
            ],
            self,
        )

        self._windows_model = RecordListModel(["hwnd", "title", "processName", "pid"], self)
        self._apps_model = RecordListModel(["name", "queryKey", "path"], self)
        self._browser_tabs_model = RecordListModel(["targetId", "title", "url", "isActive"], self)
        self._files_model = RecordListModel(
            ["name", "path", "isDir", "sizeDisplay", "modified"], self
        )

        self._gmail_messages_model = RecordListModel(
            [
                "itemId",
                "threadId",
                "sender",
                "to",
                "cc",
                "subject",
                "date",
                "snippet",
                "unread",
                "starred",
                "labels",
            ],
            self,
        )
        self._gmail_attachments_model = RecordListModel(
            ["filename", "mimeType", "sizeBytes", "sizeDisplay", "attachmentId"], self
        )
        self._gmail_drafts_model = RecordListModel(["itemId", "to", "subject", "snippet"], self)
        self._calendar_events_model = RecordListModel(
            ["itemId", "summary", "start", "end", "location", "description", "htmlLink"], self
        )
        self._drive_files_model = RecordListModel(
            ["itemId", "name", "mimeType", "modifiedTime", "sizeDisplay", "webViewLink"], self
        )
        self._contacts_model = RecordListModel(["name", "email", "phone", "organization"], self)
        self._alerts_model = RecordListModel(
            ["itemId", "kind", "label", "status", "triggerDisplay"], self
        )
        self._notes_model = RecordListModel(
            ["itemId", "kind", "content", "completed", "createdDisplay"], self
        )

        self._gallery_model = RecordListModel(
            [
                "itemId",
                "name",
                "category",
                "description",
                "kind",
                "configured",
                "isEnabled",
                "needsOAuth",
                "oauthConnected",
                "hasAppPassword",
                "missingSecrets",
                "fieldsJson",
                "toolsSummary",
            ],
            self,
        )
        self._plugins_model = RecordListModel(
            [
                "itemId",
                "name",
                "version",
                "description",
                "author",
                "isEnabled",
                "status",
                "effectiveTier",
                "toolsSummary",
                "error",
            ],
            self,
        )
        self._mcp_servers_model = RecordListModel(
            [
                "itemId",
                "name",
                "transport",
                "isEnabled",
                "status",
                "riskTier",
                "toolPrefix",
                "endpointSummary",
                "toolCount",
                "toolsSummary",
                "error",
            ],
            self,
        )
        self._rest_connectors_model = RecordListModel(
            [
                "itemId",
                "name",
                "description",
                "baseUrl",
                "isEnabled",
                "allowLocal",
                "riskTier",
                "actionsCount",
                "missingSecrets",
                "toolNamesSummary",
                "error",
            ],
            self,
        )
        self._tools_model = RecordListModel(
            [
                "name",
                "description",
                "riskTier",
                "tierOverride",
                "effectiveTier",
                "disabled",
                "argCount",
                "argsSummary",
                "schemaJson",
            ],
            self,
        )

        self._memory_facts_model = RecordListModel(
            ["itemId", "category", "key", "value", "confidence", "source", "updated"], self
        )
        self._memory_history_model = RecordListModel(
            ["itemId", "factId", "category", "key", "oldValue", "newValue", "changedAt"], self
        )
        self._memory_search_model = RecordListModel(
            ["recordId", "sourceType", "text", "score", "timestamp"], self
        )
        self._audit_model = RecordListModel(
            [
                "itemId",
                "timestamp",
                "toolName",
                "riskTier",
                "decision",
                "channel",
                "outcome",
                "argsPreview",
                "durationMs",
            ],
            self,
        )
        self._allowed_roots_model = RecordListModel(["path", "itemIdx"], self)
        self._blocked_paths_model = RecordListModel(["path", "itemIdx"], self)
        self._blocked_shell_model = RecordListModel(["pattern", "itemIdx"], self)
        self._secrets_model = RecordListModel(["key", "sourceLabel"], self)
        self._onboarding_checks_model = RecordListModel(
            ["itemId", "title", "status", "detail", "actionHint"], self
        )

        self._workflows_model = RecordListModel(
            [
                "itemId",
                "name",
                "description",
                "isEnabled",
                "allowUnattendedTier2",
                "triggerType",
                "triggerSummary",
                "stepsCount",
                "nextRunLocal",
                "lastRunUtc",
                "lastStatus",
            ],
            self,
        )
        self._workflow_templates_model = RecordListModel(
            ["itemId", "name", "category", "description"], self
        )
        self._workflow_templates_model.set_items(
            format_workflow_template_rows(list_workflow_templates())
        )
        self._workflow_runs_model = RecordListModel(
            [
                "itemId",
                "workflowId",
                "workflowName",
                "triggerSource",
                "startedAt",
                "finishedAt",
                "status",
                "summary",
                "error",
            ],
            self,
        )
        self._rag_docs_model = RecordListModel(
            [
                "itemId",
                "path",
                "filename",
                "ext",
                "sizeDisplay",
                "chunkCount",
                "status",
                "errorMessage",
                "indexedAt",
            ],
            self,
        )
        self._rag_matches_model = RecordListModel(
            [
                "chunkId",
                "docId",
                "filename",
                "path",
                "sectionLabel",
                "pageLabel",
                "text",
                "score",
                "citation",
            ],
            self,
        )
        self._telemetry_disks_model = RecordListModel(
            ["mount", "usedGb", "totalGb", "percent"], self
        )
        self._logs_model = RecordListModel(["line"], self)

        # Queued connections guaranteeing all Qt mutations happen on main thread
        queued = QtCore.Qt.ConnectionType.QueuedConnection
        self._sigStateEvent.connect(self._on_main_state_event, queued)
        self._sigAudioLevelEvent.connect(self._on_main_audio_level, queued)
        self._sigTranscriptEvent.connect(self._on_main_transcript, queued)
        self._sigConfirmRequired.connect(self._on_main_confirm_required, queued)
        self._sigConfirmResolved.connect(self._on_main_confirm_resolved, queued)
        self._sigToolActivity.connect(self._on_main_tool_activity, queued)
        self._sigAlertEvent.connect(self._on_main_alert, queued)
        self._sigVisionEvent.connect(self._on_main_vision_event, queued)
        self._sigDomainRefresh.connect(self._on_main_domain_refresh, queued)
        self._sigAsyncCallback.connect(self._on_main_async_callback, queued)

    # ------------------------------------------------------------------
    # Attachment & Shutdown Lifecycle
    # ------------------------------------------------------------------

    def attach(
        self,
        manager: SessionManager,
        event_bus: EventBus,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        """Bind an active SessionManager + EventBus + daemon asyncio loop."""
        self.detach()
        self._manager = manager
        self._bus = event_bus
        self._loop = loop
        self._closing = False

        self._state_name = manager.state.value
        self._is_offline = bool(manager.is_offline)
        self._muted = bool(manager.muted)
        self._vision_enabled = bool(manager.vision_controller.enabled)
        self._private_mode = bool(manager.memory_manager.incognito)
        self._vision_target = str(manager.vision_controller.target)
        self._state_label, self._state_explanation = friendly_state_summary(
            self._state_name, is_offline=self._is_offline
        )

        self._subs = [
            event_bus.subscribe(AssistantStateChangedEvent, self._bus_state),
            event_bus.subscribe(AudioLevelEvent, self._bus_audio),
            event_bus.subscribe(TranscriptEvent, self._bus_transcript),
            event_bus.subscribe(ConfirmationRequiredEvent, self._bus_confirm_req),
            event_bus.subscribe(ConfirmationResponseEvent, self._bus_confirm_res),
            event_bus.subscribe(ToolCallRequestedEvent, self._bus_tool_req),
            event_bus.subscribe(ToolResultEvent, self._bus_tool_res),
            event_bus.subscribe(SystemAlertEvent, self._bus_alert),
            event_bus.subscribe(ReminderTriggeredEvent, self._bus_reminder),
            event_bus.subscribe(ScreenVisionStatusEvent, self._bus_vision),
            event_bus.subscribe(
                PluginsUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("plugins")
            ),
            event_bus.subscribe(MCPUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("mcp")),
            event_bus.subscribe(
                ConnectorsUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("connectors")
            ),
            event_bus.subscribe(
                WorkflowUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("workflows")
            ),
            event_bus.subscribe(
                WorkflowTriggeredEvent, lambda _e: self._sigDomainRefresh.emit("workflows")
            ),
            event_bus.subscribe(
                MemoryUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("memory")
            ),
            event_bus.subscribe(RagUpdatedEvent, lambda _e: self._sigDomainRefresh.emit("rag")),
        ]

        self.stateChanged.emit()
        self.mutedChanged.emit()
        self.visionChanged.emit()
        self.incognitoChanged.emit()
        self.settingsChanged.emit()
        self._telemetry_timer.start()

    def detach(self) -> None:
        self._closing = True
        self._telemetry_timer.stop()
        for sub in self._subs:
            sub.unsubscribe()
        self._subs.clear()
        for fut in list(self._pending_futures):
            if hasattr(fut, "cancel"):
                fut.cancel()
        self._pending_futures.clear()

    def set_main_window(self, window: QtCore.QObject | None) -> None:
        self._main_window = window

    def initial_hydrate(self) -> None:
        """Populate initial real data cleanly across all tabs without dummy values."""
        self.refreshAudioDevices()
        self.refreshPcState()
        self.refreshWorkspaceStatus()
        self.refreshExtensions()
        self.refreshSecurityAndMemory()
        self.refreshSchedulesAndHealth()

    # ------------------------------------------------------------------
    # EventBus callbacks (called on daemon asyncio thread)
    # ------------------------------------------------------------------

    def _bus_state(self, event: AssistantStateChangedEvent) -> None:
        self._sigStateEvent.emit(str(event.current.value))

    def _bus_audio(self, event: AudioLevelEvent) -> None:
        self._sigAudioLevelEvent.emit(float(event.rms), str(event.direction))

    def _bus_transcript(self, event: TranscriptEvent) -> None:
        self._sigTranscriptEvent.emit(
            str(event.speaker),
            str(event.text),
            str(event.language or "en"),
            bool(event.is_final),
        )

    def _bus_confirm_req(self, event: ConfirmationRequiredEvent) -> None:
        args_json = json.dumps(event.arguments or {}, indent=2, ensure_ascii=False)
        self._sigConfirmRequired.emit(
            str(event.request_id),
            str(event.tool_name),
            str(event.risk_tier),
            str(event.summary),
            args_json,
            int(event.step),
            int(event.total_steps),
            str(event.warning_message or ""),
        )

    def _bus_confirm_res(self, event: ConfirmationResponseEvent) -> None:
        self._sigConfirmResolved.emit(str(event.request_id))

    def _bus_tool_req(self, event: ToolCallRequestedEvent) -> None:
        self._sigToolActivity.emit("requested", str(event.tool_name), True, str(event.risk_tier))

    def _bus_tool_res(self, event: ToolResultEvent) -> None:
        self._sigToolActivity.emit(
            "result", str(event.tool_name), bool(event.success), str(event.summary)
        )

    def _bus_alert(self, event: SystemAlertEvent) -> None:
        self._sigAlertEvent.emit(str(event.level), "", str(event.message))

    def _bus_reminder(self, event: ReminderTriggeredEvent) -> None:
        self._sigAlertEvent.emit("info", f"{event.kind.title()} Due", event.title)
        self._sigDomainRefresh.emit("productivity")

    def _bus_vision(self, event: ScreenVisionStatusEvent) -> None:
        self._sigVisionEvent.emit(bool(event.enabled), str(event.target))

    # ------------------------------------------------------------------
    # Qt Main-Thread Handlers
    # ------------------------------------------------------------------

    @QtCore.Slot(str)
    def _on_main_state_event(self, new_state: str) -> None:
        self._state_name = new_state.upper()
        if self._manager is not None:
            self._is_offline = bool(self._manager.is_offline)
            self._ttfa_ms = int(getattr(self._manager, "last_ttfa_ms", 0) or 0)
        self._state_label, self._state_explanation = friendly_state_summary(
            self._state_name, is_offline=self._is_offline
        )
        self.stateChanged.emit()
        self.schedulesHealthChanged.emit()

    @QtCore.Slot(float, str)
    def _on_main_audio_level(self, rms: float, direction: str) -> None:
        norm = round(max(0.0, min(1.0, rms * 3.5)), 3)
        if direction == "input":
            self._mic_level = norm
        else:
            self._speaker_level = norm
        self._audio_spectrum = [*self._audio_spectrum[1:], norm]
        self.audioLevelChanged.emit()

    @QtCore.Slot(str, str, str, bool)
    def _on_main_transcript(self, speaker: str, text: str, language: str, is_final: bool) -> None:
        self._transcript_model.add_transcript(
            speaker=speaker, text=text, language=language, is_final=is_final
        )

    @QtCore.Slot(str, str, str, str, str, int, int, str)
    def _on_main_confirm_required(
        self,
        request_id: str,
        tool_name: str,
        risk_tier: str,
        summary: str,
        args_json: str,
        step: int,
        total_steps: int,
        warning_message: str,
    ) -> None:
        if not any(p["requestId"] == request_id for p in self._pending_prompts):
            self._pending_prompts.append(
                {
                    "requestId": request_id,
                    "toolName": tool_name,
                    "riskTier": risk_tier,
                    "summary": summary,
                    "argsText": args_json,
                    "step": step,
                    "totalSteps": total_steps,
                    "warning": warning_message,
                }
            )
            self.confirmationChanged.emit()

    @QtCore.Slot(str)
    def _on_main_confirm_resolved(self, request_id: str) -> None:
        before = len(self._pending_prompts)
        self._pending_prompts = [p for p in self._pending_prompts if p["requestId"] != request_id]
        if len(self._pending_prompts) != before:
            self.confirmationChanged.emit()

    @QtCore.Slot(str, str, bool, str)
    def _on_main_tool_activity(
        self, kind: str, tool_name: str, success: bool, summary: str
    ) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        rows = list(self._activity_model.items())
        if kind == "result":
            rows.insert(
                0,
                {
                    "timestamp": ts,
                    "tool": tool_name,
                    "status": "OK" if success else "Blocked/Failed",
                    "summary": summary[:160],
                },
            )
            self._activity_model.set_items(rows[:40])
            self._refresh_audit_only()

    @QtCore.Slot(str, str, str)
    def _on_main_alert(self, level: str, title: str, message: str) -> None:
        kind = "error" if level == "error" else ("warn" if level == "warning" else "info")
        self._set_banner(f"{title}: {message}" if title else message, kind)
        if level in {"warning", "error"}:
            self._transcript_model.add_system_note(speaker="system", text=f"{title}: {message}")

    @QtCore.Slot(bool, str)
    def _on_main_vision_event(self, enabled: bool, target: str) -> None:
        self._vision_enabled = bool(enabled)
        self._vision_target = target
        self.visionChanged.emit()

    @QtCore.Slot(str)
    def _on_main_domain_refresh(self, domain: str) -> None:
        if domain in {"plugins", "mcp", "connectors"}:
            self.refreshExtensions()
            if domain == "connectors":
                self.refreshWorkspaceStatus()
        elif domain == "workflows":
            self.refreshSchedulesAndHealth()
        elif domain == "memory":
            self._refresh_memory_only()
        elif domain == "rag":
            self._refresh_rag_only()
        elif domain == "productivity":
            self.loadProductivity()

    @QtCore.Slot(object)
    def _on_main_async_callback(self, fn: Callable[[], None]) -> None:
        fn()

    # ------------------------------------------------------------------
    # Internal Helpers (Async Dispatch + Banners)
    # ------------------------------------------------------------------

    def _set_banner(self, text: str, kind: str = "info") -> None:
        clean = text.strip()
        self._status_banner_text = clean
        self._status_banner_kind = kind
        self.bannerChanged.emit()
        if clean:
            self.toastAdded.emit(clean, kind)

    @QtCore.Slot()
    def _on_telemetry_tick(self) -> None:
        if not self._closing and self._window_visible and self._manager is not None:
            self.refreshTelemetryOnly()

    def _inc_busy(self) -> None:
        self._busy_count += 1
        if self._busy_count == 1:
            self.busyChanged.emit()

    def _dec_busy(self) -> None:
        self._busy_count = max(0, self._busy_count - 1)
        if self._busy_count == 0:
            self.busyChanged.emit()

    def _run_bg(
        self,
        coro_fn: Callable[[SessionManager], Coroutine[Any, Any, Any]],
        *,
        on_success: Callable[[Any], None] | None = None,
        error_prefix: str = "Action failed",
        track_busy: bool = True,
    ) -> None:
        """Schedule coroutine safely on SessionManager's loop with tracked future ref."""
        if self._closing:
            return
        mgr = self._manager
        loop = self._loop
        if mgr is None or loop is None or loop.is_closed():
            self._set_banner("Assistant backend is not connected.", "warn")
            return
        if track_busy:
            self._inc_busy()

        try:
            future = asyncio.run_coroutine_threadsafe(coro_fn(mgr), loop)
        except Exception as exc:
            if track_busy:
                self._dec_busy()
            self._set_banner(f"{error_prefix}: {exc}", "error")
            return

        self._pending_futures.add(future)

        def _done(f: Any) -> None:
            def _apply() -> None:
                self._pending_futures.discard(f)
                if track_busy:
                    self._dec_busy()
                if f.cancelled():
                    return
                exc = f.exception()
                if exc is not None:
                    logger.warning("native_bridge_async_error", error=str(exc))
                    self._set_banner(f"{error_prefix}: {exc}", "error")
                    return
                if on_success is not None:
                    try:
                        on_success(f.result())
                    except Exception as cb_exc:
                        logger.warning("native_bridge_callback_error", error=str(cb_exc))
                        self._set_banner(f"{error_prefix}: {cb_exc}", "error")

            if not self._closing:
                self._sigAsyncCallback.emit(_apply)

        future.add_done_callback(_done)

    async def _run_tool_on_loop(
        self,
        mgr: SessionManager,
        tool_name: str,
        args: dict[str, Any] | None = None,
        *,
        enforce_tier3: bool = False,
    ) -> dict[str, Any]:
        call = ToolCallPayload(
            call_id=f"native-{datetime.now().strftime('%H%M%S%f')}",
            name=tool_name,
            args=dict(args or {}),
            enforce_tier3=enforce_tier3,
        )
        results = await mgr.tool_executor.execute_batch([call])
        if not results:
            return {"success": False, "error": f"No response from '{tool_name}'."}
        return dict(results[0].response or {})

    # ------------------------------------------------------------------
    # Qt Properties — Shell, Theme, Tray, State & Confirmation
    # ------------------------------------------------------------------

    @QtCore.Property(bool, notify=themeChanged)
    def isDark(self) -> bool:
        return self._is_dark

    @QtCore.Property(int, notify=activeTabChanged)
    def activeTab(self) -> int:
        return self._active_tab

    @QtCore.Property(bool, notify=conversationOpenChanged)
    def conversationOpen(self) -> bool:
        return self._conversation_open

    @QtCore.Property(str, notify=stateChanged)
    def stateName(self) -> str:
        return self._state_name

    @QtCore.Property(str, notify=stateChanged)
    def stateLabel(self) -> str:
        return self._state_label

    @QtCore.Property(str, notify=stateChanged)
    def stateExplanation(self) -> str:
        return self._state_explanation

    @QtCore.Property(bool, notify=stateChanged)
    def isListening(self) -> bool:
        return self._state_name in {"LISTENING", "WARM_STANDBY", "THINKING_SPEAKING"}

    @QtCore.Property(bool, notify=stateChanged)
    def isSleeping(self) -> bool:
        return self._state_name == "SLEEPING"

    @QtCore.Property(bool, notify=stateChanged)
    def isOffline(self) -> bool:
        return self._is_offline

    @QtCore.Property(float, notify=audioLevelChanged)
    def micLevel(self) -> float:
        return self._mic_level

    @QtCore.Property(float, notify=audioLevelChanged)
    def speakerLevel(self) -> float:
        return self._speaker_level

    @QtCore.Property("QVariantList", notify=audioLevelChanged)
    def audioSpectrum(self) -> list[float]:
        return list(self._audio_spectrum)

    @QtCore.Property(bool, notify=windowVisibleChanged)
    def windowVisible(self) -> bool:
        return self._window_visible

    @QtCore.Property(bool, notify=mutedChanged)
    def muted(self) -> bool:
        return self._muted

    @QtCore.Property(bool, notify=visionChanged)
    def visionEnabled(self) -> bool:
        return self._vision_enabled

    @QtCore.Property(bool, notify=incognitoChanged)
    def privateMode(self) -> bool:
        return self._private_mode

    @QtCore.Property(bool, notify=busyChanged)
    def actionBusy(self) -> bool:
        return self._busy_count > 0

    @QtCore.Property(str, notify=bannerChanged)
    def statusBannerText(self) -> str:
        return self._status_banner_text

    @QtCore.Property(str, notify=bannerChanged)
    def statusBannerKind(self) -> str:
        return self._status_banner_kind

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingCount(self) -> int:
        return len(self._pending_prompts)

    @QtCore.Property(bool, notify=confirmationChanged)
    def hasPendingConfirmation(self) -> bool:
        return len(self._pending_prompts) > 0

    def _current_confirm(self) -> dict[str, Any]:
        return self._pending_prompts[0] if self._pending_prompts else {}

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingCallId(self) -> str:
        return str(self._current_confirm().get("requestId", ""))

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingToolName(self) -> str:
        return str(self._current_confirm().get("toolName", ""))

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingRiskTier(self) -> str:
        return str(self._current_confirm().get("riskTier", "confirm"))

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingRiskLabel(self) -> str:
        tier = self.pendingRiskTier
        return "High Impact Action" if tier == "restricted" else "Confirmation Needed"

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingSummary(self) -> str:
        return str(self._current_confirm().get("summary", ""))

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingArgsText(self) -> str:
        return str(self._current_confirm().get("argsText", ""))

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingStep(self) -> int:
        return int(self._current_confirm().get("step", 1))

    @QtCore.Property(int, notify=confirmationChanged)
    def pendingTotalSteps(self) -> int:
        return int(self._current_confirm().get("totalSteps", 1))

    @QtCore.Property(str, notify=confirmationChanged)
    def pendingWarning(self) -> str:
        return str(self._current_confirm().get("warning", ""))

    # ------------------------------------------------------------------
    # Qt Properties — Tab 1 (Audio & Voice)
    # ------------------------------------------------------------------

    @QtCore.Property(str, notify=settingsChanged)
    def hotkeyText(self) -> str:
        return self._settings.gui.hotkey

    @QtCore.Property(str, notify=settingsChanged)
    def inputDeviceName(self) -> str:
        return self._input_device_name

    @QtCore.Property(str, notify=settingsChanged)
    def outputDeviceName(self) -> str:
        return self._output_device_name

    @QtCore.Property(str, notify=settingsChanged)
    def languageMode(self) -> str:
        return str(self._settings.brain.language_mode)

    @QtCore.Property(str, notify=settingsChanged)
    def personaRegister(self) -> str:
        return str(self._settings.brain.persona_register)

    @QtCore.Property(str, notify=settingsChanged)
    def voiceName(self) -> str:
        return str(self._settings.brain.voice_name or "ta-in-techagent-2")

    @QtCore.Property(str, notify=settingsChanged)
    def thinkingLevel(self) -> str:
        return str(self._settings.brain.thinking_level)

    @QtCore.Property(str, notify=settingsChanged)
    def echoGuardMode(self) -> str:
        return str(self._settings.audio.echo_guard_mode)

    @QtCore.Property(float, notify=settingsChanged)
    def vadThreshold(self) -> float:
        return float(self._settings.audio.vad_threshold)

    @QtCore.Property(int, notify=settingsChanged)
    def vadSilenceMs(self) -> int:
        return int(self._settings.audio.vad_silence_ms)

    @QtCore.Property(float, notify=settingsChanged)
    def wakeThreshold(self) -> float:
        return float(self._settings.lifecycle.wake_word_threshold)

    @QtCore.Property(int, notify=settingsChanged)
    def warmStandbySeconds(self) -> int:
        return int(self._settings.lifecycle.warm_standby_idle_seconds)

    @QtCore.Property(bool, notify=settingsChanged)
    def startSleeping(self) -> bool:
        return bool(self._settings.lifecycle.start_sleeping)

    @QtCore.Property(bool, notify=settingsChanged)
    def googleSearchEnabled(self) -> bool:
        return bool(self._settings.brain.enable_google_search)

    @QtCore.Property(bool, notify=settingsChanged)
    def windowsToastsEnabled(self) -> bool:
        return bool(self._settings.tools.enable_windows_toasts)

    @QtCore.Property(str, notify=settingsChanged)
    def defaultLocation(self) -> str:
        return str(self._settings.tools.default_location or "")

    @QtCore.Property(str, notify=voiceStatusChanged)
    def voiceFetchStatus(self) -> str:
        return self._voice_fetch_status

    # ------------------------------------------------------------------
    # Qt Properties — Tab 2 (PC & Browser)
    # ------------------------------------------------------------------

    @QtCore.Property(int, notify=pcChanged)
    def systemVolume(self) -> int:
        return self._system_volume

    @QtCore.Property(bool, notify=pcChanged)
    def systemMuted(self) -> bool:
        return self._system_muted

    @QtCore.Property(int, notify=pcChanged)
    def screenBrightness(self) -> int:
        return self._screen_brightness

    @QtCore.Property(str, notify=pcChanged)
    def mediaTitle(self) -> str:
        return self._media_title

    @QtCore.Property(str, notify=pcChanged)
    def mediaArtist(self) -> str:
        return self._media_artist

    @QtCore.Property(str, notify=pcChanged)
    def mediaStatus(self) -> str:
        return self._media_status

    @QtCore.Property(str, notify=pcChanged)
    def mediaApp(self) -> str:
        return self._media_app

    @QtCore.Property(str, notify=visionChanged)
    def visionTarget(self) -> str:
        return self._vision_target

    @QtCore.Property(int, notify=visionChanged)
    def visionFramesSent(self) -> int:
        return self._vision_frames_sent

    @QtCore.Property(str, notify=visionChanged)
    def visionPreviewUrl(self) -> str:
        return self._vision_preview_url

    @QtCore.Property(str, notify=visionChanged)
    def visionBlockedReason(self) -> str:
        return self._vision_blocked_reason

    @QtCore.Property(str, notify=filesChanged)
    def currentFolder(self) -> str:
        return self._current_folder

    @QtCore.Property(str, notify=filesChanged)
    def selectedFilePath(self) -> str:
        return self._selected_file_path

    @QtCore.Property(str, notify=filesChanged)
    def selectedFileName(self) -> str:
        return self._selected_file_name

    @QtCore.Property(str, notify=filesChanged)
    def selectedFileContent(self) -> str:
        return self._selected_file_content

    @QtCore.Property(str, notify=filesChanged)
    def selectedFileMeta(self) -> str:
        return self._selected_file_meta

    @QtCore.Property(str, notify=filesChanged)
    def clipboardText(self) -> str:
        return self._clipboard_text

    @QtCore.Property(str, notify=browserChanged)
    def browserStatusText(self) -> str:
        return self._browser_status_text

    # ------------------------------------------------------------------
    # Qt Properties — Tab 3 (Workspace)
    # ------------------------------------------------------------------

    @QtCore.Property(bool, notify=workspaceChanged)
    def googleOAuthConnected(self) -> bool:
        return self._google_oauth_connected

    @QtCore.Property(bool, notify=workspaceChanged)
    def googleAppPasswordConfigured(self) -> bool:
        return self._google_app_pw_configured

    @QtCore.Property(bool, notify=workspaceChanged)
    def googleClientIdConfigured(self) -> bool:
        return self._google_client_id_configured

    @QtCore.Property(bool, notify=workspaceChanged)
    def workspaceConnected(self) -> bool:
        return self._google_oauth_connected or self._google_app_pw_configured

    @QtCore.Property(str, notify=workspaceChanged)
    def gmailAddress(self) -> str:
        return self._gmail_address

    @QtCore.Property(str, notify=workspaceChanged)
    def workspaceAuthMethod(self) -> str:
        return self._workspace_auth_method

    @QtCore.Property(bool, notify=workspaceChanged)
    def workspaceCanWrite(self) -> bool:
        return self._workspace_can_write

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailId(self) -> str:
        return self._selected_email_id

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailSubject(self) -> str:
        return self._selected_email_subject

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailFrom(self) -> str:
        return self._selected_email_from

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailTo(self) -> str:
        return self._selected_email_to

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailDate(self) -> str:
        return self._selected_email_date

    @QtCore.Property(str, notify=workspaceChanged)
    def selectedEmailBody(self) -> str:
        return self._selected_email_body

    @QtCore.Property(bool, notify=workspaceChanged)
    def selectedEmailUnread(self) -> bool:
        return self._selected_email_unread

    @QtCore.Property(bool, notify=workspaceChanged)
    def selectedEmailStarred(self) -> bool:
        return self._selected_email_starred

    @QtCore.Property(str, notify=workspaceChanged)
    def workspaceSummaryText(self) -> str:
        return self._workspace_summary_text

    # ------------------------------------------------------------------
    # Qt Properties — Tab 4, Tab 5, Tab 6
    # ------------------------------------------------------------------

    @QtCore.Property(str, notify=extensionsChanged)
    def lastToolResultTitle(self) -> str:
        return self._last_tool_result_title

    @QtCore.Property(str, notify=extensionsChanged)
    def lastToolResultJson(self) -> str:
        return self._last_tool_result_json

    @QtCore.Property(str, notify=securityMemoryChanged)
    def safetyPreset(self) -> str:
        return self._safety_preset

    @QtCore.Property(str, notify=securityMemoryChanged)
    def defaultMcpTier(self) -> str:
        return str(self._settings.security.default_external_mcp_tier)

    @QtCore.Property(int, notify=securityMemoryChanged)
    def confirmationTimeout(self) -> int:
        return int(self._settings.security.confirmation_timeout_seconds)

    @QtCore.Property(bool, notify=securityMemoryChanged)
    def requireVisionOptIn(self) -> bool:
        return bool(self._settings.security.screen_vision_opt_in_required)

    @QtCore.Property(bool, notify=securityMemoryChanged)
    def autostartEnabled(self) -> bool:
        return self._autostart_enabled

    @QtCore.Property(bool, notify=securityMemoryChanged)
    def onboardingCompleted(self) -> bool:
        return bool(self._settings.onboarding.completed)

    @QtCore.Property(str, notify=securityMemoryChanged)
    def memoryCountSummary(self) -> str:
        return self._memory_count_summary

    @QtCore.Property(str, notify=securityMemoryChanged)
    def auditSummaryText(self) -> str:
        return self._audit_summary_text

    @QtCore.Property(float, notify=schedulesHealthChanged)
    def cpuPercent(self) -> float:
        return self._cpu_percent

    @QtCore.Property(float, notify=schedulesHealthChanged)
    def ramPercent(self) -> float:
        return self._ram_percent

    @QtCore.Property(float, notify=schedulesHealthChanged)
    def ramUsedGb(self) -> float:
        return self._ram_used_gb

    @QtCore.Property(float, notify=schedulesHealthChanged)
    def ramTotalGb(self) -> float:
        return self._ram_total_gb

    @QtCore.Property(int, notify=schedulesHealthChanged)
    def batteryPercent(self) -> int:
        return self._battery_percent

    @QtCore.Property(bool, notify=schedulesHealthChanged)
    def batteryPlugged(self) -> bool:
        return self._battery_plugged

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def uptimeText(self) -> str:
        return self._uptime_text

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def osSummary(self) -> str:
        return self._os_summary

    @QtCore.Property(bool, notify=schedulesHealthChanged)
    def ollamaReachable(self) -> bool:
        return self._ollama_reachable

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def ollamaModel(self) -> str:
        return self._ollama_model

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def geminiKeyStatus(self) -> str:
        return self._gemini_key_status

    @QtCore.Property(int, notify=schedulesHealthChanged)
    def ttfaMs(self) -> int:
        return self._ttfa_ms

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def ragStatsText(self) -> str:
        return self._rag_stats_text

    @QtCore.Property(bool, notify=schedulesHealthChanged)
    def ragAutoInject(self) -> bool:
        return bool(self._settings.rag.auto_inject_context)

    @QtCore.Property(str, notify=schedulesHealthChanged)
    def envCheckSummary(self) -> str:
        return self._env_check_summary

    # ------------------------------------------------------------------
    # Qt Properties — Models
    # ------------------------------------------------------------------

    @QtCore.Property(QtCore.QObject, constant=True)
    def transcriptModel(self) -> QtCore.QObject:
        return self._transcript_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def activityModel(self) -> QtCore.QObject:
        return self._activity_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def audioInputsModel(self) -> QtCore.QObject:
        return self._audio_inputs_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def audioOutputsModel(self) -> QtCore.QObject:
        return self._audio_outputs_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def voicesModel(self) -> QtCore.QObject:
        return self._voices_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def windowsModel(self) -> QtCore.QObject:
        return self._windows_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def appsModel(self) -> QtCore.QObject:
        return self._apps_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def browserTabsModel(self) -> QtCore.QObject:
        return self._browser_tabs_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def filesModel(self) -> QtCore.QObject:
        return self._files_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def gmailMessagesModel(self) -> QtCore.QObject:
        return self._gmail_messages_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def gmailAttachmentsModel(self) -> QtCore.QObject:
        return self._gmail_attachments_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def gmailDraftsModel(self) -> QtCore.QObject:
        return self._gmail_drafts_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def calendarEventsModel(self) -> QtCore.QObject:
        return self._calendar_events_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def driveFilesModel(self) -> QtCore.QObject:
        return self._drive_files_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def contactsModel(self) -> QtCore.QObject:
        return self._contacts_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def alertsModel(self) -> QtCore.QObject:
        return self._alerts_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def notesModel(self) -> QtCore.QObject:
        return self._notes_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def galleryModel(self) -> QtCore.QObject:
        return self._gallery_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def pluginsModel(self) -> QtCore.QObject:
        return self._plugins_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def mcpServersModel(self) -> QtCore.QObject:
        return self._mcp_servers_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def restConnectorsModel(self) -> QtCore.QObject:
        return self._rest_connectors_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def toolsModel(self) -> QtCore.QObject:
        return self._tools_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def memoryFactsModel(self) -> QtCore.QObject:
        return self._memory_facts_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def memoryHistoryModel(self) -> QtCore.QObject:
        return self._memory_history_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def memorySearchModel(self) -> QtCore.QObject:
        return self._memory_search_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def auditModel(self) -> QtCore.QObject:
        return self._audit_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def allowedRootsModel(self) -> QtCore.QObject:
        return self._allowed_roots_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def blockedPathsModel(self) -> QtCore.QObject:
        return self._blocked_paths_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def blockedShellModel(self) -> QtCore.QObject:
        return self._blocked_shell_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def secretsModel(self) -> QtCore.QObject:
        return self._secrets_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def onboardingChecksModel(self) -> QtCore.QObject:
        return self._onboarding_checks_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def workflowsModel(self) -> QtCore.QObject:
        return self._workflows_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def workflowTemplatesModel(self) -> QtCore.QObject:
        return self._workflow_templates_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def workflowRunsModel(self) -> QtCore.QObject:
        return self._workflow_runs_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def ragDocsModel(self) -> QtCore.QObject:
        return self._rag_docs_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def ragMatchesModel(self) -> QtCore.QObject:
        return self._rag_matches_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def telemetryDisksModel(self) -> QtCore.QObject:
        return self._telemetry_disks_model

    @QtCore.Property(QtCore.QObject, constant=True)
    def logsModel(self) -> QtCore.QObject:
        return self._logs_model

    # ------------------------------------------------------------------
    # Global Shell, Window, Tray & Session Actions
    # ------------------------------------------------------------------

    @QtCore.Slot()
    def toggleDarkMode(self) -> None:
        self.setDarkMode(not self._is_dark)

    @QtCore.Slot(bool)
    def setDarkMode(self, dark: bool) -> None:
        val = bool(dark)
        if self._is_dark == val:
            return
        self._is_dark = val
        self._settings.gui.native_dark = val
        save_user_settings(self._settings)
        self.themeChanged.emit()

    @QtCore.Slot(int)
    def setActiveTab(self, tab_index: int) -> None:
        idx = max(0, min(6, int(tab_index)))
        if self._active_tab != idx:
            self._active_tab = idx
            self.activeTabChanged.emit()

    @QtCore.Slot(bool)
    def setConversationOpen(self, opened: bool) -> None:
        val = bool(opened)
        if self._conversation_open != val:
            self._conversation_open = val
            self.conversationOpenChanged.emit()

    @QtCore.Slot()
    def toggleConversationPanel(self) -> None:
        self.setConversationOpen(not self._conversation_open)

    @QtCore.Slot()
    def clearBanner(self) -> None:
        self._set_banner("", "info")

    @QtCore.Slot()
    def toggleWindowVisibility(self) -> None:
        self.toggleRequested.emit()

    @QtCore.Slot(bool)
    def notifyWindowVisible(self, visible: bool) -> None:
        val = bool(visible)
        if self._window_visible != val:
            self._window_visible = val
            self.windowVisibleChanged.emit()

    @QtCore.Slot()
    def requestQuit(self) -> None:
        self.quitRequested.emit()

    @QtCore.Slot()
    def toggleSleepWake(self) -> None:
        async def _op(mgr: SessionManager) -> None:
            if mgr.state.value == "SLEEPING":
                await mgr.wake_up(reason="native_app")
            else:
                await mgr.go_to_sleep(reason="native_app")

        self._run_bg(_op, error_prefix="Could not switch assistant state")

    @QtCore.Slot()
    def toggleMute(self) -> None:
        if self._manager is None:
            self._muted = not self._muted
            self.mutedChanged.emit()
            return
        new_val = not bool(self._manager.muted)
        self._manager.muted = new_val
        self._muted = new_val
        self.mutedChanged.emit()
        self._set_banner("Microphone muted cleanly." if new_val else "Microphone unmuted.", "info")

    @QtCore.Slot(bool)
    def togglePrivateMode(self, enabled: bool) -> None:
        val = bool(enabled)

        async def _op(mgr: SessionManager) -> bool:
            return await mgr.memory_manager.set_incognito(val)

        def _ok(res: bool) -> None:
            self._private_mode = bool(res)
            self.incognitoChanged.emit()
            self._set_banner(
                "Private mode enabled (conversations won't save)."
                if self._private_mode
                else "Private mode turned off.",
                "info",
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Private mode toggle failed")

    @QtCore.Slot()
    def toggleVision(self) -> None:
        async def _op(mgr: SessionManager) -> tuple[bool, str]:
            vc = mgr.vision_controller
            if vc.enabled:
                await vc.disable(reason="native_app")
                return False, str(vc.target)
            target = self._vision_target or "primary"
            res = await self._run_tool_on_loop(
                mgr, "set_screen_vision", {"enabled": True, "target": target}
            )
            return bool(res.get("enabled", vc.enabled)), str(res.get("target", target))

        def _ok(out: tuple[bool, str]) -> None:
            self._vision_enabled, self._vision_target = out
            self.visionChanged.emit()

        self._run_bg(_op, on_success=_ok, error_prefix="Screen sharing toggle failed")

    @QtCore.Slot()
    def toggleOfflineMode(self) -> None:
        async def _op(mgr: SessionManager) -> bool:
            if mgr.is_offline:
                ok = await mgr.switch_to_online_mode(reason="native_app")
                return not ok
            await mgr.enter_offline_mode(reason="native_app", pinned=True)
            return True

        def _ok(is_off: bool) -> None:
            self._is_offline = bool(is_off)
            self.stateChanged.emit()
            self._set_banner(
                "Switched to offline local model (Ollama)."
                if self._is_offline
                else "Connected to cloud Gemini Live.",
                "info",
            )

        self._run_bg(_op, on_success=_ok, error_prefix="Offline switch failed")

    @QtCore.Slot(str)
    def sendText(self, text: str) -> None:
        msg = text.strip()
        if not msg:
            return
        self.setConversationOpen(True)

        async def _op(mgr: SessionManager) -> None:
            await mgr.send_text(msg)

        self._run_bg(_op, error_prefix="Send message failed")

    @QtCore.Slot()
    def stopSpeaking(self) -> None:
        async def _op(mgr: SessionManager) -> None:
            await mgr.stop_speaking()

        self._run_bg(_op, error_prefix="Stop playback failed", track_busy=False)

    @QtCore.Slot()
    def clearTranscript(self) -> None:
        self._transcript_model.clear_all()

    @QtCore.Slot(str, bool)
    def resolveConfirmation(self, request_id: str, approved: bool) -> None:
        rid = request_id.strip() or self.pendingCallId
        if not rid:
            return

        async def _op(mgr: SessionManager) -> bool:
            return await mgr.confirmation_broker.resolve(bool(approved), "gui", request_id=rid)

        def _ok(resolved: bool) -> None:
            if resolved:
                self._on_main_confirm_resolved(rid)

        self._run_bg(_op, on_success=_ok, error_prefix="Confirmation resolution failed")


    # ------------------------------------------------------------------
    # Global Ctrl+K Command Palette Search & Execution
    # ------------------------------------------------------------------

    @QtCore.Slot(str, result="QVariantList")
    def searchCommandPalette(self, query: str) -> list[dict[str, Any]]:
        """Return matching navigation tabs, quick actions, and live JARVIS tools."""
        needle = query.strip().lower()
        items: list[dict[str, Any]] = [
            {
                "itemId": "tab:0",
                "category": "Navigate",
                "title": "Home & Command",
                "subtitle": "Live voice waveform, inline chat, system pulse & recent activity",
                "icon": "home",
                "shortcut": "Ctrl+1",
                "actionType": "tab",
                "payload": "0",
            },
            {
                "itemId": "tab:1",
                "category": "Navigate",
                "title": "Audio & Voice",
                "subtitle": "Microphones, speakers, listening environment, voices & tuning",
                "icon": "mic",
                "shortcut": "Ctrl+2",
                "actionType": "tab",
                "payload": "1",
            },
            {
                "itemId": "tab:2",
                "category": "Navigate",
                "title": "PC & Browser",
                "subtitle": "Sound, brightness, screen share, apps, browser tabs & files",
                "icon": "monitor",
                "shortcut": "Ctrl+3",
                "actionType": "tab",
                "payload": "2",
            },
            {
                "itemId": "tab:3",
                "category": "Navigate",
                "title": "Workspace",
                "subtitle": "Gmail inbox, drafts, Calendar, Drive, Contacts & Notes",
                "icon": "mail",
                "shortcut": "Ctrl+4",
                "actionType": "tab",
                "payload": "3",
            },
            {
                "itemId": "tab:4",
                "category": "Navigate",
                "title": "Tools & Extensions",
                "subtitle": "App gallery, plugins, MCP servers, REST connectors & Tool Runner",
                "icon": "plug",
                "shortcut": "Ctrl+5",
                "actionType": "tab",
                "payload": "4",
            },
            {
                "itemId": "tab:5",
                "category": "Navigate",
                "title": "Security & Memory",
                "subtitle": "Safety comfort level, personal memory, DPAPI keys & audit history",
                "icon": "shield",
                "shortcut": "Ctrl+6",
                "actionType": "tab",
                "payload": "5",
            },
            {
                "itemId": "tab:6",
                "category": "Navigate",
                "title": "Schedules & Health",
                "subtitle": "Automated routines, RAG knowledge docs, telemetry & logs",
                "icon": "activity",
                "shortcut": "Ctrl+7",
                "actionType": "tab",
                "payload": "6",
            },
            {
                "itemId": "act:sleep_wake",
                "category": "Quick Action",
                "title": "Wake Up / Pause JARVIS",
                "subtitle": "Switch between active listening and low-power standby",
                "icon": "sparkles",
                "shortcut": "",
                "actionType": "action",
                "payload": "toggle_sleep_wake",
            },
            {
                "itemId": "act:mute",
                "category": "Quick Action",
                "title": "Mute / Unmute Microphone",
                "subtitle": "Toggle live microphone streaming immediately",
                "icon": "mic_off" if self._muted else "mic",
                "shortcut": "Ctrl+M",
                "actionType": "action",
                "payload": "toggle_mute",
            },
            {
                "itemId": "act:private",
                "category": "Quick Action",
                "title": "Toggle Private (Incognito) Mode",
                "subtitle": "Pause saving conversation turns to long-term memory",
                "icon": "eye",
                "shortcut": "",
                "actionType": "action",
                "payload": "toggle_private",
            },
            {
                "itemId": "act:offline",
                "category": "Quick Action",
                "title": "Switch Online / Offline AI Mode",
                "subtitle": "Toggle between Gemini Live cloud and local Ollama fallback",
                "icon": "globe",
                "shortcut": "",
                "actionType": "action",
                "payload": "toggle_offline",
            },
            {
                "itemId": "act:vision",
                "category": "Quick Action",
                "title": "Toggle Screen Sharing",
                "subtitle": "Start or stop Tier-3 opt-in screen capture",
                "icon": "monitor",
                "shortcut": "",
                "actionType": "action",
                "payload": "toggle_vision",
            },
            {
                "itemId": "act:theme",
                "category": "Quick Action",
                "title": "Switch Light / Dark Studio Theme",
                "subtitle": "Toggle between Light Porcelain and Dark Obsidian palettes",
                "icon": "sun" if self._is_dark else "moon",
                "shortcut": "Ctrl+Shift+D",
                "actionType": "action",
                "payload": "toggle_theme",
            },
            {
                "itemId": "act:chat",
                "category": "Quick Action",
                "title": "Toggle Conversation Drawer",
                "subtitle": "Open or close the slide-over conversation drawer",
                "icon": "chat",
                "shortcut": "Ctrl+/",
                "actionType": "action",
                "payload": "toggle_chat",
            },
            {
                "itemId": "act:refresh",
                "category": "Quick Action",
                "title": "Refresh All Control Panel Data",
                "subtitle": "Re-sync audio, PC telemetry, workspace, extensions, and health",
                "icon": "refresh",
                "shortcut": "",
                "actionType": "action",
                "payload": "refresh_all",
            },
            {
                "itemId": "act:diag",
                "category": "Quick Action",
                "title": "Run Environment Diagnostics",
                "subtitle": "Check Python, API key, ffmpeg, Ollama, and cache health",
                "icon": "activity",
                "shortcut": "",
                "actionType": "action",
                "payload": "run_diag",
            },
            {
                "itemId": "act:lock",
                "category": "Quick Action",
                "title": "Lock Windows Screen",
                "subtitle": "Immediately lock the Windows workstation (confirmation gated)",
                "icon": "lock",
                "shortcut": "",
                "actionType": "action",
                "payload": "lock_pc",
            },
            {
                "itemId": "act:panic",
                "category": "Quick Action",
                "title": "Privacy Emergency Stop",
                "subtitle": "Mute mic, stop screen sharing, and enable Private Mode",
                "icon": "shield",
                "shortcut": "",
                "actionType": "action",
                "payload": "panic_lockdown",
            },
        ]

        for row in self._tools_model.items():
            tname = str(row.get("name", ""))
            tdesc = str(row.get("description", ""))
            tier = str(row.get("effectiveTier", "safe"))
            items.append(
                {
                    "itemId": f"tool:{tname}",
                    "category": f"Tool ({tier})",
                    "title": tname,
                    "subtitle": tdesc,
                    "icon": "wrench",
                    "shortcut": "",
                    "actionType": "tool",
                    "payload": tname,
                }
            )

        if not needle:
            return items[:18]

        matched: list[dict[str, Any]] = []
        for entry in items:
            hay = f"{entry['title']} {entry['subtitle']} {entry['category']}".lower()
            if needle in hay:
                matched.append(entry)
        return matched[:20]

    @QtCore.Slot(str, str)
    def executeCommandPaletteItem(self, action_type: str, payload: str) -> None:
        """Execute a selected Command Palette entry cleanly."""
        if action_type == "tab":
            with contextlib.suppress(ValueError):
                self.setActiveTab(int(payload))
            return
        if action_type == "tool":
            self.setActiveTab(4)
            self.toolJumpRequested.emit(payload)
            return
        actions: dict[str, Callable[[], None]] = {
            "toggle_sleep_wake": self.toggleSleepWake,
            "toggle_mute": self.toggleMute,
            "toggle_private": lambda: self.togglePrivateMode(not self._private_mode),
            "toggle_offline": self.toggleOfflineMode,
            "toggle_vision": self.toggleVision,
            "toggle_theme": self.toggleDarkMode,
            "toggle_chat": self.toggleConversationPanel,
            "refresh_all": self.initial_hydrate,
            "run_diag": lambda: (self.setActiveTab(6), self.runEnvDiagnostics()),
            "lock_pc": lambda: self.triggerPowerAction("lock"),
            "panic_lockdown": self.runPanicPrivacyLockdown,
        }
        fn = actions.get(payload)
        if fn is not None:
            fn()
