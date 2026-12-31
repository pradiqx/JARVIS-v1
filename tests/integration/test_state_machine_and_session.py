"""Integration tests for AssistantStateMachine and SessionManager lifecycle."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from jarvis.audio.echo_guard import EchoGuard
from jarvis.audio.vad import SileroVADDetector, VADResult
from jarvis.audio.wake_word import WakeWordDetector, WakeWordHit
from jarvis.brain.base import (
    AudioChunkCallback,
    DisconnectCallback,
    GoAwayCallback,
    ResumptionCallback,
    SessionEngine,
    ToolCallCallback,
    ToolCallPayload,
    ToolResultPayload,
    TurnMetrics,
    TurnMetricsCallback,
)
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import (
    AssistantState,
    AssistantStateChangedEvent,
    AssistantStateMachine,
    EventBus,
    InvalidStateTransitionError,
    ReminderTriggeredEvent,
    SpeechEndEvent,
    TranscriptEvent,
    WakeWordDetectedEvent,
)


class _ControllableCapture:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def frames(self) -> AsyncIterator[bytes]:
        while not self.stopped:
            frame = await self.queue.get()
            if frame == b"__STOP__":
                break
            yield frame


class _FakeRing:
    def __init__(self) -> None:
        self.available_bytes = 0


class _FakePlayback:
    def __init__(self) -> None:
        self.ring_buffer = _FakeRing()
        self.enqueued: list[bytes] = []
        self.drained = 0
        self.started = False
        self.stopped = False

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def enqueue(self, data: bytes) -> int:
        self.enqueued.append(data)
        return len(data)

    async def drain(self) -> None:
        self.drained += 1


class _LifecycleEngine(SessionEngine):
    def __init__(self) -> None:
        self._connected = False
        self.connect_calls: list[dict[str, Any]] = []
        self.sent_audio: list[bytes] = []
        self.sent_video_frames: list[bytes] = []
        self.sent_system_cues: list[str] = []
        self.sent_tool_responses_list: list[list[ToolResultPayload]] = []
        self.audio_cb: AudioChunkCallback | None = None
        self.metrics_cb: TurnMetricsCallback | None = None
        self.tool_cb: ToolCallCallback | None = None
        self.resumption_cb: ResumptionCallback | None = None
        self.go_away_cb: GoAwayCallback | None = None
        self.disconnect_cb: DisconnectCallback | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        self.audio_cb = callback

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        self.metrics_cb = callback

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        self.tool_cb = callback

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        self.resumption_cb = callback

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        self.go_away_cb = callback

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        self.disconnect_cb = callback

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._connected = True
        self.connect_calls.append(
            {
                "system_instruction": system_instruction,
                "tools": tools,
                "resume_handle": resume_handle,
            }
        )

    async def send_audio(self, pcm_16khz: bytes) -> None:
        self.sent_audio.append(pcm_16khz)

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        self.sent_video_frames.append(jpeg_bytes)

    async def send_text(self, text: str) -> None:
        return None

    async def send_system_cue(self, text: str) -> None:
        self.sent_system_cues.append(text)

    async def send_audio_end(self) -> None:
        return None

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        self.sent_tool_responses_list.append(responses)

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        return None

    async def cancel_active_turn(self) -> None:
        return None

    async def disconnect(self) -> None:
        self._connected = False


class _StubVAD(SileroVADDetector):
    def __init__(self, cache_dir: Path) -> None:
        super().__init__(cache_dir=cache_dir, threshold=0.5)
        self.next_speech = False

    def ensure_loaded(self) -> None:
        return None

    def process_pcm(self, pcm_16khz: bytes, threshold_override: float | None = None) -> VADResult:
        self._in_speech = self.next_speech
        return VADResult(
            probability=0.9 if self.next_speech else 0.05,
            is_speech=self.next_speech,
            speech_started=self.next_speech,
            speech_ended=False,
        )


class _StubWake(WakeWordDetector):
    def __init__(self, cache_dir: Path) -> None:
        super().__init__(cache_dir=cache_dir)
        self.next_hit: WakeWordHit | None = None

    def ensure_loaded(self) -> None:
        return None

    def process_pcm(self, pcm_16khz: bytes) -> WakeWordHit | None:
        hit = self.next_hit
        self.next_hit = None
        return hit


async def test_state_machine_enforces_legal_transitions() -> None:
    bus = EventBus()
    events: list[AssistantStateChangedEvent] = []
    bus.subscribe(AssistantStateChangedEvent, lambda e: events.append(e))

    sm = AssistantStateMachine(initial_state=AssistantState.SLEEPING, event_bus=bus)
    assert await sm.transition(AssistantState.SLEEPING) is False

    with pytest.raises(InvalidStateTransitionError):
        await sm.transition(AssistantState.LISTENING)

    assert await sm.transition(AssistantState.WAKING, reason="hey_jarvis") is True
    assert await sm.transition(AssistantState.LISTENING, reason="connected") is True
    assert len(events) == 2
    assert events[-1].current == AssistantState.LISTENING


async def test_session_manager_wake_standby_preroll_goaway_and_sleep_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.echo_guard_mode = "full_duplex"
    settings.audio.preroll_ms = 60  # 3 frames of 20 ms
    settings.lifecycle.warm_standby_idle_seconds = 15

    bus = EventBus()
    wake_events: list[WakeWordDetectedEvent] = []
    bus.subscribe(WakeWordDetectedEvent, lambda e: wake_events.append(e))

    capture = _ControllableCapture()
    playback = _FakePlayback()
    engine = _LifecycleEngine()
    vad = _StubVAD(tmp_path)
    wake = _StubWake(tmp_path)
    echo_guard = EchoGuard(vad=vad, mode="full_duplex")

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        wake_detector=wake,
        echo_guard=echo_guard,
        watchdog_interval_s=0.05,
    )

    await mgr.start(start_sleeping=True)
    assert mgr.state == AssistantState.SLEEPING
    assert engine.is_connected is False

    # 1. Background noise while sleeping -> stays SLEEPING, 0 cloud calls
    await capture.queue.put(b"\x01\x00" * 320)
    await asyncio.sleep(0.03)
    assert mgr.state == AssistantState.SLEEPING
    assert len(engine.connect_calls) == 0

    # 2. Wake phrase hit -> wakes up, plays chime, connects Gemini Live
    wake.next_hit = WakeWordHit(phrase="hey_jarvis", confidence=0.92)
    await capture.queue.put(b"\x02\x00" * 320)
    await asyncio.sleep(0.05)
    assert mgr.state == AssistantState.LISTENING
    assert len(engine.connect_calls) == 1
    assert len(wake_events) == 1
    assert len(playback.enqueued) >= 1  # wake chime played

    # 3. Server provides resumption handle, then idle monitor triggers WARM_STANDBY
    assert engine.resumption_cb is not None
    engine.resumption_cb("handle-abc-123", True)
    mgr._last_activity_ts = time.monotonic() - 20.0
    await asyncio.sleep(0.1)
    assert mgr.state == AssistantState.WARM_STANDBY
    assert engine.is_connected is False

    # 4. VAD detects speech in WARM_STANDBY -> resumes with handle-abc-123 and replays pre-roll!
    engine.sent_audio.clear()
    vad.next_speech = True
    pre_frame = b"\x09\x00" * 320
    await capture.queue.put(pre_frame)
    await asyncio.sleep(0.06)
    assert mgr.state == AssistantState.LISTENING
    assert engine.connect_calls[-1]["resume_handle"] == "handle-abc-123"
    assert pre_frame in engine.sent_audio

    # 5. GoAway rotates session cleanly once user stops speaking
    vad.next_speech = False
    await capture.queue.put(b"\x00\x00" * 320)
    await asyncio.sleep(0.02)
    assert engine.go_away_cb is not None
    engine.go_away_cb("45s")
    await asyncio.sleep(0.1)
    assert len(engine.connect_calls) == 3
    assert engine.connect_calls[-1]["resume_handle"] == "handle-abc-123"

    # 6. get_current_time() executes via ToolExecutor and records in audit_log
    assert engine.tool_cb is not None
    await engine.tool_cb([ToolCallPayload(call_id="t-time", name="get_current_time", args={})])
    assert engine.sent_tool_responses_list[-1][0].name == "get_current_time"
    assert engine.sent_tool_responses_list[-1][0].response["success"] is True
    assert mgr.audit_logger.recent(limit=1)[0].tool_name == "get_current_time"

    # 7. enter_sleep_mode() tool acknowledges, drains goodbye, and enters SLEEPING
    assert engine.audio_cb is not None
    assert engine.metrics_cb is not None
    engine.audio_cb(b"\x03\x00" * 120)  # Goodbye audio begins -> THINKING_SPEAKING
    await asyncio.sleep(0.02)
    assert mgr.state == AssistantState.THINKING_SPEAKING

    await engine.tool_cb([ToolCallPayload(call_id="c1", name="enter_sleep_mode", args={})])
    assert engine.sent_tool_responses_list[-1][0].name == "enter_sleep_mode"
    engine.metrics_cb(
        TurnMetrics(
            turn_index=1,
            ttfa_ms=200.0,
            user_transcript="go to sleep",
            jarvis_transcript="Goodnight Sir.",
        )
    )
    await asyncio.sleep(0.12)

    assert mgr.state == AssistantState.SLEEPING
    assert engine.is_connected is False
    assert mgr.resume_handle is None

    await capture.queue.put(b"__STOP__")
    await mgr.stop()


async def test_session_manager_applies_backoff_on_connect_quota_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.echo_guard_mode = "half_duplex"
    bus = EventBus()

    class _QuotaFailEngine(_LifecycleEngine):
        async def connect(
            self,
            system_instruction: str,
            tools: list[Any] | None = None,
            resume_handle: str | None = None,
        ) -> None:
            self.connect_calls.append({"system_instruction": system_instruction})
            raise RuntimeError("1011 You exceeded your current quota")

    capture = _ControllableCapture()
    playback = _FakePlayback()
    engine = _QuotaFailEngine()
    vad = _StubVAD(tmp_path)
    vad.next_speech = True

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        wake_detector=_StubWake(tmp_path),
    )

    await mgr.start(start_sleeping=False)
    assert mgr.state == AssistantState.WARM_STANDBY
    assert len(engine.connect_calls) == 1

    # Continuous VAD noise while in backoff window must NOT hammer connect()
    for _ in range(5):
        await capture.queue.put(b"\x01\x00" * 320)
    await asyncio.sleep(0.05)
    assert len(engine.connect_calls) == 1

    # send_text while disconnected emits warning cleanly instead of crashing
    await mgr.send_text("hello")
    await capture.queue.put(b"__STOP__")
    await mgr.stop()


async def test_session_manager_triggers_timer_chimes_and_confirmation_cue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.web.safety_preset = "balanced"
    settings.tools.productivity_poll_seconds = 0.1
    settings.tools.enable_windows_toasts = True

    bus = EventBus()
    triggered: list[ReminderTriggeredEvent] = []
    bus.subscribe(ReminderTriggeredEvent, lambda e: triggered.append(e))
    toasts: list[tuple[str, str]] = []

    capture = _ControllableCapture()
    playback = _FakePlayback()
    engine = _LifecycleEngine()
    vad = _StubVAD(tmp_path)
    wake = _StubWake(tmp_path)

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        wake_detector=wake,
        toast_notifier=lambda t, m: toasts.append((t, m)),
        text_only=True,
    )

    assert len(mgr.tool_registry.list_tools()) == 52
    for expected in (
        "read_screen_text",
        "web_search",
        "read_text_file",
        "clipboard",
        "run_powershell",
        "press_hotkey",
        "inspect_ui_controls",
        "control_ui_element",
        "rag_search",
        "manage_documents",
        "explorer_context",
        "media_control",
        "office_bridge",
        "browser_tabs",
        "browser_navigate",
        "browser_inspect_dom",
        "browser_act",
        "manage_workflows",
        "recall_memory",
        "remember_fact",
        "forget_memory",
        "set_incognito_mode",
        "set_screen_vision",
        "look_at_screen",
    ):
        assert mgr.tool_registry.get(expected) is not None

    await mgr.start(start_sleeping=False)
    assert mgr.state == AssistantState.LISTENING

    # 1. Due timer while LISTENING & idle -> chime + event + toast + send_system_cue
    mgr.productivity_store.create_alert(
        kind="timer",
        title="Tea Timer",
        trigger_at=datetime.now(UTC) - timedelta(seconds=1),
        duration_seconds=10,
    )
    await asyncio.sleep(0.25)
    assert len(triggered) == 1
    assert triggered[0].title == "Tea Timer"
    assert len(playback.enqueued) >= 1
    assert len(toasts) == 1
    assert len(engine.sent_system_cues) == 1
    assert "Tea Timer" in engine.sent_system_cues[0]

    # 2. ConfirmationRequiredEvent plays distinct prompt chime
    before_chunks = len(playback.enqueued)
    confirm_task = asyncio.create_task(
        mgr.confirmation_broker.request_confirmation("power_control", "Lock PC")
    )
    await asyncio.sleep(0.03)
    assert len(playback.enqueued) == before_chunks + 1
    await mgr.confirmation_broker.resolve(approved=True, channel="cli")
    await confirm_task

    # 3. Due reminder while SLEEPING -> plays chime + event/toast, zero cloud cue!
    await mgr.go_to_sleep(reason="test")
    assert mgr.state == AssistantState.SLEEPING
    cues_before = len(engine.sent_system_cues)
    chunks_before = len(playback.enqueued)
    mgr.productivity_store.create_alert(
        kind="reminder",
        title="Stretch Break",
        trigger_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    await asyncio.sleep(0.25)
    assert len(triggered) == 2
    assert len(playback.enqueued) > chunks_before
    assert len(engine.sent_system_cues) == cues_before

    # 4. Partial user transcript during pending Tier-2 confirmation resolves on SpeechEndEvent
    await mgr.wake_up(reason="resume_test", chime=False)
    assert engine.tool_cb is not None
    target_note = tmp_path / "voice_note.txt"
    tool_task = asyncio.create_task(
        engine.tool_cb(
            [
                ToolCallPayload(
                    call_id="w-voice",
                    name="write_text_file",
                    args={"path": str(target_note), "content": "Voice OK", "mode": "create"},
                )
            ]
        )
    )
    await asyncio.sleep(0.03)
    assert mgr.confirmation_broker.has_pending is True
    await bus.publish(TranscriptEvent(speaker="user", text="Yes ", is_final=False))
    await bus.publish(TranscriptEvent(speaker="user", text="approve", is_final=False))
    await bus.publish(SpeechEndEvent(source="test"))
    async with asyncio.timeout(2.0):
        await tool_task
    assert target_note.read_text(encoding="utf-8") == "Voice OK"
    assert engine.sent_tool_responses_list[-1][0].response["success"] is True

    await mgr.stop()


async def test_session_manager_falls_back_when_google_search_hits_1011_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.enable_google_search = True
    bus = EventBus()

    class _SearchQuotaFallbackEngine(_LifecycleEngine):
        async def connect(
            self,
            system_instruction: str,
            tools: list[Any] | None = None,
            resume_handle: str | None = None,
        ) -> None:
            has_search = any(getattr(t, "google_search", None) is not None for t in (tools or []))
            if has_search:
                self.connect_calls.append({"has_search": True})
                raise RuntimeError("1011 You exceeded your current quota")
            self._connected = True
            self.connect_calls.append({"has_search": False})

    engine = _SearchQuotaFallbackEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )

    await mgr.start(start_sleeping=False)
    assert mgr.state == AssistantState.LISTENING
    assert settings.brain.enable_google_search is False
    assert engine.connect_calls == [{"has_search": True}, {"has_search": False}]
    await mgr.stop()
