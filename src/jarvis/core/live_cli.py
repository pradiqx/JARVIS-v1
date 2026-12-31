"""Interactive terminal voice + text runner powered by SessionManager."""

from __future__ import annotations

import asyncio
import contextlib
import shlex
import sys
import threading
from collections.abc import Callable

from jarvis.audio import (
    AudioCapture,
    AudioPlayback,
    EchoGuardMode,
    SileroVADDetector,
    WakeWordDetector,
)
from jarvis.brain import GeminiLiveEngine, SessionEngine, SessionManager, TurnMetrics
from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus, Subscription
from jarvis.core.events import (
    AssistantState,
    AssistantStateChangedEvent,
    ConfirmationRequiredEvent,
    ConfirmationResponseEvent,
    ConnectorsUpdatedEvent,
    InterruptPlaybackEvent,
    MCPUpdatedEvent,
    MemoryUpdatedEvent,
    PluginsUpdatedEvent,
    ReminderTriggeredEvent,
    ScreenVisionStatusEvent,
    SystemAlertEvent,
    ToolCallRequestedEvent,
    ToolResultEvent,
    TranscriptEvent,
    WakeWordDetectedEvent,
    WorkflowTriggeredEvent,
)
from jarvis.mcp_client import MCPServerConfig

logger = get_logger("jarvis.core.live_cli")

OutputPrinter = Callable[[str], None]


class LiveVoiceCLI:
    """Coordinates terminal I/O and rendering over SessionManager."""

    def __init__(
        self,
        settings: JarvisSettings,
        event_bus: EventBus | None = None,
        engine: SessionEngine | None = None,
        capture: AudioCapture | None = None,
        playback: AudioPlayback | None = None,
        vad: SileroVADDetector | None = None,
        wake_detector: WakeWordDetector | None = None,
        session_manager: SessionManager | None = None,
        half_duplex: bool = False,
        text_only: bool = False,
        start_sleeping: bool | None = None,
        start_offline: bool = False,
        enable_vision: bool = False,
        echo_guard_mode: EchoGuardMode | None = None,
        printer: OutputPrinter | None = None,
        enable_stdin: bool = True,
    ) -> None:
        self._settings = settings
        if echo_guard_mode is not None:
            self._settings.audio.echo_guard_mode = echo_guard_mode
        elif half_duplex:
            self._settings.audio.echo_guard_mode = "half_duplex"

        self._bus = event_bus or EventBus()
        self._engine = engine or GeminiLiveEngine(settings, event_bus=self._bus)
        self._capture = capture or AudioCapture(settings.audio, event_bus=self._bus)
        self._playback = playback or AudioPlayback(settings.audio, event_bus=self._bus)

        self._text_only = text_only
        self._start_sleeping = start_sleeping
        self._enable_vision = enable_vision
        self._printer = printer or print
        self._enable_stdin = enable_stdin

        self._manager = session_manager or SessionManager(
            settings=settings,
            event_bus=self._bus,
            engine=self._engine,
            capture=self._capture,
            playback=self._playback,
            vad=vad,
            wake_detector=wake_detector,
            start_offline=start_offline,
            text_only=text_only,
            metrics_callback=self._on_turn_metrics,
        )

        self._running = False
        self._stop_event: asyncio.Event | None = None
        self._cmd_queue: asyncio.Queue[str] | None = None
        self._subscriptions: list[Subscription] = []
        self._active_stream_speaker: str | None = None
        self._cli_client: object | None = None
        self._cli_dispatcher: object | None = None

    async def _ensure_control_dispatcher(self) -> object:
        """Lazily attach an in-process ControlClient + CliControlDispatcher for all domains."""
        if self._cli_dispatcher is not None:
            return self._cli_dispatcher
        from jarvis.cli.client import ControlClient
        from jarvis.cli.dispatcher import CliControlDispatcher
        from jarvis.web.server import WebControlServer

        srv = self._manager.web_server or WebControlServer(self._manager, record_runtime_file=False)
        client = ControlClient(
            mode="standalone",
            web_server=srv,
            serve_web=False,
            enable_telemetry_loop=False,
        )
        await client.open()
        dispatcher = CliControlDispatcher(client, printer=self._printer)
        self._cli_client = client
        self._cli_dispatcher = dispatcher
        return dispatcher

    @property
    def session_manager(self) -> SessionManager:
        """Expose underlying SessionManager."""
        return self._manager

    @property
    def state(self) -> AssistantState:
        """Return current assistant lifecycle state."""
        return self._manager.state

    @property
    def muted(self) -> bool:
        """Return True when microphone forwarding is muted."""
        return self._manager.muted

    @property
    def half_duplex(self) -> bool:
        """Return True when EchoGuard is in strict half-duplex mode."""
        return self._manager.echo_guard.mode == "half_duplex"

    def _close_open_transcript_line(self) -> None:
        if self._active_stream_speaker is not None:
            self._printer("")
            self._active_stream_speaker = None

    def _on_state_changed(self, event: AssistantStateChangedEvent) -> None:
        self._close_open_transcript_line()
        reason = f" ({event.reason})" if event.reason else ""
        self._printer(f"[STATE] {event.previous.value} -> {event.current.value}{reason}")

    def _on_wake_word(self, event: WakeWordDetectedEvent) -> None:
        self._close_open_transcript_line()
        self._printer(f"[WAKE] '{event.phrase}' detected (confidence={event.confidence:.2f})")

    def _on_interrupt(self, _event: InterruptPlaybackEvent) -> None:
        self._close_open_transcript_line()
        self._printer("[Barge-in] Playback interrupted.")

    def _on_alert(self, event: SystemAlertEvent) -> None:
        self._close_open_transcript_line()
        self._printer(f"[{event.level.upper()}] {event.message}")

    def _on_transcript(self, event: TranscriptEvent) -> None:
        label = "You" if event.speaker == "user" else "JARVIS"
        if not event.is_final:
            if self._active_stream_speaker != event.speaker:
                self._close_open_transcript_line()
                self._active_stream_speaker = event.speaker
                sys.stdout.write(f"[{label}] ")
            sys.stdout.write(event.text)
            sys.stdout.flush()
            return

        if self._active_stream_speaker == event.speaker:
            sys.stdout.write("\n")
            sys.stdout.flush()
            self._active_stream_speaker = None
        else:
            self._close_open_transcript_line()
            self._printer(f"[{label}] {event.text}")

    def _on_turn_metrics(self, metrics: TurnMetrics) -> None:
        if metrics.ttfa_ms is not None:
            self._close_open_transcript_line()
            self._printer(f"  [Turn #{metrics.turn_index} | TTFA: {metrics.ttfa_ms:.0f} ms]")

    def _on_confirmation_required(self, event: ConfirmationRequiredEvent) -> None:
        self._close_open_transcript_line()
        step_tag = f" STEP {event.step}/{event.total_steps}" if event.total_steps > 1 else ""
        if event.warning_message:
            self._printer(f"[WARNING{step_tag}] {event.warning_message}")
        self._printer(
            f"[APPROVAL REQUIRED{step_tag}] ({event.risk_tier}) {event.summary} | "
            f"Type y/n (/approve, /deny) or say 'yes approve' / 'no cancel' "
            f"({event.timeout_seconds}s timeout)"
        )

    def _on_confirmation_response(self, event: ConfirmationResponseEvent) -> None:
        self._close_open_transcript_line()
        verdict = "APPROVED" if event.approved else "DENIED"
        self._printer(f"[APPROVAL] {verdict} via {event.channel}")

    def _on_tool_requested(self, event: ToolCallRequestedEvent) -> None:
        self._close_open_transcript_line()
        self._printer(f"[TOOL] {event.tool_name} ({event.risk_tier})...")

    def _on_tool_result(self, event: ToolResultEvent) -> None:
        self._close_open_transcript_line()
        status = "OK" if event.success else "BLOCKED/FAILED"
        self._printer(f"[TOOL] {event.tool_name} -> {status}: {event.summary}")

    def _on_reminder_triggered(self, event: ReminderTriggeredEvent) -> None:
        self._close_open_transcript_line()
        self._printer(f"[TIMER/ALARM] {event.kind.upper()} #{event.alert_id}: {event.title}")

    def _on_memory_updated(self, event: MemoryUpdatedEvent) -> None:
        if event.operation in {"consolidate", "delete"}:
            self._close_open_transcript_line()
            self._printer(f"[MEMORY] {event.operation} ({event.count} item(s))")

    def _on_vision_status(self, event: ScreenVisionStatusEvent) -> None:
        self._close_open_transcript_line()
        state = "ON" if event.enabled else "OFF"
        mode = "streaming" if event.streaming else "snapshot"
        reason = f" ({event.reason})" if event.reason else ""
        self._printer(f"[VISION] {state} ({mode}, target={event.target}){reason}")

    def _on_plugins_updated(self, event: PluginsUpdatedEvent) -> None:
        if event.operation == "scan" and not event.error:
            return
        self._close_open_transcript_line()
        target = event.plugin_id or "all"
        if event.error:
            self._printer(f"[PLUGINS] {event.operation} ({target}) error: {event.error}")
        else:
            self._printer(
                f"[PLUGINS] {event.operation} ({target}) -> {event.loaded_count} plugin(s) loaded."
            )

    def _on_mcp_updated(self, event: MCPUpdatedEvent) -> None:
        if event.operation == "scan" and not event.error:
            return
        self._close_open_transcript_line()
        target = event.server_id or "all"
        if event.error:
            self._printer(f"[MCP] {event.operation} ({target}) error: {event.error}")
        else:
            self._printer(
                f"[MCP] {event.operation} ({target}) -> "
                f"{event.connected_count} connected, {event.tool_count} tool(s)."
            )

    def _on_connectors_updated(self, event: ConnectorsUpdatedEvent) -> None:
        target = event.connector_id or "all"
        if event.error:
            self._printer(f"[CONNECTORS] {event.operation} ({target}) error: {event.error}")
        else:
            self._printer(
                f"[CONNECTORS] {event.operation} ({target}) -> {event.tool_count} active tool(s)."
            )

    def _on_workflow_triggered(self, event: WorkflowTriggeredEvent) -> None:
        self._close_open_transcript_line()
        self._printer(
            f"[WORKFLOW] {event.workflow_name} ({event.trigger_source}) -> "
            f"{event.status}: {event.summary}"
        )

    async def handle_line(self, raw_line: str) -> None:
        """Handle a slash command or send typed English/Tamil/Tanglish text."""
        line = raw_line.strip()
        if not line:
            is_active = self._manager.echo_guard.is_playback_active(
                self._playback.ring_buffer.available_bytes
            )
            if raw_line in {"\n", "\r\n"} and is_active:
                await self._manager.stop_speaking()
            return

        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if self._manager.confirmation_broker.has_pending:
            if cmd in {"y", "yes", "/approve"}:
                await self._manager.confirmation_broker.resolve(approved=True, channel="cli")
                return
            if cmd in {"n", "no", "/deny"}:
                await self._manager.confirmation_broker.resolve(approved=False, channel="cli")
                return

        if cmd in {"/quit", "/exit"}:
            self._running = False
            if self._stop_event is not None:
                self._stop_event.set()
            return
        if cmd == "/stop":
            await self._manager.stop_speaking()
            return
        if cmd == "/sleep":
            await self._manager.go_to_sleep(reason="cli_command")
            return
        if cmd == "/wake":
            await self._manager.wake_up(reason="cli_command")
            return
        if cmd == "/offline":
            await self._manager.enter_offline_mode(reason="cli_command", pinned=True)
            return
        if cmd == "/online":
            restored = await self._manager.switch_to_online_mode(reason="cli_command")
            if not restored:
                self._printer("[BRAIN] Cloud unreachable; staying in OFFLINE_MODE.")
            return
        if cmd == "/mute":
            self._manager.muted = True
            self._printer("[MIC] Muted.")
            return
        if cmd == "/unmute":
            self._manager.muted = False
            self._printer("[MIC] Unmuted.")
            return
        if cmd == "/halfduplex":
            next_mode: EchoGuardMode = "full_duplex" if self.half_duplex else "half_duplex"
            self._manager.echo_guard.mode = next_mode
            self._settings.audio.echo_guard_mode = next_mode
            self._printer(f"[AUDIO] EchoGuard mode: {next_mode}")
            return
        if cmd == "/flush":
            await self._manager.active_engine.send_audio_end()
            self._printer("[MIC] Flushed audio turn.")
            return
        if cmd == "/tools":
            tools = self._manager.tool_registry.list_tools()
            self._printer(
                f"Registered tools ({len(tools)}) "
                f"[google_search={self._settings.brain.enable_google_search}]:"
            )
            for t in tools:
                self._printer(f"  - {t.name} ({t.risk_tier.value}): {t.description}")
            return
        if cmd == "/audit":
            entries = self._manager.audit_logger.recent(limit=15)
            if not entries:
                self._printer("Audit log is empty.")
            else:
                self._printer(f"Recent audit entries ({len(entries)}):")
                for entry in entries:
                    self._printer(
                        f"  #{entry.id} [{entry.risk_tier}] {entry.tool_name} "
                        f"-> {entry.decision} ({entry.channel}) [{entry.duration_ms:.1f}ms]: "
                        f"{entry.outcome}"
                    )
            return
        if cmd == "/alerts":
            alerts = self._manager.productivity_store.list_alerts()
            if not alerts:
                self._printer("No active or fired timers/alarms/reminders.")
            else:
                self._printer(f"Alerts ({len(alerts)}):")
                for item in alerts:
                    data = item.to_dict()
                    self._printer(
                        f"  #{item.id} [{item.kind} | {item.status}] "
                        f"{item.title} @ {data['trigger_at_local']}"
                    )
            return
        if cmd == "/notes":
            items = self._manager.productivity_store.list_notes_tasks(include_completed=True)
            if not items:
                self._printer("No saved notes or tasks.")
            else:
                self._printer(f"Notes & tasks ({len(items)}):")
                for item in items:
                    mark = "[x]" if item.completed else "[ ]"
                    self._printer(f"  #{item.id} {mark} ({item.kind}) {item.content}")
            return
        if cmd == "/dismiss":
            target_id = int(arg) if arg.isdigit() else None
            count = self._manager.productivity_store.update_alert_status(
                new_status="dismissed",
                alert_id=target_id,
            )
            self._printer(f"[ALERTS] Dismissed {count} fired alert(s).")
            return
        if cmd == "/incognito":
            choice = arg.lower()
            if choice in {"on", "true", "1"}:
                state = await self._manager.memory_manager.set_incognito(True)
            elif choice in {"off", "false", "0"}:
                state = await self._manager.memory_manager.set_incognito(False)
            elif choice in {"", "toggle"}:
                state = await self._manager.memory_manager.set_incognito(
                    not self._manager.memory_manager.incognito
                )
            else:
                self._printer("[MEMORY] Usage: /incognito [on|off|toggle]")
                return
            label = "ON (read-only)" if state else "OFF (saving)"
            self._printer(f"[MEMORY] Incognito mode: {label}")
            return
        if cmd == "/memory":
            if arg:
                matches = await self._manager.memory_manager.recall(arg, limit=8)
                if not matches:
                    self._printer(f"No memory matches for '{arg}'.")
                else:
                    self._printer(f"Memory recall ({len(matches)} matches):")
                    for m in matches:
                        self._printer(
                            f"  [{m.source_type}#{m.record_id} score={m.score:.4f}] {m.text}"
                        )
            else:
                facts, episodes = self._manager.memory_manager.list_overview()
                incog = "ON" if self._manager.memory_manager.incognito else "OFF"
                self._printer(
                    f"Memory overview [incognito={incog}, facts={len(facts)}, "
                    f"episodes={len(episodes)}]:"
                )
                for f in facts[:10]:
                    self._printer(f"  Fact #{f.id} [{f.category}] {f.key}: {f.value}")
                for ep in episodes[:5]:
                    self._printer(f"  Episode #{ep.id}: {ep.summary}")
            return
        if cmd == "/forget":
            if not arg:
                self._printer("[MEMORY] Usage: /forget <fact_key or query>")
                return
            outcome = await self._manager.memory_manager.forget(query=arg)
            self._printer(f"[MEMORY] Forgot {outcome.get('deleted_count', 0)} item(s).")
            return
        if cmd == "/consolidate":
            payload = await self._manager.memory_manager.consolidate_session()
            if payload is None:
                self._printer("[MEMORY] Nothing consolidated (incognito or <2 turns).")
            else:
                self._printer(
                    f"[MEMORY] Consolidated {len(payload.facts)} fact(s): {payload.episode_summary}"
                )
            return
        if cmd == "/vision":
            await self._handle_vision_command(arg)
            return
        if cmd == "/plugins":
            await self._handle_plugins_command(arg)
            return
        if cmd == "/mcp":
            await self._handle_mcp_command(arg)
            return
        if cmd == "/gallery":
            await self._handle_gallery_command(arg)
            return
        if cmd == "/rest":
            await self._handle_rest_command(arg)
            return
        if cmd == "/workflows":
            await self._handle_workflows_command(arg)
            return
        if cmd == "/browser":
            st = self._manager.browser_manager.status()
            self._printer(
                f"[BROWSER] enabled={st['enabled']} port={st['cdp_port']} "
                f"headless={st['headless']} running={st['managed_process_running']} "
                f"playwright={st['playwright_available']} profile={st['profile_dir']}"
            )
            return
        if cmd == "/lang":
            mode = arg.lower()
            if mode not in {"adaptive", "english", "tamil"}:
                self._printer("[LANG] Usage: /lang <adaptive|english|tamil> (tamil = Tanglish)")
                return
            await self._manager.update_language_mode(mode)
            label = "tamil (Tanglish)" if mode == "tamil" else mode
            self._printer(f"[LANG] Language mode switched live to: {label}")
            return
        if cmd == "/voice":
            if not arg:
                self._printer(f"[VOICE] Active voice: {self._settings.brain.voice_name}")
                return
            self._settings.brain.voice_name = arg
            self._printer(f"[VOICE] Reconnecting with voice '{arg}'...")
            await self._manager.reconnect_with_updated_config()
            self._printer(f"[VOICE] Switched to '{arg}'.")
            return
        if cmd == "/thinking":
            level = arg.lower()
            if level not in {"minimal", "low", "medium", "high"}:
                self._printer("[THINKING] Usage: /thinking <minimal|low|medium|high>")
                return
            self._settings.brain.thinking_level = level  # type: ignore[assignment]
            self._printer(f"[THINKING] Reconnecting with thinking_level='{level}'...")
            await self._manager.reconnect_with_updated_config()
            self._printer(f"[THINKING] Switched to '{level}'.")
            return
        if cmd == "/help":
            self._printer(
                "Commands: /status, /session, /pc, /files, /browser, /gmail, /calendar, "
                "/drive, /tasks, /tool, /security, /audit, /settings, /secrets, /tools, "
                "/plugins [list|enable|disable|reload|tier], "
                "/mcp [list|add|enable|disable|reconnect|remove|tier], "
                "/gallery [list|enable|disable|install], /rest [list|toggle|remove], "
                "/workflows [list|templates|install|enable|disable|run|remove|history], "
                "/alerts, /notes, /dismiss [id], "
                "/memory [query], /incognito [on|off], /forget <query>, /consolidate, "
                "/vision [on [target]|off|snap [target]|target <name>], "
                "/rag, /logs, /approve (y), /deny (n), /sleep, /wake, /offline, /online, "
                "/stop (or Enter while speaking), "
                "/lang <adaptive|english|tamil> (tamil=Tanglish), /voice <id>, "
                "/thinking <minimal|low|medium|high>, /mute, /unmute, /halfduplex, "
                "/flush, /quit\n"
                "Tip: Any full CLI control group also works with `/`, e.g. `/pc volume 40` "
                "or `/gmail list --limit 5`."
            )
            return

        from jarvis.cli.dispatcher import CliControlDispatcher
        from jarvis.cli.parser import CONTROL_GROUPS

        bare_cmd = cmd[1:] if cmd.startswith("/") else ""
        if bare_cmd in CONTROL_GROUPS or bare_cmd in {"tools", "confirmations"}:
            disp = await self._ensure_control_dispatcher()
            if not isinstance(disp, CliControlDispatcher):
                raise TypeError("Unexpected control dispatcher instance.")
            await disp.dispatch_line(line)
            return

        await self._manager.send_text(line)

    async def _handle_vision_command(self, arg: str) -> None:
        vc = self._manager.vision_controller
        if not arg:
            st = vc.stats
            self._printer(
                f"[VISION] enabled={st['enabled']}, streaming={st['streaming']}, "
                f"target={st['target']}, sent={st['frames_sent']}, "
                f"skipped_static={st['frames_skipped_static']}, "
                f"skipped_sensitive={st['frames_skipped_sensitive']}"
            )
            return

        parts = arg.split(maxsplit=1)
        sub = parts[0].lower()
        sub_arg = parts[1].strip() if len(parts) > 1 else None

        if sub == "on":
            try:
                await vc.enable(target=sub_arg, streaming=True, reason="cli_command")
            except ValueError as exc:
                self._printer(f"[VISION] {exc}")
            return
        if sub == "off":
            await vc.disable(reason="cli_command")
            return
        if sub == "target":
            if not sub_arg:
                self._printer("[VISION] Usage: /vision target <primary|active_window|window:NAME>")
                return
            try:
                await vc.set_target(sub_arg)
            except ValueError as exc:
                self._printer(f"[VISION] {exc}")
            return
        if sub == "snap":
            if not vc.enabled:
                try:
                    await vc.enable(target=sub_arg, streaming=False, reason="cli_snap")
                except ValueError as exc:
                    self._printer(f"[VISION] {exc}")
                    return
            outcome = await vc.capture_and_send(target_override=sub_arg, force=True)
            if outcome.status == "captured":
                self._printer(
                    f"[VISION] Snapshot sent ({outcome.target}, "
                    f"{outcome.width}x{outcome.height}, {len(outcome.jpeg_bytes or b'')} bytes)."
                )
            else:
                self._printer(
                    f"[VISION] Snapshot skipped/failed ({outcome.status}): {outcome.reason}"
                )
            return

        self._printer("[VISION] Usage: /vision [on [target] | off | snap [target] | target <name>]")

    async def _handle_plugins_command(self, arg: str) -> None:
        pm = self._manager.plugin_manager
        parts = arg.split()
        sub = parts[0].lower() if parts else "list"

        if sub == "list":
            records = await pm.scan()
            if not records:
                self._printer(f"[PLUGINS] No plugins found in {pm.plugins_dir}")
                return
            self._printer(f"[PLUGINS] {len(records)} discovered ({pm.loaded_count()} loaded):")
            for rec in records:
                tool_names = ", ".join(t["name"] for t in rec.tools) or "none"
                err = f" | ERROR: {rec.error}" if rec.error else ""
                self._printer(
                    f"  - {rec.plugin_id} v{rec.version} [{rec.status}, tier={rec.effective_tier}, "
                    f"override={rec.tier_override}] tools=[{tool_names}]{err}"
                )
            return

        if sub == "enable" and len(parts) >= 2:
            try:
                rec = await pm.enable_plugin(parts[1])
                self._printer(
                    f"[PLUGINS] '{rec.plugin_id}' status={rec.status}"
                    + (f" ({rec.error})" if rec.error else "")
                )
            except KeyError as exc:
                self._printer(f"[PLUGINS] {exc}")
            return

        if sub == "disable" and len(parts) >= 2:
            rec = await pm.disable_plugin(parts[1])
            self._printer(f"[PLUGINS] '{rec.plugin_id}' disabled.")
            return

        if sub == "reload":
            if len(parts) >= 2:
                try:
                    rec = await pm.reload_plugin(parts[1])
                    self._printer(
                        f"[PLUGINS] Reloaded '{rec.plugin_id}' -> {rec.status}"
                        + (f" ({rec.error})" if rec.error else "")
                    )
                except KeyError as exc:
                    self._printer(f"[PLUGINS] {exc}")
            else:
                records = await pm.reload_all()
                loaded_total = sum(1 for r in records if r.status == "loaded")
                self._printer(f"[PLUGINS] Reloaded all ({loaded_total} loaded).")
            return

        if sub == "tier" and len(parts) >= 3:
            try:
                rec = await pm.set_tier_override(parts[1], parts[2])
                self._printer(
                    f"[PLUGINS] '{rec.plugin_id}' override={rec.tier_override}, "
                    f"effective={rec.effective_tier}"
                )
            except (KeyError, ValueError) as exc:
                self._printer(f"[PLUGINS] {exc}")
            return

        self._printer(
            "[PLUGINS] Usage: /plugins [list | enable <id> | disable <id> | "
            "reload [id] | tier <id> <default|safe|confirm|restricted>]"
        )

    async def _handle_gallery_command(self, arg: str) -> None:
        cm = self._manager.connector_manager
        parts = arg.split()
        sub = parts[0].lower() if parts else "list"
        if sub == "list":
            rows = cm.list_gallery_statuses()
            self._printer(f"[GALLERY] {len(rows)} presets:")
            for r in rows:
                state = "enabled" if r["enabled"] else "off"
                self._printer(
                    f"  - {r['id']} ({r['kind']}/{r['category']}) [{state}, "
                    f"configured={r['configured']}, tools={r['tool_count']}]"
                )
            return
        if sub == "enable" and len(parts) >= 2:
            try:
                res = await cm.toggle_gallery_preset(parts[1], True)
                self._printer(
                    f"[GALLERY] '{res['id']}' enabled={res['enabled']} tools={res['tool_count']}"
                )
            except Exception as exc:
                self._printer(f"[GALLERY] {exc}")
            return
        if sub == "disable" and len(parts) >= 2:
            try:
                res = await cm.toggle_gallery_preset(parts[1], False)
                self._printer(f"[GALLERY] '{res['id']}' enabled={res['enabled']}")
            except Exception as exc:
                self._printer(f"[GALLERY] {exc}")
            return
        if sub == "install" and len(parts) >= 2:
            try:
                res = await cm.install_mcp_preset(parts[1])
                self._printer(
                    f"[GALLERY] Installed MCP preset '{res['id']}' status={res['mcp_status']}"
                )
            except Exception as exc:
                self._printer(f"[GALLERY] {exc}")
            return
        self._printer(
            "[GALLERY] Usage: /gallery [list | enable <id> | disable <id> | install <id>]"
        )

    async def _handle_rest_command(self, arg: str) -> None:
        cm = self._manager.connector_manager
        parts = arg.split()
        sub = parts[0].lower() if parts else "list"
        if sub == "list":
            records = cm.list_custom_connectors()
            if not records:
                self._printer("[REST] No custom REST connectors configured.")
                return
            self._printer(f"[REST] {len(records)} custom connector(s):")
            for r in records:
                self._printer(
                    f"  - {r.id} ({r.name}) enabled={r.enabled} allow_local={r.allow_local} "
                    f"base={r.base_url} tools={list(r.tool_names)}"
                )
            return
        if sub == "toggle" and len(parts) >= 3:
            en = parts[2].lower() in {"on", "true", "1", "enable"}
            try:
                rec = await cm.toggle_custom_connector(parts[1], en)
                self._printer(
                    f"[REST] '{rec.id}' enabled={rec.enabled} tools={list(rec.tool_names)}"
                )
            except Exception as exc:
                self._printer(f"[REST] {exc}")
            return
        if sub == "remove" and len(parts) >= 2:
            removed = await cm.remove_custom_connector(parts[1])
            self._printer(f"[REST] Remove '{parts[1]}': {removed}")
            return
        self._printer("[REST] Usage: /rest [list | toggle <id> <on|off> | remove <id>]")

    async def _handle_workflows_command(self, arg: str) -> None:
        we = self._manager.workflow_engine
        parts = arg.split()
        sub = parts[0].lower() if parts else "list"
        if sub == "list":
            items = we.list_workflows()
            if not items:
                self._printer("[WORKFLOWS] No workflows configured. Run `/workflows templates`.")
                return
            self._printer(f"[WORKFLOWS] {len(items)} workflow(s) ({we.enabled_count()} active):")
            for w in items:
                state = "ON" if w.enabled else "OFF"
                self._printer(
                    f"  - {w.id} ({w.name}) [{state}, next={w.next_run_local}, "
                    f"last={w.last_status}] {w.trigger_summary}"
                )
            return
        if sub == "templates":
            tpls = we.list_templates()
            self._printer(f"[WORKFLOWS] {len(tpls)} starter templates:")
            for t in tpls:
                self._printer(f"  - {t.id} [{t.category}]: {t.description}")
            return
        if sub == "install" and len(parts) >= 2:
            try:
                snap = await we.install_template(parts[1], enabled=True)
                self._printer(
                    f"[WORKFLOWS] Installed '{snap.id}' "
                    f"(enabled={snap.enabled}, next={snap.next_run_local})."
                )
            except Exception as exc:
                self._printer(f"[WORKFLOWS] {exc}")
            return
        if sub in {"enable", "disable"} and len(parts) >= 2:
            try:
                snap = await we.toggle_workflow(parts[1], sub == "enable")
                self._printer(
                    f"[WORKFLOWS] '{snap.id}' enabled={snap.enabled} next={snap.next_run_local}"
                )
            except Exception as exc:
                self._printer(f"[WORKFLOWS] {exc}")
            return
        if sub == "run" and len(parts) >= 2:
            try:
                rec = await we.run_now(parts[1])
                self._printer(
                    f"[WORKFLOWS] Run #{rec.id} {rec.workflow_id} -> {rec.status}: {rec.summary}"
                )
            except Exception as exc:
                self._printer(f"[WORKFLOWS] {exc}")
            return
        if sub == "remove" and len(parts) >= 2:
            ok = await we.remove_workflow(parts[1])
            self._printer(f"[WORKFLOWS] Remove '{parts[1]}': {ok}")
            return
        if sub == "history":
            wf_filter = parts[1] if len(parts) >= 2 else None
            runs = we.recent_runs(workflow_id=wf_filter, limit=15)
            if not runs:
                self._printer("[WORKFLOWS] No workflow runs recorded yet.")
                return
            for r in runs:
                self._printer(
                    f"  #{r.id} [{r.status}] {r.workflow_id} ({r.trigger_source}): {r.summary}"
                )
            return
        self._printer(
            "[WORKFLOWS] Usage: /workflows [list | templates | install <id> | "
            "enable <id> | disable <id> | run <id> | remove <id> | history [id]]"
        )

    async def _handle_mcp_command(self, arg: str) -> None:
        mm = self._manager.mcp_manager
        try:
            parts = shlex.split(arg) if arg else []
        except ValueError as exc:
            self._printer(f"[MCP] Invalid arguments: {exc}")
            return
        sub = parts[0].lower() if parts else "list"

        if sub == "list":
            records = await mm.scan()
            if not records:
                self._printer(f"[MCP] No MCP servers configured ({mm.config_path}).")
                return
            self._printer(
                f"[MCP] {len(records)} server(s) ({mm.connected_count()} connected, "
                f"{mm.registered_tool_count()} tools):"
            )
            for rec in records:
                err = f" | ERROR: {rec.error}" if rec.error else ""
                self._printer(
                    f"  - {rec.server_id} [{rec.transport} | {rec.status} | "
                    f"tier={rec.risk_tier}] tools={rec.tool_count} ({rec.endpoint_summary}){err}"
                )
            return

        if sub == "add" and len(parts) >= 4:
            sid = parts[1]
            transport = parts[2].lower()
            try:
                if transport == "stdio":
                    cfg = MCPServerConfig(
                        id=sid,
                        transport="stdio",
                        command=parts[3],
                        args=parts[4:],
                        enabled=True,
                    )
                elif transport in {"http", "streamable-http"}:
                    cfg = MCPServerConfig(
                        id=sid,
                        transport="streamable-http",
                        url=parts[3],
                        enabled=True,
                    )
                else:
                    self._printer("[MCP] Transport must be 'stdio' or 'http'.")
                    return
                rec = await mm.add_or_update_server(cfg)
                self._printer(
                    f"[MCP] Added '{rec.server_id}' ({rec.status}, {rec.tool_count} tool(s))"
                    + (f" err={rec.error}" if rec.error else "")
                )
            except Exception as exc:
                self._printer(f"[MCP] Add failed: {exc}")
            return

        if sub == "enable" and len(parts) >= 2:
            try:
                rec = await mm.enable_server(parts[1])
                self._printer(f"[MCP] '{rec.server_id}' status={rec.status} tools={rec.tool_count}")
            except KeyError as exc:
                self._printer(f"[MCP] {exc}")
            return

        if sub == "disable" and len(parts) >= 2:
            try:
                rec = await mm.disable_server(parts[1])
                self._printer(f"[MCP] '{rec.server_id}' disabled.")
            except KeyError as exc:
                self._printer(f"[MCP] {exc}")
            return

        if sub == "reconnect" and len(parts) >= 2:
            try:
                rec = await mm.reconnect_server(parts[1])
                self._printer(f"[MCP] '{rec.server_id}' status={rec.status} tools={rec.tool_count}")
            except KeyError as exc:
                self._printer(f"[MCP] {exc}")
            return

        if sub == "reload":
            records = await mm.reload_all()
            self._printer(f"[MCP] Reloaded {len(records)} server(s).")
            return

        if sub == "remove" and len(parts) >= 2:
            removed = await mm.remove_server(parts[1])
            self._printer(
                f"[MCP] Removed '{parts[1]}'." if removed else f"[MCP] '{parts[1]}' not found."
            )
            return

        if sub == "tier" and len(parts) >= 3:
            try:
                rec = await mm.set_server_tier(parts[1], parts[2])
                self._printer(f"[MCP] '{rec.server_id}' risk_tier={rec.risk_tier}")
            except (KeyError, ValueError) as exc:
                self._printer(f"[MCP] {exc}")
            return

        self._printer(
            "[MCP] Usage: /mcp [list | add <id> stdio <cmd> [args...] | add <id> http <url> | "
            "enable <id> | disable <id> | reconnect <id> | reload | remove <id> | "
            "tier <id> <safe|confirm|restricted>]"
        )

    async def _command_loop(self) -> None:
        if self._cmd_queue is None:
            raise RuntimeError("LiveVoiceCLI command queue is not initialized.")
        while self._running:
            line = await self._cmd_queue.get()
            if not self._running:
                break
            await self.handle_line(line)

    def _start_stdin_thread(self, loop: asyncio.AbstractEventLoop) -> threading.Thread:
        if hasattr(sys.stdin, "reconfigure"):
            with contextlib.suppress(Exception):
                sys.stdin.reconfigure(encoding="utf-8", errors="replace")

        def _reader() -> None:
            while self._running:
                try:
                    line = sys.stdin.readline()
                except Exception:
                    break
                if not line:
                    if self._cmd_queue is not None and not loop.is_closed():
                        loop.call_soon_threadsafe(self._cmd_queue.put_nowait, "/quit")
                    break
                if self._cmd_queue is not None and not loop.is_closed():
                    loop.call_soon_threadsafe(self._cmd_queue.put_nowait, line)

        thread = threading.Thread(target=_reader, name="jarvis-stdin", daemon=True)
        thread.start()
        return thread

    async def run(self) -> int:
        """Start SessionManager, print live status, and run until /quit or Ctrl+C."""
        if hasattr(sys.stdout, "reconfigure"):
            with contextlib.suppress(Exception):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")

        loop = asyncio.get_running_loop()
        self._running = True
        self._stop_event = asyncio.Event()
        self._cmd_queue = asyncio.Queue()

        self._subscriptions = [
            self._bus.subscribe(AssistantStateChangedEvent, self._on_state_changed),
            self._bus.subscribe(WakeWordDetectedEvent, self._on_wake_word),
            self._bus.subscribe(TranscriptEvent, self._on_transcript),
            self._bus.subscribe(SystemAlertEvent, self._on_alert),
            self._bus.subscribe(InterruptPlaybackEvent, self._on_interrupt),
            self._bus.subscribe(ConfirmationRequiredEvent, self._on_confirmation_required),
            self._bus.subscribe(ConfirmationResponseEvent, self._on_confirmation_response),
            self._bus.subscribe(ToolCallRequestedEvent, self._on_tool_requested),
            self._bus.subscribe(ToolResultEvent, self._on_tool_result),
            self._bus.subscribe(ReminderTriggeredEvent, self._on_reminder_triggered),
            self._bus.subscribe(MemoryUpdatedEvent, self._on_memory_updated),
            self._bus.subscribe(ScreenVisionStatusEvent, self._on_vision_status),
            self._bus.subscribe(PluginsUpdatedEvent, self._on_plugins_updated),
            self._bus.subscribe(MCPUpdatedEvent, self._on_mcp_updated),
            self._bus.subscribe(ConnectorsUpdatedEvent, self._on_connectors_updated),
            self._bus.subscribe(WorkflowTriggeredEvent, self._on_workflow_triggered),
        ]

        cmd_task: asyncio.Task[None] | None = None
        try:
            await self._manager.start(start_sleeping=self._start_sleeping)
            if self._enable_vision and self.state != AssistantState.SLEEPING:
                await self._manager.vision_controller.enable(
                    target=self._settings.vision.default_target,
                    streaming=True,
                    reason="cli_flag",
                )
            voice_label = self._settings.brain.voice_name or "default"
            mode_label = "text-only" if self._text_only else self._manager.echo_guard.mode
            self._printer(
                f"JARVIS Live CLI ready ({self._settings.brain.model}, voice={voice_label}, "
                f"state={self.state.value}, echo_guard={mode_label}). Type /help for commands."
            )
            if self._enable_stdin:
                self._start_stdin_thread(loop)
            cmd_task = asyncio.create_task(self._command_loop())
            await self._stop_event.wait()
            return 0
        finally:
            self._running = False
            if cmd_task is not None:
                cmd_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await cmd_task
            await self._manager.stop()
            if self._cli_client is not None:
                with contextlib.suppress(Exception):
                    await self._cli_client.close()  # type: ignore[attr-defined]
                self._cli_client = None
                self._cli_dispatcher = None
            for sub in self._subscriptions:
                sub.unsubscribe()
            self._subscriptions.clear()
            self._close_open_transcript_line()
            logger.info("live_cli_exited")
