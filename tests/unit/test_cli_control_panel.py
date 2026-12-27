"""Unit tests for plain-text CLI parser, 25 control domains, --cli shell, and LiveVoiceCLI."""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.cli import CliControlShell, run_cli_command, run_cli_shell
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.core.live_cli import LiveVoiceCLI
from jarvis.main import build_parser
from jarvis.tools.builtin.apps_launcher import RunningWindow, WindowsAppLauncherBackend
from jarvis.tools.builtin.desktop_bridges import MediaSessionStatus, WindowsMediaBackend
from jarvis.tools.builtin.files_clipboard import WindowsClipboardBackend, WindowsFileOpsBackend
from jarvis.tools.builtin.screen_vision import CaptureOutcome
from jarvis.tools.builtin.system_control import WindowsSystemBackend


class _RecordingEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)


def _make_manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SessionManager:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.memory.incognito_default = False
    bus = EventBus()
    return SessionManager(
        settings=settings,
        event_bus=bus,
        engine=_RecordingEngine(),
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=False,
    )


def test_cli_parser_subcommands_global_flags_and_no_tui_flags() -> None:
    parser = build_parser()
    help_txt = parser.format_help()
    assert "--tui" not in help_txt
    assert "--ascii" not in help_txt
    assert "--cli" in help_txt
    assert "--attach" in help_txt
    assert "--mic" in help_txt
    assert "--json" in help_txt

    for flag in ("--tui", "--ascii", "--tray"):
        with pytest.raises(SystemExit):
            parser.parse_args([flag])

    shell_args = parser.parse_args(["--cli", "--attach", "--mic", "--json"])
    assert shell_args.cli is True
    assert shell_args.attach is True
    assert shell_args.mic is True
    assert shell_args.json is True

    # Shared global flags work BOTH before and after subcommands!
    ns_before = parser.parse_args(["--attach", "--json", "pc", "volume", "45"])
    ns_after = parser.parse_args(["pc", "volume", "45", "--attach", "--json"])
    for ns in (ns_before, ns_after):
        assert ns.command == "pc"
        assert ns.cli_action == "volume"
        assert ns.level == 45
        assert ns.attach is True
        assert ns.json is True


async def test_cli_one_shot_commands_plain_ascii_and_json_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    monkeypatch.setattr(WindowsSystemBackend, "get_volume", lambda _self: (42, False))
    monkeypatch.setattr(WindowsSystemBackend, "set_volume", lambda _self, lvl: (int(lvl), False))
    monkeypatch.setattr(WindowsSystemBackend, "get_brightness", lambda _self: 70)
    monkeypatch.setattr(WindowsSystemBackend, "set_brightness", lambda _self, lvl: int(lvl))
    monkeypatch.setattr(
        WindowsMediaBackend,
        "get_status",
        lambda _self: MediaSessionStatus(
            has_session=True,
            app_id="Music.exe",
            title="Track 1",
            artist="Artist",
            playback_status="Playing",
        ),
    )
    monkeypatch.setattr(
        WindowsAppLauncherBackend,
        "list_running_windows",
        lambda _self: [RunningWindow(pid=101, process_name="notepad.exe", title="Notes", hwnd=55)],
    )
    monkeypatch.setattr(
        WindowsAppLauncherBackend,
        "_scan_start_menu",
        lambda _self: {"notepad": tmp_path / "Notepad.lnk"},
    )
    monkeypatch.setattr(WindowsClipboardBackend, "read_text", lambda _self: "clip-sample")

    sample_doc = await asyncio.to_thread(lambda: tmp_path / "note.txt")
    await asyncio.to_thread(sample_doc.write_text, "CLI RAG sample document content.", "utf-8")

    # Prepare synthetic JPEG for `vision snap --save`
    jpg_buf = BytesIO()
    Image.new("RGB", (16, 16), color=(20, 40, 60)).save(jpg_buf, format="JPEG")
    sample_jpg = jpg_buf.getvalue()

    async def _fake_preview(*, target_override: str | None = None) -> CaptureOutcome:
        mgr.vision_controller._last_preview_jpeg = sample_jpg
        mgr.vision_controller._last_preview_meta = {
            "target": target_override or "primary",
            "width": 16,
            "height": 16,
        }
        return CaptureOutcome(
            status="captured", target=target_override or "primary", width=16, height=16
        )

    monkeypatch.setattr(mgr.vision_controller, "capture_preview_now", _fake_preview)

    parser = build_parser()

    async def _run(argv: list[str], inputs: list[str] | None = None) -> tuple[int, str]:
        lines: list[str] = []
        it = iter(inputs or [])
        args = parser.parse_args(argv)
        rc = await run_cli_command(
            settings=mgr.settings,
            args=args,
            session_manager=mgr,
            printer=lines.append,
            input_fn=lambda _p: next(it, ""),
        )
        return rc, "\n".join(lines)

    # Status plain & JSON (verify zero ANSI codes)
    rc, out = await _run(["status"])
    assert rc == 0
    assert "\x1b[" not in out
    assert "JARVIS SYSTEM STATUS" in out

    rc, out_json = await _run(["status", "--json"])
    assert rc == 0
    parsed = json.loads(out_json)
    assert parsed["state"]["tools_count"] >= 40

    # PC, Files, Clipboard, Browser
    assert (await _run(["pc", "status"]))[0] == 0
    rc, out = await _run(["pc", "volume", "60"])
    assert rc == 0 and "60%" in out
    assert (await _run(["pc", "windows"]))[0] == 0
    assert (await _run(["pc", "apps"]))[0] == 0
    assert (await _run(["files", "list"]))[0] == 0
    rc, out = await _run(["files", "read", str(sample_doc)])
    assert rc == 0 and "CLI RAG sample" in out
    rc, out = await _run(["files", "clipboard"])
    assert rc == 0 and "clip-sample" in out
    assert (await _run(["browser", "status"]))[0] == 0

    # Guided Tool Runner (prompts interactively when args omitted) & direct invocation
    rc, out = await _run(["tool", "info", "get_current_time"])
    assert rc == 0 and "get_current_time" in out
    rc, out = await _run(["tool", "run", "get_current_time"])
    assert rc == 0 and "iso_time" in out
    rc, out = await _run(["tool", "run", "get_system_status"], inputs=["true"])
    assert rc == 0 and "cpu" in out.lower()

    # Security Guardrails & Tool Tiers
    assert (await _run(["security", "guardrails"]))[0] == 0
    assert (await _run(["security", "tier", "clipboard", "confirm"]))[0] == 0
    assert (await _run(["security", "reset-tiers"]))[0] == 0
    assert (await _run(["security", "preset", "strict"]))[0] == 0

    # Audit & Settings & Secrets status
    assert (await _run(["audit", "stats"]))[0] == 0
    assert (await _run(["audit", "list", "--limit", "5"]))[0] == 0
    export_file = tmp_path / "audit_out.json"
    rc, _ = await _run(["audit", "export", "--format", "json", "--out", str(export_file)])
    assert rc == 0 and await asyncio.to_thread(export_file.exists)
    rc, _ = await _run(["settings", "set", "brain.language_mode=tamil"])
    assert rc == 0 and mgr.settings.brain.language_mode == "tamil"
    assert (await _run(["settings", "show", "brain"]))[0] == 0
    assert (await _run(["secrets", "status"]))[0] == 0

    # Extensions, Workflows, Alerts, Notes
    assert (await _run(["plugins", "list"]))[0] == 0
    assert (await _run(["mcp", "list"]))[0] == 0
    assert (await _run(["gallery", "list"]))[0] == 0
    assert (await _run(["rest", "list"]))[0] == 0
    assert (await _run(["workflows", "templates"]))[0] == 0
    assert (await _run(["alerts", "timer", "15", "Tea"]))[0] == 0
    assert (await _run(["alerts", "list"]))[0] == 0
    assert (await _run(["notes", "add", "task", "Verify plain CLI"]))[0] == 0
    assert (await _run(["notes", "list"]))[0] == 0

    # Memory, RAG, Vision snap --save, Logs
    assert (await _run(["memory", "remember", "tea", "ginger"]))[0] == 0
    rc, out = await _run(["memory", "search", "ginger"])
    assert rc == 0 and "ginger" in out
    assert (await _run(["rag", "index", str(sample_doc), "--no-recursive"]))[0] == 0
    rc, out = await _run(["rag", "search", "sample document"])
    assert rc == 0 and "note.txt" in out

    snap_out = tmp_path / "snap.jpg"
    assert (await _run(["vision", "on"]))[0] == 0
    rc, out = await _run(["vision", "snap", "--save", str(snap_out)])
    assert rc == 0 and await asyncio.to_thread(snap_out.exists)
    assert (await _run(["vision", "off"]))[0] == 0
    assert (await _run(["logs", "env"]))[0] == 0


async def test_cli_shell_quiet_default_and_tier3_two_step_confirm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    deleted: list[str] = []
    monkeypatch.setattr(
        WindowsFileOpsBackend, "recycle_path", lambda _self, p: deleted.append(str(p))
    )
    victim = await asyncio.to_thread(lambda: tmp_path / "victim.txt")
    await asyncio.to_thread(victim.write_text, "delete test", "utf-8")

    outputs: list[str] = []

    async def _driver(shell: CliControlShell) -> int:
        run_task = asyncio.create_task(shell.run())
        await asyncio.sleep(0.05)

        # Quiet control-first default: sleeping, zero audio mic loop
        assert mgr.state.value == "sleeping"
        assert mgr._text_only is True

        # Slash and slashless commands both work identically; help prints commands
        shell.feed_line("help")
        shell.feed_line("/tool info get_current_time")
        shell.feed_line("security guardrails")
        shell.feed_line("hello from plain cli")

        # Promote delete_file to Tier-3 RESTRICTED and verify Step 1 'y' -> Step 2 exact 'CONFIRM'
        shell.feed_line("security tier delete_file restricted")
        for _ in range(30):
            await asyncio.sleep(0.05)
            if mgr.policy_engine.get_tool_tier_overrides().get("delete_file") == "restricted":
                break
        assert mgr.policy_engine.get_tool_tier_overrides().get("delete_file") == "restricted"

        shell.feed_line(f'files delete "{victim}"')
        for _ in range(30):
            await asyncio.sleep(0.05)
            if shell._active_confirm is not None:
                break
        assert shell._active_confirm is not None
        shell.feed_line("y")  # Step 1/2 approve

        for _ in range(30):
            await asyncio.sleep(0.05)
            if (
                shell._active_confirm is not None
                and int(shell._active_confirm.get("step") or 1) == 2
            ):
                break
        assert shell._active_confirm is not None
        shell.feed_line("CONFIRM")  # Step 2/2 exact CONFIRM phrase

        for _ in range(30):
            await asyncio.sleep(0.05)
            if deleted:
                break

        shell.feed_line("quit")
        return await asyncio.wait_for(run_task, timeout=3.0)

    rc = await run_cli_shell(
        settings=mgr.settings,
        session_manager=mgr,
        printer=outputs.append,
        shell_driver=_driver,
    )
    assert rc == 0
    assert len(deleted) == 1
    assert isinstance(mgr._cloud_engine, _RecordingEngine)
    assert "hello from plain cli" in mgr._cloud_engine.texts
    joined = "\n".join(outputs)
    assert "\x1b[" not in joined
    assert "SECURITY GATE" in joined


async def test_live_cli_shared_control_panel_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    printed: list[str] = []
    cli = LiveVoiceCLI(
        settings=mgr.settings,
        event_bus=mgr._bus,
        session_manager=mgr,
        text_only=True,
        enable_stdin=False,
        printer=printed.append,
    )
    await mgr.start(start_sleeping=True)
    try:
        await cli.handle_line("/tools")
        await cli.handle_line("/settings show brain")
        await cli.handle_line("/security guardrails")
        await cli.handle_line("/tool info get_current_time")
        await cli.handle_line("/status")
    finally:
        if cli._cli_client is not None:
            await cli._cli_client.close()  # type: ignore[attr-defined]
        await mgr.stop()

    combined = "\n".join(printed)
    assert "Registered tools" in combined
    assert "SETTINGS.BRAIN" in combined
    assert "SECURITY GUARDRAILS" in combined
    assert "JARVIS SYSTEM STATUS" in combined
