"""CLI entry point for JARVIS (Inch 1 foundation & diagnostics)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import shutil
import sys
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import httpx

from jarvis import __version__
from jarvis.audio import (
    AudioCapture,
    AudioDeviceInfo,
    AudioPlayback,
    EchoGuardMode,
    bytes_to_int16,
    compute_rms,
    generate_tone_pcm16,
    list_audio_devices,
    resample_pcm16,
)
from jarvis.brain import (
    GeminiLiveEngine,
    SessionManager,
    format_voices_table,
    list_prebuilt_voices,
)
from jarvis.cli import (
    build_control_global_parent,
    register_control_subparsers,
    run_cli_command,
    run_cli_shell,
)
from jarvis.config import configure_logging, get_logger, load_settings
from jarvis.config.settings import JarvisSettings, describe_gemini_key_source
from jarvis.core import EventBus, SystemStartedEvent
from jarvis.core.events import AssistantState
from jarvis.core.live_cli import LiveVoiceCLI
from jarvis.onboarding import ensure_orb_icon
from jarvis.tools.builtin.files_clipboard import WindowsClipboardBackend
from jarvis.tray import Win32TrayDaemon
from jarvis.web import launch_control_panel_window


@dataclass(frozen=True)
class EnvCheckReport:
    """Structured diagnostic summary produced by --check-env."""

    python_version: str
    python_ok: bool
    jarvis_home: str
    free_disk_gb: float
    gemini_key_set: bool
    ffmpeg_found: bool
    ollama_found: bool
    event_bus_ok: bool
    log_file: str
    cache_vars: dict[str, str]
    gemini_key_source: str = "missing"
    gemini_key_conflict: bool = False
    ollama_reachable: bool = False
    ollama_model_ready: bool = False
    ollama_model: str = "qwen2.5:3b"


async def _smoke_check_event_bus() -> bool:
    bus = EventBus()
    received: list[str] = []

    def _on_start(event: SystemStartedEvent) -> None:
        received.append(event.version)

    sub = bus.subscribe(SystemStartedEvent, _on_start)
    await bus.publish(SystemStartedEvent(version=__version__, source="check_env"))
    sub.unsubscribe()
    return received == [__version__]


def _probe_ollama_status(base_url: str, target_model: str) -> tuple[bool, bool]:
    """Check whether local Ollama daemon is responding and target_model is pulled."""
    try:
        resp = httpx.get(
            f"{base_url.rstrip('/')}/api/tags",
            timeout=httpx.Timeout(0.8),
        )
        if resp.status_code >= 400:
            return False, False
        payload = resp.json()
        models = payload.get("models") or []
        names = {str(m.get("name") or "").strip().lower() for m in models if isinstance(m, dict)}
        want = target_model.strip().lower()
        ready = want in names or any(name.startswith(f"{want}:") for name in names)
        return True, ready
    except Exception:
        return False, False


def run_env_check(settings: JarvisSettings | None = None) -> EnvCheckReport:
    """Execute Inch 1 environment, path anchoring, secret, and EventBus checks."""
    cfg = settings or load_settings()
    log_file = configure_logging(cfg.logs_path, level=cfg.effective_log_level)
    logger = get_logger("jarvis.main")

    usage = shutil.disk_usage(cfg.jarvis_home)
    free_gb = usage.free / (1024**3)
    python_ok = sys.version_info >= (3, 11)
    event_bus_ok = asyncio.run(_smoke_check_event_bus())

    cache_vars = {
        key: os.environ.get(key, "")
        for key in (
            "HF_HOME",
            "TORCH_HOME",
            "FASTEMBED_CACHE_PATH",
            "OPENWAKEWORD_CACHE_DIR",
        )
    }

    key_source, key_conflict = describe_gemini_key_source(
        cfg.env_file_path, dpapi_path=cfg.secrets_dpapi_path
    )
    ollama_found = shutil.which("ollama") is not None
    ollama_reachable, ollama_model_ready = _probe_ollama_status(
        cfg.offline.ollama_base_url,
        cfg.offline.ollama_model,
    )

    report = EnvCheckReport(
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        python_ok=python_ok,
        jarvis_home=str(cfg.jarvis_home),
        free_disk_gb=round(free_gb, 1),
        gemini_key_set=cfg.has_gemini_api_key,
        gemini_key_source=key_source,
        gemini_key_conflict=key_conflict,
        ffmpeg_found=shutil.which("ffmpeg") is not None,
        ollama_found=ollama_found,
        ollama_reachable=ollama_reachable,
        ollama_model_ready=ollama_model_ready,
        ollama_model=cfg.offline.ollama_model,
        event_bus_ok=event_bus_ok,
        log_file=str(log_file),
        cache_vars=cache_vars,
    )

    logger.info(
        "env_check_completed",
        python_version=report.python_version,
        jarvis_home=report.jarvis_home,
        free_disk_gb=report.free_disk_gb,
        gemini_key_set=report.gemini_key_set,
        gemini_key_source=report.gemini_key_source,
        gemini_key_conflict=report.gemini_key_conflict,
        event_bus_ok=report.event_bus_ok,
    )
    return report


def format_env_report(report: EnvCheckReport) -> str:
    """Format diagnostic report without leaking sensitive values."""
    py_status = "OK" if report.python_ok else "FAIL >=3.11"
    if not report.gemini_key_set:
        key_line = "MISSING"
    else:
        source_labels = {
            "dotenv": ".env",
            "dpapi": "Windows DPAPI encrypted",
            "os_env": "os_env",
            "both_match": ".env + os_env",
        }
        src_txt = source_labels.get(report.gemini_key_source, report.gemini_key_source)
        conflict_txt = "; overrides differing os_env" if report.gemini_key_conflict else ""
        key_line = f"SET (redacted) [{src_txt}{conflict_txt}]"
    if not report.ollama_found:
        ollama_line = "NOT FOUND"
    elif report.ollama_reachable and report.ollama_model_ready:
        ollama_line = f"FOUND (daemon OK, {report.ollama_model} ready)"
    elif report.ollama_reachable:
        ollama_line = f"FOUND (daemon OK, {report.ollama_model} not pulled)"
    else:
        ollama_line = "FOUND (daemon not running)"

    lines = [
        f"JARVIS v{__version__} - Inch 1 Environment Check",
        f"  Python          : {report.python_version} ({py_status})",
        f"  JARVIS_HOME     : {report.jarvis_home} ({report.free_disk_gb:.1f} GB free)",
        f"  Log file        : {report.log_file}",
        f"  GEMINI_API_KEY  : {key_line}",
        f"  ffmpeg          : {'FOUND' if report.ffmpeg_found else 'NOT FOUND'}",
        f"  ollama          : {ollama_line}",
        f"  EventBus smoke  : {'OK' if report.event_bus_ok else 'FAIL'}",
        "  Cache Anchors   :",
    ]
    for k, v in report.cache_vars.items():
        lines.append(f"    {k}={v}")
    return "\n".join(lines)


def format_audio_devices(devices: Sequence[AudioDeviceInfo]) -> str:
    """Format PortAudio input/output endpoints for terminal inspection."""
    if not devices:
        return "No audio devices detected."
    lines = ["Index | Dir     | Ch (I/O) | DefaultHz | HostAPI                  | Name"]
    lines.append("-" * 92)
    for dev in devices:
        flags = []
        if dev.is_default_input:
            flags.append("*IN")
        if dev.is_default_output:
            flags.append("*OUT")
        direction = (
            "IN/OUT"
            if (dev.max_input_channels > 0 and dev.max_output_channels > 0)
            else ("IN" if dev.max_input_channels > 0 else "OUT")
        )
        suffix = f" [{' '.join(flags)}]" if flags else ""
        ch_col = f"{dev.max_input_channels:2d}/{dev.max_output_channels:<5d}"
        lines.append(
            f"{dev.index:5d} | {direction:<7} | {ch_col} "
            f"| {dev.default_samplerate:9d} | {dev.hostapi[:24]:<24} | {dev.name}{suffix}"
        )
    return "\n".join(lines)


async def run_audio_smoke(
    settings: JarvisSettings | None = None,
    seconds: float = 3.0,
    tone_only: bool = False,
) -> dict[str, object]:
    """Run live speaker chime and optional mic-to-speaker loopback diagnostic."""
    cfg = settings or load_settings()
    configure_logging(cfg.logs_path, level=cfg.effective_log_level)
    bus = EventBus()

    async with AudioPlayback(cfg.audio, event_bus=bus) as playback:
        chime = generate_tone_pcm16(440.0, 0.14, sample_rate=cfg.audio.output_sample_rate)
        chime += generate_tone_pcm16(659.25, 0.18, sample_rate=cfg.audio.output_sample_rate)
        playback.enqueue(chime)
        async with asyncio.timeout(3.0):
            await playback.drain()

        captured_chunks: list[bytes] = []
        peak_rms = 0.0
        capture_hw: tuple[int, int] | None = None
        capture_name = "skipped"

        if not tone_only and seconds > 0:
            async with AudioCapture(cfg.audio, event_bus=bus) as capture:
                capture_hw = capture.hardware_format
                capture_name = capture.device.name if capture.device else "unknown"
                target_frames = max(1, round((seconds * 1000.0) / cfg.audio.chunk_ms))
                for _ in range(target_frames):
                    frame = None
                    with contextlib.suppress(TimeoutError):
                        async with asyncio.timeout(1.0):
                            frame = await capture.read_frame()
                    if frame is None:
                        continue
                    captured_chunks.append(frame)
                    peak_rms = max(peak_rms, compute_rms(bytes_to_int16(frame)))

            recorded_16k = b"".join(captured_chunks)
            if recorded_16k:
                playback_24k = resample_pcm16(
                    recorded_16k,
                    src_rate=cfg.audio.input_sample_rate,
                    dst_rate=cfg.audio.output_sample_rate,
                    channels=1,
                )
                playback.enqueue(playback_24k)
                async with asyncio.timeout(max(5.0, seconds + 3.0)):
                    await playback.drain()

        return {
            "playback_device": playback.device.name if playback.device else "unknown",
            "playback_hw": playback.hardware_format,
            "capture_device": capture_name,
            "capture_hw": capture_hw,
            "frames_captured": len(captured_chunks),
            "peak_rms": round(peak_rms, 4),
            "underruns": playback.ring_buffer.underrun_count,
            "overflows": playback.ring_buffer.overflow_count,
        }


def build_parser() -> argparse.ArgumentParser:
    """Construct the JARVIS CLI argument parser."""
    parser = argparse.ArgumentParser(prog="jarvis", description="JARVIS Personal AI Assistant")
    parser.add_argument("--version", action="version", version=f"JARVIS {__version__}")
    parser.add_argument(
        "--check-env",
        action="store_true",
        help="Verify Python, D:\\ path anchoring, secrets presence, and EventBus health.",
    )
    parser.add_argument(
        "--list-audio",
        action="store_true",
        help="List all detected audio input/output devices and default rates.",
    )
    parser.add_argument(
        "--audio-smoke",
        action="store_true",
        help="Play a verification chime and test 16 kHz mic capture -> 24 kHz loopback.",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=3.0,
        help="Recording duration in seconds for --audio-smoke (default: 3.0).",
    )
    parser.add_argument(
        "--tone-only",
        action="store_true",
        help="Only play the speaker verification chime during --audio-smoke.",
    )
    parser.add_argument(
        "--live-cli",
        action="store_true",
        help="Start interactive gemini-4-live voice + text conversation CLI.",
    )
    parser.add_argument(
        "--app",
        action="store_true",
        help="Launch calm in-process Qt 6 Native Desktop Control Panel (Ctrl+Shift+J + Tray).",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Launch JARVIS Chamfered Telemetry HUD desktop app (Ctrl+Shift+J + System Tray).",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Launch plain-text interactive JARVIS CLI Control Panel shell.",
    )
    parser.add_argument(
        "--attach",
        action="store_true",
        help="Attach --cli or a subcommand to a running --gui instance via runtime_session.json.",
    )
    parser.add_argument(
        "--attach-url",
        type=str,
        default=None,
        help="Explicit loopback URL (e.g. http://127.0.0.1:8765) for --attach mode.",
    )
    parser.add_argument(
        "--token",
        type=str,
        default=None,
        help="Explicit bearer/launch token for --attach mode.",
    )
    parser.add_argument(
        "--serve-web",
        action="store_true",
        help="Also expose loopback HTTP/WS server when running standalone --cli.",
    )
    parser.add_argument(
        "--mic",
        action="store_true",
        help="Enable live microphone capture and TTS playback in standalone --cli shell.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON instead of plain ASCII tables.",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Disable Windows system tray icon and Ctrl+Shift+J hotkey when running --gui.",
    )
    parser.add_argument(
        "--half-duplex",
        action="store_true",
        help="Pause mic streaming while JARVIS speaks (recommended without headphones).",
    )
    parser.add_argument(
        "--text-only",
        action="store_true",
        help="Disable microphone capture in --live-cli and use typed input with voice output.",
    )
    parser.add_argument(
        "--list-voices",
        action="store_true",
        help="List available Gemini Live preset voices (filter with --voice-lang / --voice-query).",
    )
    parser.add_argument(
        "--voice-lang",
        type=str,
        default=None,
        help="Filter preset voices by BCP-47 language prefix (e.g. ta-IN, en-IN, en-GB).",
    )
    parser.add_argument(
        "--voice-query",
        type=str,
        default=None,
        help="Filter preset voices by keyword (e.g. concierge, advisor, male).",
    )
    parser.add_argument(
        "--voice",
        type=str,
        default=None,
        help="Override configured Gemini Live preset voice ID for --live-cli.",
    )
    parser.add_argument(
        "--lang",
        choices=["adaptive", "english", "tamil"],
        default=None,
        help="Override initial language mode for --live-cli.",
    )
    parser.add_argument(
        "--thinking",
        choices=["minimal", "low", "medium", "high"],
        default=None,
        help="Override Gemini 4 Live thinking_level for --live-cli.",
    )
    parser.add_argument(
        "--register",
        choices=["direct", "respectful_tanglish", "casual_buddy", "formal_butler"],
        default=None,
        help="Override persona speaking register for --live-cli.",
    )
    parser.add_argument(
        "--start-sleeping",
        action="store_true",
        help="Launch JARVIS in local SLEEPING mode waiting for 'Hey Jarvis' wake word.",
    )
    parser.add_argument(
        "--echo-guard",
        choices=["full_duplex", "adaptive_vad", "half_duplex"],
        default=None,
        help=(
            "Override EchoGuard mode (half_duplex default for speakers, "
            "full_duplex for headphones)."
        ),
    )
    parser.add_argument(
        "--headphones",
        action="store_true",
        help="Shorthand for --echo-guard full_duplex (hands-free barge-in with headphones).",
    )
    parser.add_argument(
        "--google-search",
        action="store_true",
        help="Enable Gemini native Google Search grounding (requires billed tier).",
    )
    parser.add_argument(
        "--incognito",
        action="store_true",
        help="Start in read-only Incognito memory mode (writes zero turns/facts to disk).",
    )
    parser.add_argument(
        "--vision",
        action="store_true",
        help="Opt into Tier-3 screen vision streaming at startup for --live-cli.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Start pinned in local OFFLINE_MODE (Ollama + local STT/TTS, zero cloud calls).",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")
    register_control_subparsers(subparsers, parents=[build_control_global_parent()])
    return parser


def _apply_live_overrides(cfg: JarvisSettings, args: argparse.Namespace) -> None:
    if args.voice:
        cfg.brain.voice_name = args.voice
    if args.lang:
        cfg.brain.language_mode = args.lang
    if args.thinking:
        cfg.brain.thinking_level = args.thinking
    if args.register:
        cfg.brain.persona_register = args.register
    if args.google_search:
        cfg.brain.enable_google_search = True
    if args.incognito:
        cfg.memory.incognito_default = True


async def run_gui_hud(
    *,
    settings: JarvisSettings,
    half_duplex: bool = False,
    text_only: bool = False,
    start_sleeping: bool | None = None,
    start_offline: bool = False,
    enable_vision: bool = False,
    echo_guard_mode: EchoGuardMode | None = None,
    no_tray: bool = False,
    session_manager: SessionManager | None = None,
    window_launcher: Callable[[str], str] | None = None,
    tray_daemon: Win32TrayDaemon | None = None,
    stop_event: asyncio.Event | None = None,
) -> int:
    """Run JARVIS SessionManager + Chamfered Telemetry HUD app window + Win32 Tray."""
    if echo_guard_mode is not None:
        settings.audio.echo_guard_mode = echo_guard_mode
    elif half_duplex:
        settings.audio.echo_guard_mode = "half_duplex"
    settings.web.enabled = True

    if session_manager is None:
        bus = EventBus()
        engine = GeminiLiveEngine(settings, event_bus=bus)
        capture = AudioCapture(settings.audio, event_bus=bus)
        playback = AudioPlayback(settings.audio, event_bus=bus)
        mgr = SessionManager(
            settings=settings,
            event_bus=bus,
            engine=engine,
            capture=capture,
            playback=playback,
            text_only=text_only,
            start_offline=start_offline,
            enable_web_panel=True,
        )
    else:
        mgr = session_manager

    shutdown_event = stop_event or asyncio.Event()
    loop = asyncio.get_running_loop()
    launcher = window_launcher or launch_control_panel_window
    tray: Win32TrayDaemon | None = None

    await mgr.start(start_sleeping=start_sleeping)
    try:
        if enable_vision:
            await mgr.vision_controller.enable(reason="cli_startup")

        server = mgr.web_server
        launch_url = server.launch_url if server is not None else ""

        def _safe_call(cb: Callable[..., object], *call_args: object) -> None:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(lambda: cb(*call_args))

        _tray_tasks: set[asyncio.Task[object]] = set()

        def _schedule_coro(coro_factory: Callable[[], object]) -> None:
            def _spawn() -> None:
                task = asyncio.create_task(coro_factory())  # type: ignore[arg-type]
                _tray_tasks.add(task)
                task.add_done_callback(_tray_tasks.discard)

            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(_spawn)

        async def _toggle_sleep() -> None:
            if mgr.state == AssistantState.SLEEPING:
                await mgr.wake_up(reason="tray_toggle")
            else:
                await mgr.go_to_sleep(reason="tray_toggle")

        async def _toggle_vision() -> None:
            if mgr.vision_controller.enabled:
                await mgr.vision_controller.disable(reason="tray_toggle")
            else:
                await mgr.vision_controller.enable(reason="tray_toggle")

        def _toggle_mute() -> None:
            mgr.muted = not mgr.muted

        def _copy_url() -> None:
            if launch_url:
                with contextlib.suppress(Exception):
                    WindowsClipboardBackend().write_text(launch_url)

        if tray_daemon is not None:
            tray = tray_daemon
            tray.start()
        elif os.name == "nt" and not no_tray:
            tray = Win32TrayDaemon(
                icon_path=ensure_orb_icon(settings.data_path / "jarvis_orb.ico"),
                hotkey=settings.gui.hotkey,
                on_open_panel=lambda: launch_url and _safe_call(launcher, launch_url),
                on_open_browser=lambda: launch_url and _safe_call(webbrowser.open, launch_url),
                on_copy_url=lambda: _safe_call(_copy_url),
                on_toggle_sleep=lambda: _schedule_coro(_toggle_sleep),
                on_toggle_mute=lambda: _safe_call(_toggle_mute),
                on_toggle_vision=lambda: _schedule_coro(_toggle_vision),
                on_quit=lambda: _safe_call(shutdown_event.set),
            )
            tray.start()

        if launch_url:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(launcher, launch_url)

        if sys.stdout is not None and server is not None:
            with contextlib.suppress(Exception):
                print(f"JARVIS Telemetry HUD : {server.base_url}")
                print(f"Launch URL           : {launch_url}")
                tray_label = (
                    f"{settings.gui.hotkey} + System Tray active"
                    if tray is not None
                    else "Tray disabled (--no-tray)"
                )
                print(f"Controls             : {tray_label}")
                sys.stdout.flush()

        await shutdown_event.wait()
        return 0
    finally:
        if tray is not None:
            tray.stop()
        await mgr.stop()


def run_native_app(
    *,
    settings: JarvisSettings,
    serve_web: bool = False,
    half_duplex: bool = False,
    text_only: bool = False,
    start_sleeping: bool | None = None,
    start_offline: bool = False,
    enable_vision: bool = False,
    echo_guard_mode: EchoGuardMode | None = None,
    no_tray: bool = False,
    argv: Sequence[str] | None = None,
) -> int:
    """Run JARVIS calm Qt 6 Native Desktop Control Panel (`--app`) in-process."""
    from jarvis.native_app import JarvisNativeApp

    if echo_guard_mode is not None:
        settings.audio.echo_guard_mode = echo_guard_mode
    elif half_duplex:
        settings.audio.echo_guard_mode = "half_duplex"

    app = JarvisNativeApp(
        settings=settings,
        serve_web=serve_web,
        text_only=text_only,
        start_sleeping=start_sleeping,
        start_offline=start_offline,
        enable_vision=enable_vision,
        no_tray=no_tray,
    )
    return app.run(argv=argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Main CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.check_env:
        report = run_env_check()
        print(format_env_report(report))
        return 0 if (report.python_ok and report.event_bus_ok) else 1

    if args.list_audio:
        print(format_audio_devices(list_audio_devices()))
        return 0

    if args.audio_smoke:
        summary = asyncio.run(run_audio_smoke(seconds=args.seconds, tone_only=args.tone_only))
        print("JARVIS Audio Smoke Summary:")
        for key, val in summary.items():
            print(f"  {key:<16}: {val}")
        return 0

    if args.list_voices:
        cfg = load_settings(ensure_dirs=False, anchor_caches=False)
        voices = list_prebuilt_voices(
            cfg,
            language_filter=args.voice_lang,
            query=args.voice_query,
        )
        if hasattr(sys.stdout, "reconfigure"):
            with contextlib.suppress(Exception):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print(format_voices_table(voices))
        return 0

    if args.cli:
        cfg = load_settings()
        _apply_live_overrides(cfg, args)
        configure_logging(cfg.logs_path, level=cfg.effective_log_level, console=False)
        echo_mode = args.echo_guard or ("full_duplex" if args.headphones else None)
        try:
            return asyncio.run(
                run_cli_shell(
                    settings=cfg,
                    attach=getattr(args, "attach", False),
                    attach_url=getattr(args, "attach_url", None),
                    token=getattr(args, "token", None),
                    serve_web=getattr(args, "serve_web", False),
                    voice=args.mic and not args.text_only,
                    json_mode=getattr(args, "json", False),
                    half_duplex=args.half_duplex,
                    start_sleeping=True if getattr(args, "start_sleeping", False) else None,
                    start_offline=getattr(args, "offline", False),
                    enable_vision=args.vision,
                    echo_guard_mode=echo_mode,
                )
            )
        except KeyboardInterrupt:
            return 0
        except RuntimeError as exc:
            print(f"JARVIS CLI error: {exc}", file=sys.stderr)
            return 1

    if getattr(args, "command", None):
        cfg = load_settings()
        _apply_live_overrides(cfg, args)
        configure_logging(cfg.logs_path, level=cfg.effective_log_level, console=False)
        try:
            return asyncio.run(run_cli_command(settings=cfg, args=args))
        except KeyboardInterrupt:
            return 1
        except RuntimeError as exc:
            print(f"JARVIS CLI error: {exc}", file=sys.stderr)
            return 1

    if getattr(args, "app", False):
        cfg = load_settings()
        _apply_live_overrides(cfg, args)
        configure_logging(cfg.logs_path, level=cfg.effective_log_level, console=False)
        echo_mode = args.echo_guard or ("full_duplex" if args.headphones else None)
        try:
            return run_native_app(
                settings=cfg,
                serve_web=getattr(args, "serve_web", False),
                half_duplex=args.half_duplex,
                text_only=args.text_only,
                start_sleeping=True if getattr(args, "start_sleeping", False) else None,
                start_offline=getattr(args, "offline", False),
                enable_vision=args.vision,
                echo_guard_mode=echo_mode,
                no_tray=args.no_tray,
            )
        except KeyboardInterrupt:
            return 0
        except RuntimeError as exc:
            print(f"JARVIS Native App error: {exc}", file=sys.stderr)
            return 1

    if args.gui:
        cfg = load_settings()
        _apply_live_overrides(cfg, args)
        configure_logging(cfg.logs_path, level=cfg.effective_log_level, console=False)
        echo_mode = args.echo_guard or ("full_duplex" if args.headphones else None)
        try:
            return asyncio.run(
                run_gui_hud(
                    settings=cfg,
                    half_duplex=args.half_duplex,
                    text_only=args.text_only,
                    start_sleeping=True if args.start_sleeping else None,
                    start_offline=args.offline,
                    enable_vision=args.vision,
                    echo_guard_mode=echo_mode,
                    no_tray=args.no_tray,
                )
            )
        except KeyboardInterrupt:
            if sys.stdout is not None:
                with contextlib.suppress(Exception):
                    print("\nJARVIS HUD stopped.")
            return 0

    if args.live_cli:
        cfg = load_settings()
        _apply_live_overrides(cfg, args)
        configure_logging(cfg.logs_path, level=cfg.effective_log_level, console=False)
        echo_mode = args.echo_guard or ("full_duplex" if args.headphones else None)
        cli = LiveVoiceCLI(
            settings=cfg,
            half_duplex=args.half_duplex,
            text_only=args.text_only,
            start_sleeping=True if args.start_sleeping else None,
            start_offline=args.offline,
            enable_vision=args.vision,
            echo_guard_mode=echo_mode,
        )
        try:
            return asyncio.run(cli.run())
        except KeyboardInterrupt:
            print("\nJARVIS Live CLI stopped.")
            return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
