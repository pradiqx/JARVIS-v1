"""Orchestrates wake/sleep lifecycle, VAD, EchoGuard, tools, security, and resumption."""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
import sys
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from google.genai import types

from jarvis.audio import (
    AudioCapture,
    AudioDeviceInfo,
    AudioPlayback,
    EchoGuard,
    SileroVADDetector,
    WakeWordDetector,
    generate_tone_pcm16,
)
from jarvis.brain.base import SessionEngine, ToolCallPayload, TurnMetrics
from jarvis.brain.offline_fallback import OfflineFallbackEngine
from jarvis.brain.prompts import build_system_instruction
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.connectors import ConnectorLifecycleManager
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import (
    AssistantState,
    AudioLevelEvent,
    ConfirmationRequiredEvent,
    InterruptPlaybackEvent,
    ReminderTriggeredEvent,
    SpeechEndEvent,
    SpeechStartEvent,
    SystemAlertEvent,
    TranscriptEvent,
    WakeWordDetectedEvent,
)
from jarvis.core.state_machine import AssistantStateMachine
from jarvis.mcp_client import MCPClientManager
from jarvis.memory.memory_manager import MemoryManager
from jarvis.plugins import PluginLifecycleManager
from jarvis.rag import RagWorkspaceManager
from jarvis.security import AuditLogger, ConfirmationBroker, SecurityPolicyEngine
from jarvis.tools import ToolExecutor, ToolRegistry
from jarvis.tools.builtin import (
    AlertRecord,
    BrowserSessionManager,
    EnterSleepModeTool,
    ProductivityStore,
    ScreenCaptureBackend,
    ScreenVisionController,
    register_default_tools,
)
from jarvis.workflows import WorkflowEngine

logger = get_logger("jarvis.brain.session_manager")
_UNSET = object()


def _default_windows_toast(title: str, message: str) -> None:
    """Best-effort non-blocking Windows desktop toast notification."""
    if sys.platform != "win32":
        return
    safe_title = title.replace("'", "''")
    safe_msg = message.replace("'", "''")
    ps_script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] > $null; "
        "$tpl = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02); "
        "$nodes = $tpl.GetElementsByTagName('text'); "
        f"$nodes.Item(0).AppendChild($tpl.CreateTextNode('{safe_title}')) > $null; "
        f"$nodes.Item(1).AppendChild($tpl.CreateTextNode('{safe_msg}')) > $null; "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($tpl); "
        "$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
        "'JARVIS'); "
        "$notifier.Show($toast);"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with contextlib.suppress(Exception):
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            check=False,
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
            creationflags=creationflags,
        )


def build_enter_sleep_tool() -> types.Tool:
    """Return a standalone Gemini Tool wrapping EnterSleepModeTool."""
    decl = EnterSleepModeTool(on_sleep_requested=lambda _r: None).to_gemini_declaration()
    return types.Tool(function_declarations=[decl])


def _is_network_or_auth_outage(exc: Exception) -> bool:
    if isinstance(exc, (OSError, TimeoutError, ConnectionError)):
        return True
    err_lower = str(exc).lower()
    markers = (
        "gemini_api_key is missing",
        "api key not valid",
        "network",
        "getaddrinfo",
        "name resolution",
        "dns",
        "unreachable",
        "connection refused",
        "connection reset",
        "timed out",
        "connect failed",
        "cannot connect",
        "clientconnectorerror",
    )
    return any(marker in err_lower for marker in markers)


async def _default_cloud_probe() -> bool:
    try:
        async with asyncio.timeout(2.5):
            _reader, writer = await asyncio.open_connection(
                "generativelanguage.googleapis.com", 443
            )
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        return True
    except Exception:
        return False


class SessionManager:
    """Coordinates audio lifecycle, EchoGuard, security-gated tools, and Live resumption."""

    def __init__(
        self,
        settings: JarvisSettings,
        event_bus: EventBus,
        engine: SessionEngine,
        capture: AudioCapture,
        playback: AudioPlayback,
        vad: SileroVADDetector | None = None,
        wake_detector: WakeWordDetector | None = None,
        echo_guard: EchoGuard | None = None,
        state_machine: AssistantStateMachine | None = None,
        tool_registry: ToolRegistry | None = None,
        policy_engine: SecurityPolicyEngine | None = None,
        confirmation_broker: ConfirmationBroker | None = None,
        audit_logger: AuditLogger | None = None,
        tool_executor: ToolExecutor | None = None,
        productivity_store: ProductivityStore | None = None,
        memory_manager: MemoryManager | None = None,
        screen_capture_backend: ScreenCaptureBackend | None = None,
        screen_vision_controller: ScreenVisionController | None = None,
        plugin_manager: PluginLifecycleManager | None = None,
        mcp_manager: MCPClientManager | None = None,
        browser_manager: BrowserSessionManager | None = None,
        connector_manager: ConnectorLifecycleManager | None = None,
        workflow_engine: WorkflowEngine | None = None,
        rag_manager: RagWorkspaceManager | None = None,
        offline_engine: SessionEngine | None = None,
        cloud_probe_fn: Callable[[], Awaitable[bool]] | None = None,
        start_offline: bool = False,
        toast_notifier: Callable[[str, str], None] | None = None,
        text_only: bool = False,
        enable_web_panel: bool | None = None,
        watchdog_interval_s: float = 1.0,
        metrics_callback: Callable[[TurnMetrics], None] | None = None,
    ) -> None:
        self._settings = settings
        self._bus = event_bus
        self._cloud_engine: SessionEngine = engine
        self._offline_engine: SessionEngine = offline_engine or OfflineFallbackEngine(
            settings, event_bus=event_bus
        )
        self._engine: SessionEngine = self._cloud_engine
        self._cloud_probe_fn = cloud_probe_fn or _default_cloud_probe
        self._offline_pinned = bool(start_offline)
        self._last_probe_ts = time.monotonic()
        self._capture = capture
        self._playback = playback
        self._text_only = text_only
        self._enable_web_panel = (
            settings.web.enabled if enable_web_panel is None else bool(enable_web_panel)
        )
        self._watchdog_interval_s = watchdog_interval_s
        self._external_metrics_cb = metrics_callback

        self._vad = vad or SileroVADDetector(
            cache_dir=settings.cache_path,
            threshold=settings.audio.vad_threshold,
            silence_ms=settings.audio.vad_silence_ms,
        )
        self._wake = wake_detector or WakeWordDetector(
            cache_dir=settings.cache_path,
            model_name=settings.lifecycle.wake_word_model,
            threshold=settings.lifecycle.wake_word_threshold,
        )
        self._echo_guard = echo_guard or EchoGuard(
            vad=self._vad,
            mode=settings.audio.echo_guard_mode,
            echo_vad_threshold=settings.audio.echo_vad_threshold,
            tail_holdoff_seconds=settings.audio.echo_tail_holdoff_ms / 1000.0,
        )
        self._state_machine = state_machine or AssistantStateMachine(
            initial_state=AssistantState.SLEEPING,
            event_bus=event_bus,
        )

        self._tool_registry = tool_registry or ToolRegistry()
        self._productivity_store = productivity_store or ProductivityStore(settings.db_path)
        self._policy_engine = policy_engine or SecurityPolicyEngine(settings.security)
        self._memory_manager = memory_manager or MemoryManager(
            settings=settings, event_bus=event_bus
        )
        self._rag_manager = rag_manager or RagWorkspaceManager(
            settings=settings,
            db=self._memory_manager.db,
            embedder=self._memory_manager.embedder,
            event_bus=event_bus,
            path_guard=self._policy_engine.path_guard,
        )
        if screen_vision_controller is not None:
            self._vision_controller = screen_vision_controller
        else:
            self._vision_controller = ScreenVisionController(
                vision_config=settings.vision,
                policy_engine=self._policy_engine,
                event_bus=event_bus,
                backend=screen_capture_backend,
                frame_sender=self._send_video_frame_safe,
            )
        self._toast_notifier = toast_notifier or _default_windows_toast
        self._browser_manager = browser_manager or BrowserSessionManager(settings)
        self._confirmation_broker = confirmation_broker or ConfirmationBroker(
            event_bus=event_bus,
            timeout_seconds=settings.security.confirmation_timeout_seconds,
        )
        self._audit_logger = audit_logger or AuditLogger(settings.db_path)
        self._tool_executor = tool_executor or ToolExecutor(
            registry=self._tool_registry,
            policy_engine=self._policy_engine,
            confirmation_broker=self._confirmation_broker,
            audit_logger=self._audit_logger,
            event_bus=event_bus,
        )
        self._workflow_engine = workflow_engine or WorkflowEngine(
            settings=settings,
            registry=self._tool_registry,
            policy_engine=self._policy_engine,
            confirmation_broker=self._confirmation_broker,
            audit_logger=self._audit_logger,
            event_bus=event_bus,
            toast_notifier=self._toast_notifier,
            is_awake_fn=lambda: (
                self._state_machine.state in {AssistantState.LISTENING, AssistantState.OFFLINE_MODE}
            ),
            is_idle_for_voice_fn=self._is_idle_for_proactive_voice,
        )
        self._register_default_tools()
        self._plugin_manager = plugin_manager or PluginLifecycleManager(
            settings=settings,
            registry=self._tool_registry,
            event_bus=event_bus,
            on_tools_changed=self.refresh_tools,
        )
        self._plugin_manager.set_on_tools_changed(self.refresh_tools)
        self._mcp_manager = mcp_manager or MCPClientManager(
            settings=settings,
            registry=self._tool_registry,
            event_bus=event_bus,
            on_tools_changed=self.refresh_tools,
        )
        self._mcp_manager.set_on_tools_changed(self.refresh_tools)
        self._connector_manager = connector_manager or ConnectorLifecycleManager(
            settings=settings,
            registry=self._tool_registry,
            event_bus=event_bus,
            mcp_manager=self._mcp_manager,
            on_tools_changed=self.refresh_tools,
        )
        self._connector_manager.set_on_tools_changed(self.refresh_tools)

        from jarvis.web.server import WebControlServer

        self._web_server: WebControlServer | None = (
            WebControlServer(self) if self._enable_web_panel else None
        )

        preroll_count = max(
            1, int(round(settings.audio.preroll_ms / float(settings.audio.chunk_ms)))
        )
        self._preroll: deque[bytes] = deque(maxlen=preroll_count)
        self._pending_voice_chunks: list[str] = []

        self._running = False
        self._muted = False
        self._lifecycle_lock = asyncio.Lock()
        self._last_activity_ts = time.monotonic()
        self._resume_handle: str | None = None
        self._resumable = False
        self._go_away_pending = False
        self._pending_sleep = False
        self._connect_backoff_until = 0.0
        self._consecutive_connect_failures = 0
        self._turn_started_event = asyncio.Event()
        self._turn_finished_event = asyncio.Event()
        self._turn_finished_event.set()

        self._audio_task: asyncio.Task[None] | None = None
        self._watchdog_task: asyncio.Task[None] | None = None
        self._productivity_task: asyncio.Task[None] | None = None
        self._vision_task: asyncio.Task[None] | None = None
        self._sleep_task: asyncio.Task[None] | None = None
        self._subscriptions: list[Subscription] = []

    def _register_default_tools(self) -> None:
        self._productivity_store = register_default_tools(
            registry=self._tool_registry,
            settings=self._settings,
            on_sleep_requested=lambda r: self._schedule_sleep_after_turn(
                reason=r, delay_fallback=0.4
            ),
            productivity_store=self._productivity_store,
            memory_manager=self._memory_manager,
            screen_vision_controller=self._vision_controller,
            browser_backend=self._browser_manager,
            workflow_engine=self._workflow_engine,
            rag_manager=self._rag_manager,
        )

    def _is_idle_for_proactive_voice(self) -> bool:
        return (
            self._state_machine.state in {AssistantState.LISTENING, AssistantState.OFFLINE_MODE}
            and self._engine.is_connected
            and self._turn_finished_event.is_set()
            and not self._vad.is_speech_active
            and not self._echo_guard.is_playback_active(self._playback.ring_buffer.available_bytes)
        )

    @property
    def state(self) -> AssistantState:
        """Current lifecycle state."""
        return self._state_machine.state

    @property
    def state_machine(self) -> AssistantStateMachine:
        """Expose underlying state machine."""
        return self._state_machine

    @property
    def echo_guard(self) -> EchoGuard:
        """Expose EchoGuard for live mode toggling."""
        return self._echo_guard

    @property
    def tool_registry(self) -> ToolRegistry:
        """Expose registered tools catalog."""
        return self._tool_registry

    @property
    def policy_engine(self) -> SecurityPolicyEngine:
        """Expose 3-tier security policy engine."""
        return self._policy_engine

    @property
    def confirmation_broker(self) -> ConfirmationBroker:
        """Expose Tier-2 confirmation broker."""
        return self._confirmation_broker

    @property
    def audit_logger(self) -> AuditLogger:
        """Expose SQLite audit logger."""
        return self._audit_logger

    @property
    def tool_executor(self) -> ToolExecutor:
        """Expose guarded async tool executor."""
        return self._tool_executor

    @property
    def productivity_store(self) -> ProductivityStore:
        """Expose SQLite productivity store for timers, alarms, reminders, and notes."""
        return self._productivity_store

    @property
    def memory_manager(self) -> MemoryManager:
        """Expose 3-layer memory manager."""
        return self._memory_manager

    @property
    def vision_controller(self) -> ScreenVisionController:
        """Expose Tier-3 screen vision controller."""
        return self._vision_controller

    @property
    def plugin_manager(self) -> PluginLifecycleManager:
        """Expose local Python plugin lifecycle manager."""
        return self._plugin_manager

    @property
    def mcp_manager(self) -> MCPClientManager:
        """Expose dynamic MCP client connection manager."""
        return self._mcp_manager

    @property
    def browser_manager(self) -> BrowserSessionManager:
        """Expose native CDP browser session manager."""
        return self._browser_manager

    @property
    def connector_manager(self) -> ConnectorLifecycleManager:
        """Expose App Connector Gallery & Custom REST lifecycle manager."""
        return self._connector_manager

    @property
    def workflow_engine(self) -> WorkflowEngine:
        """Expose scheduled routines & proactive event workflow engine."""
        return self._workflow_engine

    @property
    def rag_manager(self) -> RagWorkspaceManager:
        """Expose PathGuard-enforced Local RAG Document Workspace."""
        return self._rag_manager

    @property
    def settings(self) -> JarvisSettings:
        """Expose unified runtime configuration."""
        return self._settings

    @property
    def web_server(self) -> Any:
        """Expose embedded WebControlServer when enabled, else None."""
        return self._web_server

    @property
    def web_url(self) -> str:
        """Loopback base URL for the embedded Control Center web UI."""
        return self._web_server.base_url if self._web_server is not None else ""

    @property
    def web_launch_url(self) -> str:
        """Token-authenticated loopback URL for 1-click launching the Control Center."""
        return self._web_server.launch_url if self._web_server is not None else ""

    @property
    def engine_connected(self) -> bool:
        """Return True when active brain engine session is connected."""
        return self._engine.is_connected

    @property
    def active_engine(self) -> SessionEngine:
        """Return currently active brain engine (Gemini Live or OfflineFallbackEngine)."""
        return self._engine

    @property
    def is_offline(self) -> bool:
        """Return True when operating in local OFFLINE_MODE."""
        return self._state_machine.state == AssistantState.OFFLINE_MODE

    @property
    def offline_pinned(self) -> bool:
        """Return True when offline mode was manually pinned via --offline or /offline."""
        return self._offline_pinned

    @property
    def muted(self) -> bool:
        """Return True when mic processing is muted."""
        return self._muted

    @muted.setter
    def muted(self, value: bool) -> None:
        self._muted = value

    @property
    def resume_handle(self) -> str | None:
        """Latest resumable Gemini Live session handle."""
        return self._resume_handle

    def current_instruction(
        self,
        *,
        offline_compact: bool | None = None,
        extra_rag_context: str | None = None,
    ) -> str:
        """Build active system instruction from current brain settings and memory context."""
        memory_context = self._memory_manager.build_session_context()
        if extra_rag_context:
            memory_context = (
                f"{memory_context}\n\n{extra_rag_context}" if memory_context else extra_rag_context
            )
        use_compact = (
            self._state_machine.state == AssistantState.OFFLINE_MODE
            if offline_compact is None
            else offline_compact
        )
        return build_system_instruction(
            language_mode=self._settings.brain.language_mode,
            persona_register=self._settings.brain.persona_register,
            memory_context=memory_context or None,
            include_sleep_tool=True,
            offline_compact=use_compact,
        )

    def current_tools(self) -> list[Any]:
        """Return Gemini Live Tool list from ToolRegistry excluding disabled tools."""
        return self._tool_registry.build_gemini_tools(
            include_google_search=self._settings.brain.enable_google_search,
            disabled_tools=self._policy_engine.disabled_tool_names(),
        )

    def current_offline_tools(self) -> list[dict[str, Any]]:
        """Return curated offline tools plus active plugins and connectors."""
        allowed = set(self._settings.offline.local_tool_allowlist)
        for rec in self._plugin_manager.list_plugins():
            if rec.status == "loaded":
                allowed.update(t["name"] for t in rec.tools if t.get("name"))
        allowed.update(self._connector_manager.registered_tool_names())
        return self._tool_registry.build_ollama_tools(
            allowed_names=allowed,
            disabled_tools=self._policy_engine.disabled_tool_names(),
        )

    async def set_tool_risk_tier(self, tool_name: str, tier: str | None) -> str | None:
        """Apply custom per-tool PC control ranking override and hot-reload tool schemas."""
        applied = self._policy_engine.set_tool_tier_override(tool_name, tier)
        await self.refresh_tools()
        return applied

    async def reset_tool_risk_tiers(self) -> None:
        """Clear all custom per-tool PC control overrides and hot-reload tool schemas."""
        self._policy_engine.clear_tool_tier_overrides()
        await self.refresh_tools()

    def update_security_guardrails(
        self,
        *,
        allowed_roots: list[str] | None = None,
        blocked_paths: list[str] | None = None,
        blocked_shell_patterns: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update PathGuard & shell denylist live across PolicyEngine, RAG, and Workflows."""
        updated = self._policy_engine.update_guardrails(
            allowed_roots=allowed_roots,
            blocked_paths=blocked_paths,
            blocked_shell_patterns=blocked_shell_patterns,
        )
        self._rag_manager._path_guard.reload(self._settings.security)
        return updated

    async def panic_privacy_lockdown(self) -> dict[str, Any]:
        """One-click privacy kill switch: Vision OFF, Incognito ON, Mic Muted."""
        await self._vision_controller.disable(reason="panic_privacy")
        await self._memory_manager.set_incognito(True)
        self._muted = True
        await self._bus.publish(
            SystemAlertEvent(
                level="warning",
                message="Privacy Lockdown activated: Vision OFF, Incognito ON, Mic MUTED.",
                source="security.panic",
            )
        )
        return {
            "vision_enabled": self._vision_controller.enabled,
            "incognito": self._memory_manager.incognito,
            "muted": self._muted,
        }

    def _bind_engine_callbacks(self, target_engine: SessionEngine) -> None:
        target_engine.set_audio_callback(self._on_audio_chunk)
        target_engine.set_turn_metrics_callback(self._on_turn_metrics)
        target_engine.set_tool_call_callback(self._on_tool_calls)
        target_engine.set_session_resumption_callback(self._on_resumption_update)
        target_engine.set_go_away_callback(self._on_go_away)
        target_engine.set_disconnect_callback(self._on_unexpected_disconnect)

    async def refresh_tools(self) -> None:
        """Hot-reload ToolRegistry declarations into active online or offline engine."""
        if not self._engine.is_connected:
            return
        if self._state_machine.state == AssistantState.OFFLINE_MODE:
            await self._engine.update_context(tools=self.current_offline_tools())
            return
        try:
            await self._engine.update_context(tools=self.current_tools())
        except Exception as exc:
            logger.warning("live_tool_context_update_fallback", error=str(exc))
            await self._bus.publish(
                SystemAlertEvent(
                    level="warning",
                    message="Live tool update fell back to seamless session reconnect.",
                    source="brain.session_manager",
                )
            )
            await self.reconnect_with_updated_config()

    def _play_chime(self, freq1: float, freq2: float, holdoff: float = 0.65) -> None:
        self._echo_guard.notify_output_audio(duration_holdoff=holdoff)
        chime = generate_tone_pcm16(
            freq1, 0.07, sample_rate=self._settings.audio.output_sample_rate, amplitude=0.14
        )
        chime += generate_tone_pcm16(
            freq2, 0.09, sample_rate=self._settings.audio.output_sample_rate, amplitude=0.14
        )
        self._playback.enqueue(chime)

    def _play_alert_chime(self) -> None:
        self._echo_guard.notify_output_audio(duration_holdoff=0.95)
        sr = self._settings.audio.output_sample_rate
        chime = (
            generate_tone_pcm16(880.0, 0.08, sample_rate=sr, amplitude=0.16)
            + generate_tone_pcm16(1046.5, 0.08, sample_rate=sr, amplitude=0.16)
            + generate_tone_pcm16(880.0, 0.12, sample_rate=sr, amplitude=0.16)
        )
        self._playback.enqueue(chime)

    async def start(self, start_sleeping: bool | None = None) -> None:
        """Start audio devices, attach engine callbacks, and enter initial state."""
        if self._running:
            return
        self._running = True
        self._subscriptions = [
            self._bus.subscribe(AudioLevelEvent, self._on_audio_level),
            self._bus.subscribe(InterruptPlaybackEvent, self._on_interrupt),
            self._bus.subscribe(TranscriptEvent, self._on_transcript),
            self._bus.subscribe(SpeechEndEvent, self._on_speech_end),
            self._bus.subscribe(ConfirmationRequiredEvent, self._on_confirmation_required),
        ]
        self._bind_engine_callbacks(self._cloud_engine)
        if self._offline_engine is not self._cloud_engine:
            self._bind_engine_callbacks(self._offline_engine)

        await self._playback.start()
        if not self._text_only:
            await self._capture.start()

        if self._settings.plugins.auto_load_enabled_on_startup:
            await self._plugin_manager.startup_load()
        else:
            await self._plugin_manager.scan()

        if self._settings.mcp.auto_connect_on_startup:
            await self._mcp_manager.startup_connect()
        else:
            await self._mcp_manager.scan()

        if self._settings.connectors.auto_load_on_startup:
            await self._connector_manager.startup_load()

        await self._workflow_engine.start()
        if self._web_server is not None:
            await self._web_server.start()

        should_sleep = (
            self._settings.lifecycle.start_sleeping if start_sleeping is None else start_sleeping
        )
        if should_sleep:
            if not self._text_only:
                self._wake.ensure_loaded()
            await self._state_machine.transition(AssistantState.SLEEPING, reason="startup")
        elif self._offline_pinned:
            await self.enter_offline_mode(reason="startup_offline", pinned=True)
        else:
            await self.wake_up(reason="startup", chime=False)

        if not self._text_only:
            self._audio_task = asyncio.create_task(self._audio_loop())
        self._watchdog_task = asyncio.create_task(self._idle_watchdog_loop())
        self._productivity_task = asyncio.create_task(self._productivity_loop())
        self._vision_task = asyncio.create_task(self._vision_loop())

    async def stop(self) -> None:
        """Cancel background tasks, disconnect live engine, and stop audio streams."""
        self._running = False
        self._confirmation_broker.cancel_all()
        for task in (
            self._sleep_task,
            self._vision_task,
            self._productivity_task,
            self._watchdog_task,
            self._audio_task,
        ):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._sleep_task = None
        self._vision_task = None
        self._productivity_task = None
        self._watchdog_task = None
        self._audio_task = None

        await self._safe_disable_vision(reason="shutdown")
        if not self._text_only:
            await self._capture.stop()
        await self._playback.stop()
        await self._cloud_engine.disconnect()
        if self._offline_engine is not self._cloud_engine:
            await self._offline_engine.disconnect()
        await self._workflow_engine.stop()
        if self._web_server is not None:
            await self._web_server.stop()
        await self._mcp_manager.disconnect_all()
        await self._browser_manager.close()
        await self._safe_consolidate_memory()
        for sub in self._subscriptions:
            sub.unsubscribe()
        self._subscriptions.clear()

    def _on_audio_level(self, event: AudioLevelEvent) -> None:
        if event.direction == "output":
            self._echo_guard.notify_output_level(event.rms)

    def _on_confirmation_required(self, _event: ConfirmationRequiredEvent) -> None:
        self._pending_voice_chunks.clear()
        self._play_chime(659.25, 880.0, holdoff=0.55)

    def _on_interrupt(self, _event: InterruptPlaybackEvent) -> None:
        self._echo_guard.reset_holdoff()
        self._turn_finished_event.set()
        if self._state_machine.state == AssistantState.THINKING_SPEAKING:
            loop = asyncio.get_running_loop()
            loop.create_task(self._safe_transition(AssistantState.LISTENING, "barge_in"))

    def _on_audio_chunk(self, pcm_24khz: bytes) -> None:
        self._last_activity_ts = time.monotonic()
        self._turn_started_event.set()
        self._turn_finished_event.clear()
        if pcm_24khz:
            self._echo_guard.begin_speaker_turn()
        self._playback.enqueue(pcm_24khz)
        if self._state_machine.state == AssistantState.LISTENING:
            loop = asyncio.get_running_loop()
            loop.create_task(self._safe_transition(AssistantState.THINKING_SPEAKING, "audio_out"))

    def _on_turn_metrics(self, metrics: TurnMetrics) -> None:
        self._last_activity_ts = time.monotonic()
        self._turn_finished_event.set()
        self._echo_guard.end_speaker_turn()
        if self._web_server is not None and metrics.ttfa_ms is not None:
            self._web_server.record_ttfa_ms(int(round(metrics.ttfa_ms)))
        if self._external_metrics_cb is not None:
            self._external_metrics_cb(metrics)
        if (
            self._state_machine.state == AssistantState.THINKING_SPEAKING
            and not self._pending_sleep
        ):
            loop = asyncio.get_running_loop()
            loop.create_task(self._safe_transition(AssistantState.LISTENING, "turn_complete"))

    def _on_resumption_update(self, new_handle: str, resumable: bool) -> None:
        self._resume_handle = new_handle
        self._resumable = resumable

    def _on_go_away(self, _time_left: str | None) -> None:
        self._go_away_pending = True

    async def _on_unexpected_disconnect(self, reason: str) -> None:
        if not self._running or self._pending_sleep:
            return
        if self._state_machine.state in {
            AssistantState.LISTENING,
            AssistantState.THINKING_SPEAKING,
        }:
            logger.warning("unexpected_disconnect_entering_standby", reason=reason)
            self._echo_guard.reset_holdoff()
            await self._safe_transition(AssistantState.WARM_STANDBY, reason="unexpected_close")

    async def _on_speech_end(self, _event: SpeechEndEvent) -> None:
        if not self._confirmation_broker.has_pending or not self._pending_voice_chunks:
            return
        buffered = "".join(self._pending_voice_chunks).strip()
        if buffered and await self._confirmation_broker.handle_user_transcript(buffered):
            self._pending_voice_chunks.clear()

    async def _on_transcript(self, event: TranscriptEvent) -> None:
        if event.speaker == "jarvis":
            if event.is_final and event.text.strip():
                await self._memory_manager.record_turn(
                    speaker="jarvis", text=event.text, language=event.language
                )
            return
        if event.speaker != "user":
            return
        if not event.is_final:
            if self._confirmation_broker.has_pending and event.text:
                self._pending_voice_chunks.append(event.text)
            return
        self._pending_voice_chunks.clear()
        self._last_activity_ts = time.monotonic()
        if await self._confirmation_broker.handle_user_transcript(event.text):
            return

        await self._memory_manager.record_turn(
            speaker="user", text=event.text, language=event.language
        )

        if self._settings.rag.auto_inject_context and self._engine.is_connected:
            try:
                rag_ctx = await self._rag_manager.format_auto_context(event.text)
                if rag_ctx:
                    await self._engine.update_context(
                        system_instruction=self.current_instruction(extra_rag_context=rag_ctx)
                    )
            except Exception as exc:
                logger.debug("rag_auto_context_skipped", error=str(exc))

        lowered = event.text.lower()
        if (
            not self._pending_sleep
            and (
                self._state_machine.is_awake
                or self._state_machine.state == AssistantState.OFFLINE_MODE
            )
            and any(phrase.lower() in lowered for phrase in self._settings.lifecycle.sleep_phrases)
        ):
            self._schedule_sleep_after_turn(reason="sleep_phrase_fallback", delay_fallback=2.5)

    async def _on_tool_calls(self, calls: list[ToolCallPayload]) -> None:
        responses = await self._tool_executor.execute_batch(calls)
        if responses and self._engine.is_connected:
            await self._engine.send_tool_responses(responses)

    def _schedule_sleep_after_turn(self, reason: str, delay_fallback: float) -> None:
        if self._pending_sleep:
            return
        self._pending_sleep = True
        was_speaking = not self._turn_finished_event.is_set()
        if not was_speaking:
            self._turn_started_event.clear()
        self._sleep_task = asyncio.create_task(
            self._complete_sleep_after_turn(
                reason=reason,
                delay_fallback=delay_fallback,
                was_speaking=was_speaking,
            )
        )

    async def _complete_sleep_after_turn(
        self,
        reason: str,
        delay_fallback: float,
        was_speaking: bool,
    ) -> None:
        try:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(5.0):
                    if was_speaking:
                        await self._turn_finished_event.wait()
                    else:
                        with contextlib.suppress(TimeoutError):
                            async with asyncio.timeout(delay_fallback):
                                await self._turn_started_event.wait()
                        await self._turn_finished_event.wait()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(4.0):
                    await self._playback.drain()
            await self.go_to_sleep(reason=reason)
        except asyncio.CancelledError:
            raise
        finally:
            self._pending_sleep = False

    async def _safe_transition(self, target: AssistantState, reason: str) -> None:
        try:
            await self._state_machine.transition(target, reason=reason)
        except Exception as exc:
            logger.debug("state_transition_skipped", target=target.value, error=str(exc))

    async def wake_up(self, reason: str = "wake", chime: bool = True) -> None:
        """Connect gemini-4-live (or OfflineFallbackEngine when pinned/outage)."""
        async with self._lifecycle_lock:
            if self._offline_pinned:
                await self._enter_offline_unlocked(reason=reason, pinned=True, chime=chime)
                return
            if self._state_machine.state in {
                AssistantState.LISTENING,
                AssistantState.THINKING_SPEAKING,
            }:
                return
            await self._offline_engine.disconnect()
            self._engine = self._cloud_engine
            self._bind_engine_callbacks(self._cloud_engine)
            await self._safe_transition(AssistantState.WAKING, reason=reason)
            if chime:
                self._play_chime(523.25, 783.99)
            try:
                await self._connect_with_search_fallback()
                self._go_away_pending = False
                self._connect_backoff_until = 0.0
                self._consecutive_connect_failures = 0
                self._last_activity_ts = time.monotonic()
                await self._safe_transition(AssistantState.LISTENING, reason=reason)
            except Exception as exc:
                self._consecutive_connect_failures += 1
                if self._settings.offline.enabled and (
                    _is_network_or_auth_outage(exc) or self._consecutive_connect_failures >= 2
                ):
                    logger.warning("cloud_connect_failed_entering_offline", error=str(exc))
                    await self._enter_offline_unlocked(
                        reason=f"auto_fallback:{reason}",
                        pinned=False,
                        chime=False,
                        detail=str(exc),
                    )
                    return

                err_lower = str(exc).lower()
                is_quota = any(k in err_lower for k in ("quota", "1011", "429", "exhausted"))
                base_delay = 15.0 if is_quota else 3.0
                backoff_s = min(120.0, base_delay * (2 ** (self._consecutive_connect_failures - 1)))
                self._connect_backoff_until = time.monotonic() + backoff_s
                logger.exception("wake_connect_failed", backoff_seconds=backoff_s)
                await self._bus.publish(
                    SystemAlertEvent(
                        level="error",
                        message=(
                            f"Failed to connect Gemini Live (retry paused {backoff_s:.0f}s): {exc}"
                        ),
                        source="brain.session_manager",
                    )
                )
                await self._safe_transition(AssistantState.WARM_STANDBY, reason="connect_failed")

    async def _enter_offline_unlocked(
        self,
        *,
        reason: str,
        pinned: bool,
        chime: bool = False,
        detail: str | None = None,
    ) -> None:
        self._pending_sleep = False
        self._echo_guard.reset_holdoff()
        self._preroll.clear()
        self._vad.reset()
        await self._safe_disable_vision(reason="offline_mode")
        await self._cloud_engine.disconnect()
        self._offline_pinned = pinned
        self._engine = self._offline_engine
        self._bind_engine_callbacks(self._offline_engine)
        if chime:
            self._play_chime(440.0, 659.25)
        await self._offline_engine.connect(
            system_instruction=self.current_instruction(offline_compact=True),
            tools=self.current_offline_tools(),
        )
        self._last_probe_ts = time.monotonic()
        self._last_activity_ts = time.monotonic()
        await self._safe_transition(AssistantState.OFFLINE_MODE, reason=reason)
        msg = (
            f"Offline Mode active ({self._settings.offline.ollama_model})."
            if pinned
            else f"Cloud unreachable ({detail or reason}); switched to Offline Mode "
            f"({self._settings.offline.ollama_model})."
        )
        await self._bus.publish(
            SystemAlertEvent(
                level="info" if pinned else "warning",
                message=msg,
                source="brain.session_manager",
            )
        )

    async def enter_offline_mode(self, reason: str = "manual", *, pinned: bool = True) -> None:
        """Switch JARVIS into local OFFLINE_MODE powered by Ollama + local STT/TTS."""
        async with self._lifecycle_lock:
            if (
                self._state_machine.state == AssistantState.OFFLINE_MODE
                and self._offline_pinned == pinned
            ):
                return
            await self._enter_offline_unlocked(reason=reason, pinned=pinned)

    async def switch_to_online_mode(self, reason: str = "manual") -> bool:
        """Attempt restoring Gemini Live cloud session from OFFLINE_MODE."""
        async with self._lifecycle_lock:
            self._offline_pinned = False
            if self._state_machine.state == AssistantState.SLEEPING:
                return True
            await self._offline_engine.disconnect()
            self._engine = self._cloud_engine
            self._bind_engine_callbacks(self._cloud_engine)
            await self._safe_transition(AssistantState.WAKING, reason=reason)
            try:
                await self._connect_with_search_fallback()
                self._go_away_pending = False
                self._connect_backoff_until = 0.0
                self._consecutive_connect_failures = 0
                self._last_activity_ts = time.monotonic()
                await self._safe_transition(AssistantState.LISTENING, reason=reason)
                await self._bus.publish(
                    SystemAlertEvent(
                        level="info",
                        message="Restored online Gemini Live session.",
                        source="brain.session_manager",
                    )
                )
                return True
            except Exception as exc:
                logger.warning("switch_to_online_failed_staying_offline", error=str(exc))
                if self._settings.offline.enabled:
                    await self._enter_offline_unlocked(
                        reason=f"online_retry_failed:{reason}",
                        pinned=False,
                        detail=str(exc),
                    )
                else:
                    await self._safe_transition(
                        AssistantState.WARM_STANDBY, reason="connect_failed"
                    )
                return False

    async def _connect_with_search_fallback(self) -> None:
        handle = self._resume_handle if self._resumable else None
        try:
            await self._engine.connect(
                system_instruction=self.current_instruction(),
                tools=self.current_tools(),
                resume_handle=handle,
            )
        except Exception as exc:
            err_lower = str(exc).lower()
            is_quota = any(k in err_lower for k in ("quota", "1011", "429", "exhausted"))
            if not (is_quota and self._settings.brain.enable_google_search):
                raise
            logger.warning("google_search_grounding_fallback", error=str(exc))
            self._settings.brain.enable_google_search = False
            await self._bus.publish(
                SystemAlertEvent(
                    level="warning",
                    message=(
                        "Gemini Google Search grounding hit free-tier quota (1011); "
                        "continuing with built-in web_search and function tools."
                    ),
                    source="brain.session_manager",
                )
            )
            await self._engine.connect(
                system_instruction=self.current_instruction(),
                tools=self.current_tools(),
                resume_handle=handle,
            )

    async def resume_from_standby(self, replay_preroll: bool = True) -> None:
        """Reconnect rapidly from WARM_STANDBY and replay 500 ms audio pre-roll."""
        preroll_snapshot = list(self._preroll) if replay_preroll else []
        await self.wake_up(reason="vad_resume", chime=False)
        if self._engine.is_connected and preroll_snapshot:
            for chunk in preroll_snapshot:
                await self._engine.send_audio(chunk)

    async def enter_warm_standby(self, reason: str = "idle_timeout") -> None:
        """Close WebSocket proactively before 120s timeout while keeping VAD active."""
        async with self._lifecycle_lock:
            if self._state_machine.state not in {
                AssistantState.LISTENING,
                AssistantState.THINKING_SPEAKING,
            }:
                return
            self._echo_guard.reset_holdoff()
            await self._engine.disconnect()
            await self._safe_transition(AssistantState.WARM_STANDBY, reason=reason)

    async def rotate_session(self) -> None:
        """Gracefully rotate the WebSocket connection on GoAway using resume_handle."""
        async with self._lifecycle_lock:
            if not self._go_away_pending:
                return
            handle = self._resume_handle if self._resumable else None
            await self._engine.disconnect()
            await self._engine.connect(
                system_instruction=self.current_instruction(),
                tools=self.current_tools(),
                resume_handle=handle,
            )
            self._go_away_pending = False
            self._last_activity_ts = time.monotonic()

    async def _send_video_frame_safe(self, jpeg_bytes: bytes) -> None:
        if self._engine.is_connected and jpeg_bytes:
            await self._engine.send_video_frame(jpeg_bytes)

    async def _safe_disable_vision(self, reason: str) -> None:
        try:
            await self._vision_controller.disable(reason=reason)
        except Exception:
            logger.exception("vision_disable_failed")

    async def _safe_consolidate_memory(self) -> None:
        try:
            prefer_offline = (
                self._offline_pinned
                or self._state_machine.state == AssistantState.OFFLINE_MODE
                or not self._settings.has_gemini_api_key
            )
            await self._memory_manager.consolidate_session(prefer_offline=prefer_offline)
        except Exception:
            logger.exception("memory_consolidation_failed")

    async def go_to_sleep(self, reason: str = "manual") -> None:
        """Disconnect cloud session, consolidate session memory, and wake-listen locally."""
        async with self._lifecycle_lock:
            self._pending_sleep = False
            self._resume_handle = None
            self._resumable = False
            self._go_away_pending = False
            self._confirmation_broker.cancel_all()
            self._pending_voice_chunks.clear()
            self._echo_guard.reset_holdoff()
            await self._safe_disable_vision(reason=f"sleep:{reason}")
            await self._cloud_engine.disconnect()
            if self._offline_engine is not self._cloud_engine:
                await self._offline_engine.disconnect()
            await self._safe_consolidate_memory()
            self._preroll.clear()
            self._vad.reset()
            self._wake.reset()
            if self._state_machine.state != AssistantState.SLEEPING:
                await self._safe_transition(AssistantState.SLEEPING, reason=reason)

    async def send_text(self, text: str) -> None:
        """Send user text, auto-waking from SLEEPING or WARM_STANDBY if needed."""
        if self._state_machine.state == AssistantState.SLEEPING:
            await self.wake_up(reason="typed_text", chime=False)
        elif self._state_machine.state == AssistantState.WARM_STANDBY:
            await self.resume_from_standby(replay_preroll=False)
        if not self._engine.is_connected:
            await self._bus.publish(
                SystemAlertEvent(
                    level="warning",
                    message="Message not sent: assistant session is currently disconnected.",
                    source="brain.session_manager",
                )
            )
            return
        self._last_activity_ts = time.monotonic()
        if self._settings.rag.auto_inject_context:
            try:
                rag_ctx = await self._rag_manager.format_auto_context(text)
                if rag_ctx:
                    await self._engine.update_context(
                        system_instruction=self.current_instruction(extra_rag_context=rag_ctx)
                    )
            except Exception as exc:
                logger.debug("rag_send_text_context_skipped", error=str(exc))
        await self._engine.send_text(text)

    async def stop_speaking(self) -> None:
        """Interrupt active playback and reset EchoGuard holdoff."""
        self._echo_guard.reset_holdoff()
        self._preroll.clear()
        self._vad.reset()
        await self._engine.cancel_active_turn()

    async def update_language_mode(self, mode: str) -> None:
        """Switch language mode live mid-session (or update config when asleep)."""
        self._settings.brain.language_mode = mode  # type: ignore[assignment]
        if self._engine.is_connected:
            await self._engine.update_context(system_instruction=self.current_instruction())

    async def reconnect_with_updated_config(self) -> None:
        """Reconnect live engine after voice or thinking_level settings change."""
        if self._state_machine.state in {
            AssistantState.LISTENING,
            AssistantState.THINKING_SPEAKING,
        }:
            await self._engine.disconnect()
            await self._engine.connect(
                system_instruction=self.current_instruction(),
                tools=self.current_tools(),
                resume_handle=self._resume_handle if self._resumable else None,
            )

    async def switch_audio_devices(
        self,
        *,
        input_device: Any = _UNSET,
        output_device: Any = _UNSET,
    ) -> tuple[AudioDeviceInfo | None, AudioDeviceInfo | None]:
        """Hot-swap capture microphone and/or speaker output devices live."""
        in_dev: AudioDeviceInfo | None = None
        out_dev: AudioDeviceInfo | None = None
        if input_device is not _UNSET:
            in_dev = await self._capture.switch_device(input_device)
        if output_device is not _UNSET:
            out_dev = await self._playback.switch_device(output_device)
        return in_dev, out_dev

    async def _audio_loop(self) -> None:
        async for frame in self._capture.frames():
            if not self._running:
                break
            if self._muted:
                continue

            state = self._state_machine.state
            playback_bytes = self._playback.ring_buffer.available_bytes
            playback_active = self._echo_guard.is_playback_active(playback_bytes)

            if self._echo_guard.consume_just_finished():
                self._preroll.clear()
                self._vad.reset()

            if not playback_active:
                self._preroll.append(frame)

            if state == AssistantState.SLEEPING:
                if not playback_active:
                    hit = self._wake.process_pcm(frame)
                    if hit is not None:
                        await self._bus.publish(
                            WakeWordDetectedEvent(
                                phrase=hit.phrase,
                                confidence=hit.confidence,
                                source="brain.session_manager",
                            )
                        )
                        await self.wake_up(reason=f"wake_word:{hit.phrase}")
                continue

            if state == AssistantState.WARM_STANDBY:
                if not playback_active and time.monotonic() >= self._connect_backoff_until:
                    vad_res = self._vad.process_pcm(frame)
                    if vad_res.speech_started or vad_res.is_speech:
                        await self._bus.publish(SpeechStartEvent(source="brain.session_manager"))
                        await self.resume_from_standby(replay_preroll=True)
                continue

            if state in {
                AssistantState.LISTENING,
                AssistantState.THINKING_SPEAKING,
                AssistantState.OFFLINE_MODE,
            }:
                decision = self._echo_guard.evaluate(frame, playback_bytes)
                if decision.vad_result.speech_started:
                    self._last_activity_ts = time.monotonic()
                    await self._bus.publish(SpeechStartEvent(source="brain.session_manager"))
                if decision.allow_forward and self._engine.is_connected:
                    if decision.vad_result.is_speech:
                        self._last_activity_ts = time.monotonic()
                    await self._engine.send_audio(frame)
                if decision.vad_result.speech_ended:
                    self._last_activity_ts = time.monotonic()
                    await self._bus.publish(SpeechEndEvent(source="brain.session_manager"))
                    if state == AssistantState.OFFLINE_MODE and self._engine.is_connected:
                        await self._engine.send_audio_end()

    async def _idle_watchdog_loop(self) -> None:
        idle_limit = float(self._settings.lifecycle.warm_standby_idle_seconds)
        probe_interval = float(self._settings.offline.cloud_reconnect_probe_seconds)
        while self._running:
            await asyncio.sleep(self._watchdog_interval_s)
            if not self._running:
                break
            state = self._state_machine.state
            if state == AssistantState.OFFLINE_MODE:
                if self._is_idle_for_proactive_voice():
                    for cue in self._workflow_engine.consume_due_announcements():
                        self._last_activity_ts = time.monotonic()
                        await self._engine.send_system_cue(
                            f"[SYSTEM ALERT] Automated workflow update: {cue}. "
                            "Announce this concisely in the user's active language."
                        )
                if (
                    not self._offline_pinned
                    and not self._pending_sleep
                    and self._settings.has_gemini_api_key
                    and (time.monotonic() - self._last_probe_ts) >= probe_interval
                    and not self._vad.is_speech_active
                    and self._turn_finished_event.is_set()
                    and not self._echo_guard.is_playback_active(
                        self._playback.ring_buffer.available_bytes
                    )
                ):
                    self._last_probe_ts = time.monotonic()
                    if await self._cloud_probe_fn():
                        await self.switch_to_online_mode(reason="connectivity_restored")
                continue

            if state != AssistantState.LISTENING or self._pending_sleep:
                continue

            if self._is_idle_for_proactive_voice():
                for cue in self._workflow_engine.consume_due_announcements():
                    self._last_activity_ts = time.monotonic()
                    await self._engine.send_system_cue(
                        f"[SYSTEM ALERT] Automated workflow update: {cue}. "
                        "Announce this concisely in the user's active language."
                    )

            if (time.monotonic() - self._last_activity_ts) >= idle_limit:
                await self.enter_warm_standby(reason="idle_timeout_90s")
            elif (
                self._go_away_pending
                and not self._vad.is_speech_active
                and not self._echo_guard.is_playback_active(
                    self._playback.ring_buffer.available_bytes
                )
            ):
                await self.rotate_session()

    async def _handle_due_alert(self, alert: AlertRecord) -> None:
        can_speak_cue = (
            self._state_machine.state in {AssistantState.LISTENING, AssistantState.OFFLINE_MODE}
            and self._engine.is_connected
            and self._turn_finished_event.is_set()
            and not self._vad.is_speech_active
            and not self._echo_guard.is_playback_active(self._playback.ring_buffer.available_bytes)
        )
        self._play_alert_chime()
        await self._bus.publish(
            ReminderTriggeredEvent(
                alert_id=alert.id,
                kind=alert.kind,
                title=alert.title,
                fired_at=alert.fired_at_utc or "",
                source="brain.session_manager",
            )
        )
        await self._bus.publish(
            SystemAlertEvent(
                level="info",
                message=f"[{alert.kind.upper()} DUE] #{alert.id}: {alert.title}",
                source="tools.productivity",
            )
        )
        if self._settings.tools.enable_windows_toasts:
            asyncio.create_task(
                asyncio.to_thread(
                    self._toast_notifier,
                    f"JARVIS {alert.kind.capitalize()}",
                    alert.title,
                )
            )
        if can_speak_cue:
            self._last_activity_ts = time.monotonic()
            await self._engine.send_system_cue(
                f"[SYSTEM ALERT] Your {alert.kind} '{alert.title}' just finished. "
                "Announce this briefly in the user's active language."
            )

    async def _productivity_loop(self) -> None:
        poll_interval = float(self._settings.tools.productivity_poll_seconds)
        while self._running:
            await asyncio.sleep(poll_interval)
            if not self._running:
                break
            try:
                due_alerts = self._productivity_store.poll_due_alerts()
            except Exception:
                logger.exception("productivity_poll_failed")
                continue
            for alert in due_alerts:
                await self._handle_due_alert(alert)

    async def _vision_loop(self) -> None:
        interval = 1.0 / max(0.2, float(self._settings.vision.max_fps))
        while self._running:
            await asyncio.sleep(interval)
            if not self._running:
                break
            if not self._vision_controller.streaming_active:
                continue
            if self._state_machine.state not in {
                AssistantState.LISTENING,
                AssistantState.THINKING_SPEAKING,
            }:
                continue
            if self._pending_sleep or not self._engine.is_connected:
                continue
            try:
                await self._vision_controller.capture_and_send(force=False)
            except Exception:
                logger.exception("vision_stream_iteration_failed")
