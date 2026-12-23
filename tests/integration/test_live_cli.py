"""Integration tests for LiveVoiceCLI wired through SessionManager."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from jarvis.audio.vad import SileroVADDetector, VADResult
from jarvis.audio.wake_word import WakeWordDetector, WakeWordHit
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
from jarvis.config.settings import load_settings
from jarvis.core import AssistantState, AudioLevelEvent, EventBus
from jarvis.core.live_cli import LiveVoiceCLI


class _FakeCapture:
    def __init__(self, frames_to_emit: list[bytes]) -> None:
        self._frames = list(frames_to_emit)
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def frames(self) -> AsyncIterator[bytes]:
        for frame in self._frames:
            yield frame
            await asyncio.sleep(0.01)


class _FakeRing:
    def __init__(self) -> None:
        self.available_bytes = 0


class _FakePlayback:
    def __init__(self) -> None:
        self.ring_buffer = _FakeRing()
        self.started = False
        self.stopped = False
        self.enqueued: list[bytes] = []

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def enqueue(self, data: bytes) -> int:
        self.enqueued.append(data)
        return len(data)

    async def drain(self) -> None:
        return None


class _FakeVAD(SileroVADDetector):
    def ensure_loaded(self) -> None:
        return None

    def process_pcm(self, pcm_16khz: bytes, threshold_override: float | None = None) -> VADResult:
        return VADResult(probability=0.1, is_speech=False, speech_started=False, speech_ended=False)


class _FakeWake(WakeWordDetector):
    def ensure_loaded(self) -> None:
        return None

    def process_pcm(self, pcm_16khz: bytes) -> WakeWordHit | None:
        return None


class _FakeEngine(SessionEngine):
    def __init__(self) -> None:
        self._connected = False
        self.sent_audio: list[bytes] = []
        self.sent_texts: list[str] = []
        self.context_updates: list[str | None] = []
        self.connect_count = 0
        self.cancel_count = 0
        self.flushed = 0
        self.audio_cb: AudioChunkCallback | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        self.audio_cb = callback

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        self._metrics_cb = callback

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        self._tool_cb = callback

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        self._res_cb = callback

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        self._go_cb = callback

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        self._dc_cb = callback

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._connected = True
        self.connect_count += 1

    async def send_audio(self, pcm_16khz: bytes) -> None:
        self.sent_audio.append(pcm_16khz)

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)

    async def send_audio_end(self) -> None:
        self.flushed += 1

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        return None

    async def update_context(
        self,
        system_instruction: str | None = None,
        tools: list[Any] | None = None,
    ) -> None:
        self.context_updates.append(system_instruction)

    async def cancel_active_turn(self) -> None:
        self.cancel_count += 1

    async def disconnect(self) -> None:
        self._connected = False


async def test_live_cli_streams_mic_handles_commands_sleep_and_wake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    bus = EventBus()

    frame = b"\x01\x02" * 320
    capture = _FakeCapture([frame, frame, frame])
    playback = _FakePlayback()
    engine = _FakeEngine()
    printed: list[str] = []

    cli = LiveVoiceCLI(
        settings=settings,
        event_bus=bus,
        engine=engine,  # type: ignore[arg-type]
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=_FakeVAD(tmp_path),
        wake_detector=_FakeWake(tmp_path),
        half_duplex=True,
        printer=printed.append,
        enable_stdin=False,
    )

    run_task = asyncio.create_task(cli.run())
    await asyncio.sleep(0.06)

    assert cli.state == AssistantState.LISTENING
    assert len(engine.sent_audio) >= 1

    # Simulate active speaker output -> half-duplex suppresses mic forwarding
    playback.ring_buffer.available_bytes = 2400
    await bus.publish(AudioLevelEvent(rms=0.4, direction="output"))
    assert (
        cli.session_manager.echo_guard.evaluate(
            frame, playback.ring_buffer.available_bytes
        ).allow_forward
        is False
    )

    # Empty Enter while speaking triggers manual barge-in stop
    await cli.handle_line("\n")
    assert engine.cancel_count == 1

    # Test /sleep and /wake transitions
    await cli.handle_line("/sleep")
    assert cli.state == AssistantState.SLEEPING
    assert engine.is_connected is False

    await cli.handle_line("/wake")
    assert cli.state == AssistantState.LISTENING
    assert engine.is_connected is True

    # Test /lang live update, /voice reconnect, slash commands and typed Tamil text
    await cli.handle_line("/lang english")
    assert len(engine.context_updates) == 1
    assert "clear, crisp English" in (engine.context_updates[0] or "")

    await cli.handle_line("/voice en-in-concierge-11")
    assert settings.brain.voice_name == "en-in-concierge-11"
    assert engine.connect_count == 3

    await cli.handle_line("/stop")
    assert engine.cancel_count == 2

    # Test /tools, /audit, and pending CLI confirmation y/n
    await cli.handle_line("/tools")
    assert any("get_current_time" in line for line in printed)
    assert any("get_system_status" in line for line in printed)

    from datetime import UTC, datetime, timedelta

    from jarvis.core import ReminderTriggeredEvent

    alert = cli.session_manager.productivity_store.create_alert(
        kind="timer",
        title="Coffee",
        trigger_at=datetime.now(UTC) + timedelta(minutes=5),
        duration_seconds=300,
    )
    cli.session_manager.productivity_store.add_note_task(kind="task", content="Ship Inch 7")
    await cli.handle_line("/alerts")
    assert any("Coffee" in line for line in printed)
    await cli.handle_line("/notes")
    assert any("Ship Inch 7" in line for line in printed)
    await bus.publish(
        ReminderTriggeredEvent(
            alert_id=alert.id,
            kind="timer",
            title="Coffee",
            fired_at="2026-12-21T18:00:00Z",
        )
    )
    assert any("[TIMER/ALARM]" in line for line in printed)
    await cli.handle_line("/dismiss")
    assert any("Dismissed" in line for line in printed)

    # Test Inch 9 memory slash commands (/incognito, /memory, /forget, /consolidate)
    await cli.session_manager.memory_manager.remember_fact(
        key="test_lang", value="Tanglish", category="preference"
    )
    await cli.handle_line("/memory")
    assert any("test_lang: Tanglish" in line for line in printed)
    await cli.handle_line("/memory Tanglish")
    assert any("Memory recall" in line for line in printed)
    await cli.handle_line("/incognito on")
    assert cli.session_manager.memory_manager.incognito is True
    await cli.handle_line("/consolidate")
    assert any("Nothing consolidated" in line for line in printed)
    await cli.handle_line("/incognito off")
    assert cli.session_manager.memory_manager.incognito is False
    await cli.handle_line("/forget test_lang")
    assert any("Forgot 1" in line for line in printed)

    # Test Inch 10 screen vision slash commands (/vision on, target, snap, off)
    await cli.handle_line("/vision on")
    assert cli.session_manager.vision_controller.enabled is True
    assert any("[VISION] ON" in line for line in printed)
    await cli.handle_line("/vision target active_window")
    assert cli.session_manager.vision_controller.target == "active_window"
    await cli.handle_line("/vision")
    assert any("streaming=True, target=active_window" in line for line in printed)
    await cli.handle_line("/vision off")
    assert cli.session_manager.vision_controller.enabled is False
    assert any("[VISION] OFF" in line for line in printed)

    # Test Inch 13 /plugins slash commands (list, enable, tier, reload, disable)
    from jarvis.config.settings import PROJECT_ROOT

    cli.session_manager.plugin_manager._loader._plugins_dir = (PROJECT_ROOT / "plugins").resolve()
    await cli.handle_line("/plugins list")
    assert any("example_hello" in line for line in printed)
    await cli.handle_line("/plugins enable example_hello")
    assert cli.session_manager.tool_registry.get("hello_plugin_greet") is not None
    await cli.handle_line("/plugins tier example_hello safe")
    assert cli.session_manager.tool_registry.get("hello_plugin_greet").risk_tier.value == "safe"  # type: ignore[union-attr]
    await cli.handle_line("/plugins reload example_hello")
    assert any("Reloaded 'example_hello'" in line for line in printed)
    await cli.handle_line("/plugins disable example_hello")
    assert cli.session_manager.tool_registry.get("hello_plugin_greet") is None

    # Test Inch 14 /mcp slash commands using a real stdio Python MCP server
    mcp_script = tmp_path / "cli_mcp_server.py"
    mcp_script.write_text(
        "from mcp.server.mcpserver import MCPServer\n"
        "s = MCPServer('cli-demo')\n"
        "@s.tool()\n"
        "def ping_cli(word: str = 'ok') -> str:\n"
        "    return f'pong:{word}'\n"
        "if __name__ == '__main__':\n"
        "    s.run(transport='stdio')\n",
        encoding="utf-8",
    )
    import sys

    await cli.handle_line(f'/mcp add climcp stdio "{sys.executable}" "{mcp_script}"')
    assert cli.session_manager.tool_registry.get("mcp_climcp_ping_cli") is not None
    await cli.handle_line("/mcp list")
    assert any("climcp" in line and "connected" in line for line in printed)
    await cli.handle_line("/mcp tier climcp safe")
    assert (
        cli.session_manager.tool_registry.get("mcp_climcp_ping_cli").risk_tier.value  # type: ignore[union-attr]
        == "safe"
    )
    await cli.handle_line("/mcp disable climcp")
    assert cli.session_manager.tool_registry.get("mcp_climcp_ping_cli") is None
    await cli.handle_line("/mcp remove climcp")
    assert cli.session_manager.mcp_manager.get_server("climcp") is None

    confirm_task = asyncio.create_task(
        cli.session_manager.confirmation_broker.request_confirmation("demo_tool", "Demo summary")
    )
    await asyncio.sleep(0.02)
    await cli.handle_line("y")
    approved, ch = await confirm_task
    assert (approved, ch) == (True, "cli")
    await cli.handle_line("/audit")
    assert any("Audit log" in line or "Recent audit" in line for line in printed)

    await cli.handle_line("/mute")
    assert cli.muted is True
    await cli.handle_line("/unmute")
    assert cli.muted is False
    await cli.handle_line("/flush")
    assert engine.flushed == 1
    await cli.handle_line("வணக்கம் JARVIS")
    assert engine.sent_texts == ["வணக்கம் JARVIS"]
    await cli.handle_line("/quit")

    exit_code = await run_task
    assert exit_code == 0
    assert capture.stopped is True
    assert playback.stopped is True
    assert engine.is_connected is False
