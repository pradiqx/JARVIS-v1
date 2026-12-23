"""Integration tests for Inch 15 automatic offline failover, recovery, and CLI/GUI toggles."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
    _StubVAD,
    _StubWake,
)

from jarvis.brain.base import AudioChunkCallback, SessionEngine, ToolCallPayload, ToolResultPayload
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import AssistantState, EventBus, SystemAlertEvent
from jarvis.core.live_cli import LiveVoiceCLI


class _OutageCloudEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.fail_connect = True

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self.connect_calls.append({"system_instruction": system_instruction, "tools": tools})
        if self.fail_connect:
            raise ConnectionError("network unreachable")
        self._connected = True


class _StubOfflineEngine(SessionEngine):
    def __init__(self) -> None:
        self._connected = False
        self.connect_calls: list[dict[str, Any]] = []
        self.sent_audio: list[bytes] = []
        self.audio_ended = 0
        self.sent_texts: list[str] = []
        self.tool_responses: list[list[ToolResultPayload]] = []
        self.audio_cb: AudioChunkCallback | None = None
        self.tool_cb: Any = None
        self.metrics_cb: Any = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        self.audio_cb = callback

    def set_turn_metrics_callback(self, callback: Any) -> None:
        self.metrics_cb = callback

    def set_tool_call_callback(self, callback: Any) -> None:
        self.tool_cb = callback

    def set_session_resumption_callback(self, callback: Any) -> None:
        return None

    def set_go_away_callback(self, callback: Any) -> None:
        return None

    def set_disconnect_callback(self, callback: Any) -> None:
        return None

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._connected = True
        self.connect_calls.append({"system_instruction": system_instruction, "tools": tools})

    async def send_audio(self, pcm_16khz: bytes) -> None:
        self.sent_audio.append(pcm_16khz)

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)

    async def send_audio_end(self) -> None:
        self.audio_ended += 1

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        self.tool_responses.append(responses)

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        return None

    async def cancel_active_turn(self) -> None:
        return None

    async def disconnect(self) -> None:
        self._connected = False


async def test_session_manager_auto_offline_failover_vad_tools_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.offline.cloud_reconnect_probe_seconds = 0.05

    bus = EventBus()
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    cloud = _OutageCloudEngine()
    offline = _StubOfflineEngine()
    capture = _ControllableCapture()
    playback = _FakePlayback()
    vad = _StubVAD(tmp_path)
    probe_reachable = False

    async def _probe() -> bool:
        return probe_reachable

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=cloud,
        offline_engine=offline,
        cloud_probe_fn=_probe,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        wake_detector=_StubWake(tmp_path),
        watchdog_interval_s=0.05,
    )

    await mgr.start(start_sleeping=False)
    assert mgr.state == AssistantState.OFFLINE_MODE
    assert offline.is_connected is True
    assert mgr.offline_pinned is False
    assert any("Offline Mode" in a.message for a in alerts)

    # Curated offline tools exclude web_search
    offline_tool_names = {t["function"]["name"] for t in (offline.connect_calls[0]["tools"] or [])}
    assert "get_current_time" in offline_tool_names
    assert "web_search" not in offline_tool_names

    # VAD speech_started -> audio forward -> speech_ended -> send_audio_end()
    vad.next_speech = True
    await capture.queue.put(b"\x01\x00" * 320)
    await asyncio.sleep(0.03)
    assert len(offline.sent_audio) >= 1

    # Simulate VAD speech_ended via EchoGuard/VAD stub
    from jarvis.audio.vad import VADResult

    def _emit_speech_end(_pcm: bytes, threshold_override: float | None = None) -> VADResult:
        vad._in_speech = False
        vad.next_speech = False
        return VADResult(
            probability=0.1,
            is_speech=False,
            speech_started=False,
            speech_ended=True,
        )

    vad.process_pcm = _emit_speech_end  # type: ignore[method-assign]
    await capture.queue.put(b"\x00\x00" * 320)
    await asyncio.sleep(0.03)
    assert offline.audio_ended == 1

    # Tool execution while offline still flows through ToolExecutor + SecurityPolicyEngine
    assert offline.tool_cb is not None
    await offline.tool_cb([ToolCallPayload(call_id="off_t1", name="get_current_time", args={})])
    assert offline.tool_responses[-1][0].response["success"] is True

    # Restore cloud connectivity -> watchdog auto-recovers back to Gemini Live
    cloud.fail_connect = False
    probe_reachable = True
    await asyncio.sleep(0.16)
    assert mgr.state == AssistantState.LISTENING
    assert cloud.is_connected is True
    assert offline.is_connected is False

    # Manual /offline pin stays offline even when cloud probe returns True
    await mgr.enter_offline_mode(reason="manual_pin", pinned=True)
    assert mgr.state == AssistantState.OFFLINE_MODE
    assert mgr.offline_pinned is True
    await asyncio.sleep(0.12)
    assert mgr.state == AssistantState.OFFLINE_MODE

    # Sleep and wake while pinned offline stays offline cleanly
    await mgr.go_to_sleep(reason="test_sleep")
    assert mgr.state == AssistantState.SLEEPING
    await mgr.wake_up(reason="test_wake", chime=False)
    assert mgr.state == AssistantState.OFFLINE_MODE

    await capture.queue.put(b"__STOP__")
    await mgr.stop()


async def test_live_cli_offline_and_online_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    bus = EventBus()

    cloud = _OutageCloudEngine()
    cloud.fail_connect = False
    offline = _StubOfflineEngine()
    capture = _ControllableCapture()
    playback = _FakePlayback()
    printed: list[str] = []

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=cloud,
        offline_engine=offline,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        start_offline=True,
        text_only=True,
    )
    cli = LiveVoiceCLI(
        settings=settings,
        event_bus=bus,
        session_manager=mgr,
        text_only=True,
        printer=printed.append,
        enable_stdin=False,
    )
    run_task = asyncio.create_task(cli.run())
    await asyncio.sleep(0.05)

    assert cli.state == AssistantState.OFFLINE_MODE
    await cli.handle_line("Hello offline")
    assert offline.sent_texts == ["Hello offline"]

    await cli.handle_line("/online")
    assert cli.state == AssistantState.LISTENING
    await cli.handle_line("/offline")
    assert cli.state == AssistantState.OFFLINE_MODE

    await cli.handle_line("/quit")
    assert await run_task == 0
