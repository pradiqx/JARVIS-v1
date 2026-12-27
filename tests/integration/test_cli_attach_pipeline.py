"""Integration tests: `--gui` runtime_session.json -> `--cli --attach` & one-shot `--attach`."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.cli import CliControlShell, run_cli_command, run_cli_shell, runtime_session_path
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.main import build_parser
from jarvis.tools.builtin.files_clipboard import WindowsClipboardBackend, WindowsFileOpsBackend


class _RecordingEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []

    async def send_text(self, text: str) -> None:
        self.texts.append(text)


async def test_cli_attach_shell_and_one_shot_discover_running_gui_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.port = 18896

    bus = EventBus()
    engine = _RecordingEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=True,
    )

    await mgr.start(start_sleeping=False)
    try:
        lock_file = runtime_session_path(settings.data_path)
        assert await asyncio.to_thread(lock_file.exists) is True

        clipboard_writes: list[str] = []
        monkeypatch.setattr(
            WindowsClipboardBackend,
            "write_text",
            lambda _self, text: clipboard_writes.append(text),
        )
        deleted_files: list[str] = []
        monkeypatch.setattr(
            WindowsFileOpsBackend,
            "recycle_path",
            lambda _self, p: deleted_files.append(str(p)),
        )

        # 1. Interactive `--cli --attach` shell: chat, mute, remote Tier-2 confirmation via /ws
        await mgr.set_tool_risk_tier("clipboard", "confirm")
        shell_outputs: list[str] = []

        async def _drive_attached_shell(shell: CliControlShell) -> int:
            run_task = asyncio.create_task(shell.run())
            await asyncio.sleep(0.1)

            shell.feed_line("Hello from attached plain CLI")
            shell.feed_line("session mute")
            shell.feed_line("files clipboard-set Attached Plain Sync")

            for _ in range(30):
                await asyncio.sleep(0.05)
                if shell._active_confirm is not None:
                    break
            assert shell._active_confirm is not None
            shell.feed_line("y")

            for _ in range(30):
                await asyncio.sleep(0.05)
                if clipboard_writes:
                    break

            shell.feed_line("quit")
            return await asyncio.wait_for(run_task, timeout=4.0)

        rc = await run_cli_shell(
            settings=settings,
            attach=True,
            printer=shell_outputs.append,
            shell_driver=_drive_attached_shell,
        )
        assert rc == 0
        assert "Hello from attached plain CLI" in engine.texts
        assert mgr.muted is True
        assert clipboard_writes == ["Attached Plain Sync"]

        # 2. One-shot `--attach files delete ...`: remote Tier-3 Step 1 ('y') + Step 2 ('CONFIRM')
        victim = await asyncio.to_thread(lambda: tmp_path / "attach_victim.txt")
        await asyncio.to_thread(victim.write_text, "delete via attach", "utf-8")

        parser = build_parser()
        one_shot_args = parser.parse_args(["--attach", "files", "delete", str(victim)])
        answers = iter(["y", "CONFIRM"])
        one_shot_lines: list[str] = []
        rc2 = await run_cli_command(
            settings=settings,
            args=one_shot_args,
            printer=one_shot_lines.append,
            input_fn=lambda _p: next(answers),
        )
        assert rc2 == 0
        assert len(deleted_files) == 1
        assert "\x1b[" not in "\n".join(one_shot_lines)
    finally:
        await mgr.stop()

    assert await asyncio.to_thread(runtime_session_path(settings.data_path).exists) is False
