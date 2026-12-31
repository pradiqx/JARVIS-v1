"""Orchestrates wake/sleep lifecycle, VAD, EchoGuard, tools, security, and resumption."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from jarvis.audio import (
    AudioCapture,
    AudioDeviceInfo,
    AudioPlayback,
    EchoGuard,
    SileroVADDetector,
    WakeWordDetector,
    generate_tone_pcm16,
)
from jarvis.audio.bt_hfp import (
    HfpDiagnosis,
    activate_handsfree_service,
    diagnose_hfp_endpoint,
)
from jarvis.audio.devices import reinitialize_portaudio
from jarvis.audio.earbuds import (
    ResolvedAudioRoute,
    resolve_mode_devices,
    resolve_system_fallback_specs,
)
from jarvis.brain._session_helpers import (
    _default_cloud_probe,
    _default_windows_toast,
    _is_network_or_auth_outage,
)
from jarvis.brain._session_helpers import (
    build_enter_sleep_tool as build_enter_sleep_tool,
)
from jarvis.brain.base import SessionEngine, ToolCallPayload, TurnMetrics
from jarvis.brain.offline_fallback import OfflineFallbackEngine
from jarvis.brain.prompts import build_system_instruction
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.connectors import ConnectorLifecycleManager
from jarvis.connectors.telegram_gateway import TelegramGatewayService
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
from jarvis.security import (
    AuditLogger,
    ConfirmationBroker,
    SecurityPolicyEngine,
    apply_safety_preset,
)
from jarvis.tools import ToolExecutor, ToolRegistry
from jarvis.tools.builtin import (
    AlertRecord,
    BrowserSessionManager,
    ProductivityStore,
    ScreenCaptureBackend,
    ScreenVisionController,
    register_default_tools,
)
from jarvis.workflows import WorkflowEngine

if TYPE_CHECKING:
    from jarvis.web.gui_controller import GuiAutonomousController

logger = get_logger("jarvis.brain.session_manager")
_UNSET = object()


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
        self._telegram_gateway = TelegramGatewayService(
            settings=settings,
            event_bus=event_bus,
            confirmation_broker=self._confirmation_broker,
            on_user_text=self.send_text,
            on_status_query=lambda: {
                "state": self._state_machine.state.value,
                "is_offline": self._is_offline_mode,
                "session_tokens": self._session_tokens,
            },
            on_wake_sleep=self._handle_remote_wake_sleep,
        )
        from jarvis.web.gui_controller import GuiAutonomousController

        self._gui_controller = GuiAutonomousController(
            state_path=settings.data_path / "gui_state.json",
            settings=settings,
            tool_executor=self._tool_executor,
        )
        self._register_default_tools()
        if settings.web.safety_preset in {"strict", "balanced", "autonomous"}:
            apply_safety_preset(
                self._policy_engine,
                self._tool_registry,
                settings,
                settings.web.safety_preset,
                broker=self._confirmation_broker,
            )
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
            WebControlServer(self, gui_controller=self._gui_controller)
            if self._enable_web_panel
            else None
        )
        self._gui_controller.set_tool_executor(self._tool_executor)
        self._gui_controller.set_llm_runner(self._gui_controller._default_llm_runner)

        preroll_count = max(
            1, round(settings.audio.preroll_ms / float(settings.audio.chunk_ms))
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
        self._hfp_watch_task: asyncio.Task[None] | None = None
        self._ptt_timeout_task: asyncio.Task[None] | None = None
        self._ptt_turn_active: bool = False
        self._waiting_for_hfp_mic: bool = False
        self._last_hfp_diagnosis: HfpDiagnosis | None = None
        self._audio_reinit_lock = asyncio.Lock()
        self._last_turn_tokens: int = 0
        self._session_tokens: int = 0
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._subscriptions: list[Subscription] = []

    def _spawn_bg_task(
        self,
        coro: Any,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> asyncio.Task[Any]:
        target_loop = loop or asyncio.get_running_loop()
        task = target_loop.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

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
            gui_controller=self._gui_controller,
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
    def telegram_gateway(self) -> TelegramGatewayService:
        """Expose encrypted always-on Telegram Bot gateway service."""
        return self._telegram_gateway

    async def _handle_remote_wake_sleep(self, wake: bool) -> None:
        if wake:
            await self.wake_up(reason="telegram", chime=False)
        else:
            await self.go_to_warm_standby(reason="telegram")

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
    def gui_controller(self) -> GuiAutonomousController:
        """Expose autonomous GUI controller shared with WebControlServer and gui_control tool."""
        return self._gui_controller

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
    def last_turn_tokens(self) -> int:
        """Token count reported for the most recent turn (when provided)."""
        return self._last_turn_tokens

    @property
    def session_tokens(self) -> int:
        """Cumulative token count across turns in the current runtime."""
        return self._session_tokens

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
            custom_instructions=self._settings.brain.custom_instructions or None,
            grounding_mode=self._settings.brain.grounding_mode,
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

    async def set_tool_risk_tiers_bulk(self, tool_names: list[str], tier: str | None) -> int:
        """Apply or clear a risk tier override across multiple tools with one reload."""
        changed = self._policy_engine.set_tool_tier_overrides_bulk(tool_names, tier)
        await self.refresh_tools()
        return changed

    async def reset_tool_risk_tiers(self) -> None:
        """Clear all custom per-tool overrides back to active preset/default baselines."""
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

    def _apply_smart_echo_guard(self, active_mode: str) -> None:
        if not bool(getattr(self._settings.audio, "smart_echo_guard", True)):
            return
        apply_fn = getattr(self._echo_guard, "apply_smart_mode", None)
        if callable(apply_fn):
            apply_fn(is_earbuds=(active_mode == "earbuds"))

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

        if hasattr(self._capture, "set_recovery_failed_callback"):
            self._capture.set_recovery_failed_callback(self._handle_audio_recovery_failed)
        if hasattr(self._playback, "set_recovery_failed_callback"):
            self._playback.set_recovery_failed_callback(self._handle_audio_recovery_failed)

        active_route_mode = "system"
        if self._settings.audio.earbuds.mode == "earbuds":
            try:
                route = await asyncio.to_thread(resolve_mode_devices, self._settings)
                active_route_mode = route.mode
                if hasattr(self._playback, "_active_spec"):
                    self._playback._active_spec = route.output_spec
                if hasattr(self._capture, "_active_spec"):
                    self._capture._active_spec = route.input_spec
                if route.disconnected_fallback or route.hybrid_mic_fallback:
                    await self._bus.publish(
                        SystemAlertEvent(
                            level="warning",
                            message=route.message,
                            source="audio.earbuds",
                        )
                    )
                self._waiting_for_hfp_mic = bool(route.waiting_for_hfp_mic)
            except Exception as exc:
                logger.warning("earbuds_startup_route_failed", error=str(exc))
        self._apply_smart_echo_guard(active_route_mode)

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
        await self._rag_manager.start_watcher()
        await self._telegram_gateway.start()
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
            self._hfp_watch_task = asyncio.create_task(self._earbuds_hfp_watcher_loop())
        self._watchdog_task = asyncio.create_task(self._idle_watchdog_loop())
        self._productivity_task = asyncio.create_task(self._productivity_loop())
        self._vision_task = asyncio.create_task(self._vision_loop())

    async def stop(self) -> None:
        """Cancel background tasks, disconnect live engine, and stop audio streams."""
        self._running = False
        self._confirmation_broker.cancel_all()
        for task in (
            self._ptt_timeout_task,
            self._hfp_watch_task,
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
        self._ptt_timeout_task = None
        self._hfp_watch_task = None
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
        await self._telegram_gateway.stop()
        await self._rag_manager.stop_watcher()
        await self._workflow_engine.stop()
        await self._gui_controller.shutdown()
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
            self._spawn_bg_task(
                self._safe_transition(AssistantState.LISTENING, "barge_in"), loop=loop
            )

    def _on_audio_chunk(self, pcm_24khz: bytes) -> None:
        self._last_activity_ts = time.monotonic()
        self._turn_started_event.set()
        self._turn_finished_event.clear()
        if pcm_24khz:
            self._echo_guard.begin_speaker_turn()
        self._playback.enqueue(pcm_24khz)
        if self._state_machine.state == AssistantState.LISTENING:
            loop = asyncio.get_running_loop()
            self._spawn_bg_task(
                self._safe_transition(AssistantState.THINKING_SPEAKING, "audio_out"), loop=loop
            )

    def _on_turn_metrics(self, metrics: TurnMetrics) -> None:
        self._last_activity_ts = time.monotonic()
        self._turn_finished_event.set()
        self._echo_guard.end_speaker_turn()
        if metrics.total_tokens is not None:
            self._last_turn_tokens = int(metrics.total_tokens)
            self._session_tokens += int(metrics.total_tokens)
        if self._web_server is not None and metrics.ttfa_ms is not None:
            self._web_server.record_ttfa_ms(round(metrics.ttfa_ms))
        if self._external_metrics_cb is not None:
            self._external_metrics_cb(metrics)
        if (
            self._state_machine.state == AssistantState.THINKING_SPEAKING
            and not self._pending_sleep
        ):
            loop = asyncio.get_running_loop()
            self._spawn_bg_task(
                self._safe_transition(AssistantState.LISTENING, "turn_complete"), loop=loop
            )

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

        if self._workflow_engine.match_voice_phrase(event.text) is not None:
            self._spawn_bg_task(self._workflow_engine.trigger_by_voice(event.text))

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
        persist_to_config: bool = True,
    ) -> tuple[AudioDeviceInfo | None, AudioDeviceInfo | None]:
        """Hot-swap capture microphone and/or speaker output devices live."""
        in_dev: AudioDeviceInfo | None = None
        out_dev: AudioDeviceInfo | None = None
        if input_device is not _UNSET:
            try:
                in_dev = await self._capture.switch_device(
                    input_device, persist_to_config=persist_to_config
                )
            except TypeError:
                in_dev = await self._capture.switch_device(input_device)
        if output_device is not _UNSET:
            try:
                out_dev = await self._playback.switch_device(
                    output_device, persist_to_config=persist_to_config
                )
            except TypeError:
                out_dev = await self._playback.switch_device(output_device)
        return in_dev, out_dev

    async def rescan_and_refresh_audio(
        self, *, ptt_active: bool | None = None
    ) -> ResolvedAudioRoute:
        """Safely pause streams, re-initialize PortAudio, and apply the active route live."""
        async with self._audio_reinit_lock:
            active_ptt = self._ptt_turn_active if ptt_active is None else bool(ptt_active)
            cap_was_running = bool(
                not self._text_only and getattr(self._capture, "is_running", False)
            )
            pb_was_running = bool(getattr(self._playback, "is_running", False))
            old_audio_task = self._audio_task
            if old_audio_task is not None and old_audio_task is not asyncio.current_task():
                old_audio_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await old_audio_task
                self._audio_task = None
            if cap_was_running:
                await self._capture.stop()
            if pb_was_running:
                await self._playback.stop()
            await asyncio.to_thread(reinitialize_portaudio)
            route = await asyncio.to_thread(
                resolve_mode_devices, self._settings, ptt_active=active_ptt
            )
            if hasattr(self._playback, "_active_spec"):
                self._playback._active_spec = route.output_spec
            if hasattr(self._capture, "_active_spec"):
                self._capture._active_spec = route.input_spec
            if pb_was_running:
                await self._playback.start()
            if cap_was_running:
                await self._capture.start()
            self._waiting_for_hfp_mic = bool(route.waiting_for_hfp_mic)
            self._preroll.clear()
            self._vad.reset()
            self._apply_smart_echo_guard(route.mode)
            if (
                self._running
                and not self._text_only
                and (self._audio_task is None or self._audio_task.done())
            ):
                self._audio_task = asyncio.create_task(self._audio_loop())
            return route

    async def connect_earbuds_mic(
        self, *, poll_timeout_s: float = 6.0
    ) -> tuple[bool, HfpDiagnosis, ResolvedAudioRoute]:
        """Attempt Windows HFP activation + PortAudio hot-rescan to bring earbuds mic live."""
        target = (
            self._settings.audio.earbuds.target_device_name or "OnePlus Nord Buds 4 Pro"
        ).strip()
        ok, diag = await asyncio.to_thread(
            activate_handsfree_service, target, poll_timeout_s=poll_timeout_s
        )
        self._last_hfp_diagnosis = diag
        route = await self.rescan_and_refresh_audio()
        mic_ready = bool(ok and not route.waiting_for_hfp_mic)
        await self._bus.publish(
            SystemAlertEvent(
                level="info" if mic_ready else "warning",
                message=route.message if mic_ready else f"{diag.summary} {diag.hint}".strip(),
                source="audio.earbuds",
            )
        )
        return mic_ready, diag, route

    async def set_earbuds_mic_mode(self, mic_mode: str) -> ResolvedAudioRoute:
        """Switch live between 'always_on' HFP mic and 'push_to_talk' (A2DP stereo idle)."""
        clean = "push_to_talk" if str(mic_mode).strip().lower() == "push_to_talk" else "always_on"
        eb = self._settings.audio.earbuds
        eb.mic_mode = clean  # type: ignore[assignment]
        if clean == "always_on":
            self._ptt_turn_active = False
            if self._ptt_timeout_task is not None:
                self._ptt_timeout_task.cancel()
                self._ptt_timeout_task = None
        route = await asyncio.to_thread(
            resolve_mode_devices, self._settings, ptt_active=self._ptt_turn_active
        )
        if eb.mode == "earbuds":
            await self.switch_audio_devices(
                input_device=route.input_spec,
                output_device=route.output_spec,
                persist_to_config=False,
            )
        self._waiting_for_hfp_mic = bool(route.waiting_for_hfp_mic)
        await self._bus.publish(
            SystemAlertEvent(
                level="warning" if route.waiting_for_hfp_mic else "info",
                message=route.message,
                source="audio.earbuds",
            )
        )
        return route

    async def trigger_earbuds_ptt(self) -> ResolvedAudioRoute:
        """Tap-to-talk: open earbuds HFP mic for one turn and auto-restore A2DP stereo after."""
        eb = self._settings.audio.earbuds
        if eb.mode == "earbuds":
            self._ptt_turn_active = True
            route = await asyncio.to_thread(
                resolve_mode_devices, self._settings, ptt_active=True
            )
            if route.waiting_for_hfp_mic and eb.auto_connect_hfp:
                target = (eb.target_device_name or "OnePlus Nord Buds 4 Pro").strip()
                ok, diag = await asyncio.to_thread(
                    activate_handsfree_service, target, poll_timeout_s=3.0
                )
                self._last_hfp_diagnosis = diag
                if ok:
                    route = await self.rescan_and_refresh_audio(ptt_active=True)
                else:
                    await self.switch_audio_devices(
                        input_device=route.input_spec,
                        output_device=route.output_spec,
                        persist_to_config=False,
                    )
            else:
                await self.switch_audio_devices(
                    input_device=route.input_spec,
                    output_device=route.output_spec,
                    persist_to_config=False,
                )
            self._waiting_for_hfp_mic = bool(route.waiting_for_hfp_mic)
            if self._ptt_timeout_task is not None:
                self._ptt_timeout_task.cancel()
            self._ptt_timeout_task = self._spawn_bg_task(self._ptt_auto_timeout(25.0))
        else:
            route = await asyncio.to_thread(resolve_mode_devices, self._settings)

        if self._state_machine.state in {AssistantState.SLEEPING, AssistantState.WARM_STANDBY}:
            await self.wake_up(reason="earbuds_ptt", chime=True)
        await self._bus.publish(
            SystemAlertEvent(
                level="warning" if route.waiting_for_hfp_mic else "info",
                message=(
                    f"Listening via {route.input_label}."
                    if not route.waiting_for_hfp_mic
                    else route.message
                ),
                source="audio.earbuds",
            )
        )
        return route

    async def _ptt_auto_timeout(self, timeout_s: float) -> None:
        try:
            await asyncio.sleep(timeout_s)
            if self._ptt_turn_active:
                await self._finish_earbuds_ptt(reason="timeout")
        except asyncio.CancelledError:
            return

    async def _finish_earbuds_ptt(self, reason: str = "speech_end") -> None:
        if not self._ptt_turn_active:
            return
        if self._settings.audio.earbuds.mic_mode != "push_to_talk":
            self._ptt_turn_active = False
            return
        if (
            self._ptt_timeout_task is not None
            and asyncio.current_task() is not self._ptt_timeout_task
        ):
            self._ptt_timeout_task.cancel()
            self._ptt_timeout_task = None
        if reason == "speech_end":
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._turn_finished_event.wait(), timeout=12.0)
        self._ptt_turn_active = False
        if self._settings.audio.earbuds.mode != "earbuds":
            return
        try:
            route = await asyncio.to_thread(
                resolve_mode_devices, self._settings, ptt_active=False
            )
            await self.switch_audio_devices(
                input_device=route.input_spec,
                output_device=route.output_spec,
                persist_to_config=False,
            )
            logger.info("earbuds_ptt_restored_a2dp", reason=reason, output=route.output_label)
        except Exception as exc:
            logger.warning("earbuds_ptt_restore_failed", error=str(exc))

    async def _earbuds_hfp_watcher_loop(self) -> None:
        """Poll Windows MMDevice registry every 5s while waiting for earbuds mic to appear."""
        while self._running:
            await asyncio.sleep(5.0)
            if not self._running:
                break
            eb = self._settings.audio.earbuds
            if eb.mode != "earbuds" or not eb.auto_watch_hfp or not self._waiting_for_hfp_mic:
                continue
            target = (eb.target_device_name or "OnePlus Nord Buds 4 Pro").strip()
            try:
                diag = await asyncio.to_thread(diagnose_hfp_endpoint, target)
                self._last_hfp_diagnosis = diag
                if diag.mic_active:
                    route = await self.rescan_and_refresh_audio()
                    if not route.waiting_for_hfp_mic:
                        await self._bus.publish(
                            SystemAlertEvent(
                                level="info",
                                message=(
                                    f"Earbuds microphone connected — switched live to "
                                    f"{route.input_label}."
                                ),
                                source="audio.earbuds",
                            )
                        )
            except Exception as exc:
                logger.debug("earbuds_hfp_watch_error", error=str(exc))

    async def set_audio_mode(
        self,
        mode: str,
        *,
        target_device_name: str | None = None,
        input_device: Any = _UNSET,
        output_device: Any = _UNSET,
    ) -> ResolvedAudioRoute:
        """Switch live between System Audio and Bluetooth Earbuds without restarting."""
        clean_mode = "earbuds" if str(mode).strip().lower() == "earbuds" else "system"
        eb = self._settings.audio.earbuds
        prev_mode = eb.mode
        prev_target = eb.target_device_name
        prev_in = eb.input_device
        prev_out = eb.output_device
        eb.mode = clean_mode  # type: ignore[assignment]
        if target_device_name is not None and target_device_name.strip():
            eb.target_device_name = target_device_name.strip()
        if input_device is not _UNSET:
            eb.input_device = input_device
        if output_device is not _UNSET:
            eb.output_device = output_device

        try:
            route = await asyncio.to_thread(
                resolve_mode_devices, self._settings, ptt_active=self._ptt_turn_active
            )
            if (
                clean_mode == "earbuds"
                and eb.auto_connect_hfp
                and eb.mic_mode == "always_on"
                and route.waiting_for_hfp_mic
                and not self._text_only
            ):
                target = (eb.target_device_name or "OnePlus Nord Buds 4 Pro").strip()
                ok, diag = await asyncio.to_thread(
                    activate_handsfree_service, target, poll_timeout_s=3.5
                )
                self._last_hfp_diagnosis = diag
                if ok:
                    route = await self.rescan_and_refresh_audio(ptt_active=self._ptt_turn_active)
                else:
                    await self.switch_audio_devices(
                        input_device=route.input_spec,
                        output_device=route.output_spec,
                        persist_to_config=False,
                    )
            else:
                await self.switch_audio_devices(
                    input_device=route.input_spec,
                    output_device=route.output_spec,
                    persist_to_config=False,
                )
            self._waiting_for_hfp_mic = bool(route.waiting_for_hfp_mic)
            self._preroll.clear()
            self._vad.reset()
            self._apply_smart_echo_guard(route.mode)
        except Exception:
            eb.mode = prev_mode
            eb.target_device_name = prev_target
            eb.input_device = prev_in
            eb.output_device = prev_out
            raise
        level = "warning" if (route.disconnected_fallback or route.hybrid_mic_fallback) else "info"
        await self._bus.publish(
            SystemAlertEvent(level=level, message=route.message, source="audio.earbuds")
        )
        return route

    async def _handle_audio_recovery_failed(self, kind: str, exc: BaseException) -> None:
        """Auto-fall back live to System Audio when Bluetooth earbuds drop mid-session."""
        eb = self._settings.audio.earbuds
        if eb.mode != "earbuds" or not eb.auto_fallback_to_system:
            return
        logger.warning("earbuds_disconnect_auto_fallback", kind=kind, error=str(exc))
        sys_in, sys_out, _, _ = await asyncio.to_thread(
            resolve_system_fallback_specs, self._settings
        )
        await self.switch_audio_devices(
            input_device=sys_in,
            output_device=sys_out,
            persist_to_config=False,
        )
        self._preroll.clear()
        self._vad.reset()
        self._apply_smart_echo_guard("system")
        await self._bus.publish(
            SystemAlertEvent(
                level="warning",
                message=(
                    f"Bluetooth earbuds '{eb.target_device_name}' disconnected ({kind}). "
                    "Switched live back to System Audio; your earbuds preference is saved."
                ),
                source="audio.earbuds",
            )
        )

    async def _audio_loop(self) -> None:
        while self._running:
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
                            await self._bus.publish(
                                SpeechStartEvent(source="brain.session_manager")
                            )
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
                        if (
                            self._ptt_turn_active
                            and self._settings.audio.earbuds.mic_mode == "push_to_talk"
                        ):
                            self._spawn_bg_task(self._finish_earbuds_ptt(reason="speech_end"))
            if self._running:
                await asyncio.sleep(0.05)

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
            self._spawn_bg_task(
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
