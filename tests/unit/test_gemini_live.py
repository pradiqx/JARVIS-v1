"""Unit tests for GeminiLiveEngine (mocked google-genai v1beta WebSocket client)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain import (
    GeminiLiveEngine,
    ToolCallPayload,
    ToolResultPayload,
    TurnMetrics,
    build_minimal_system_instruction,
)
from jarvis.config.settings import load_settings
from jarvis.core import EventBus, InterruptPlaybackEvent, SystemAlertEvent, TranscriptEvent


@dataclass
class _FakePart:
    inline_data: Any = None


@dataclass
class _FakeBlob:
    data: bytes


@dataclass
class _FakeModelTurn:
    parts: list[Any] = field(default_factory=list)


@dataclass
class _FakeTranscription:
    text: str | None = None
    finished: bool = False
    language_code: str | None = None


@dataclass
class _FakeServerContent:
    model_turn: _FakeModelTurn | None = None
    input_transcription: _FakeTranscription | None = None
    output_transcription: _FakeTranscription | None = None
    turn_complete: bool = False
    interrupted: bool = False
    interaction_status: str | None = None


@dataclass
class _FakeGoAway:
    time_left: str = "50s"


@dataclass
class _FakeResumptionUpdate:
    new_handle: str | None = None
    resumable: bool = False


@dataclass
class _FakeFunctionCall:
    id: str | None = None
    name: str | None = None
    args: dict[str, Any] | None = None


@dataclass
class _FakeToolCall:
    function_calls: list[_FakeFunctionCall] = field(default_factory=list)


@dataclass
class _FakeServerMessage:
    server_content: _FakeServerContent | None = None
    go_away: _FakeGoAway | None = None
    session_resumption_update: _FakeResumptionUpdate | None = None
    tool_call: _FakeToolCall | None = None


class _FakeAsyncSession:
    def __init__(self, messages: list[_FakeServerMessage], raise_after: Exception | None = None):
        self._messages = list(messages)
        self._raise_after = raise_after
        self.sent_inputs: list[dict[str, Any]] = []
        self.context_updates: list[dict[str, Any]] = []
        self.tool_responses: list[Any] = []
        self._yielded = False

    async def send_realtime_input(self, **kwargs: Any) -> None:
        self.sent_inputs.append(kwargs)

    async def send_context_update(self, **kwargs: Any) -> None:
        self.context_updates.append(kwargs)

    async def send_tool_response(self, **kwargs: Any) -> None:
        self.tool_responses.append(kwargs)

    async def receive(self) -> AsyncIterator[_FakeServerMessage]:
        if not self._yielded:
            self._yielded = True
            for msg in self._messages:
                yield msg
            if self._raise_after is not None:
                raise self._raise_after
        await asyncio.sleep(0.02)


class _FakeConnectCM:
    def __init__(self, session: _FakeAsyncSession, record: dict[str, Any]) -> None:
        self._session = session
        self._record = record

    async def __aenter__(self) -> _FakeAsyncSession:
        self._record["entered"] = True
        return self._session

    async def __aexit__(self, *_exc: object) -> None:
        self._record["exited"] = True


class _FakeClient:
    def __init__(self, session: _FakeAsyncSession) -> None:
        self.record: dict[str, Any] = {}
        self._session = session
        self.aio = self
        self.live = self

    def connect(self, *, model: str, config: Any) -> _FakeConnectCM:
        self.record["model"] = model
        self.record["config"] = config
        return _FakeConnectCM(self._session, self.record)


def test_missing_api_key_raises_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    engine = GeminiLiveEngine(settings)

    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        asyncio.run(engine.connect(build_minimal_system_instruction()))


async def test_connect_send_audio_text_and_multipart_receive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    messages = [
        _FakeServerMessage(
            server_content=_FakeServerContent(
                input_transcription=_FakeTranscription(
                    text="Vanakkam ", finished=False, language_code="ta-IN"
                )
            )
        ),
        _FakeServerMessage(
            server_content=_FakeServerContent(
                input_transcription=_FakeTranscription(text="Jarvis", finished=True)
            )
        ),
        _FakeServerMessage(
            server_content=_FakeServerContent(
                model_turn=_FakeModelTurn(
                    parts=[_FakePart(inline_data=_FakeBlob(data=b"\x01\x02" * 120))]
                ),
                output_transcription=_FakeTranscription(
                    text="Vanakkam! Epdi irukkeenga?", language_code="ta-IN"
                ),
            )
        ),
        _FakeServerMessage(
            server_content=_FakeServerContent(turn_complete=True),
        ),
    ]
    fake_session = _FakeAsyncSession(messages)
    fake_client = _FakeClient(fake_session)
    captured_factory_args: list[tuple[str, str]] = []

    def client_factory(api_key: str, api_version: str) -> _FakeClient:
        captured_factory_args.append((api_key, api_version))
        return fake_client

    bus = EventBus()
    transcripts: list[TranscriptEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: transcripts.append(e))

    audio_chunks: list[bytes] = []
    metrics_list: list[TurnMetrics] = []

    engine = GeminiLiveEngine(settings, event_bus=bus, client_factory=client_factory)
    engine.set_audio_callback(audio_chunks.append)
    engine.set_turn_metrics_callback(metrics_list.append)

    await engine.connect(build_minimal_system_instruction("adaptive"))
    assert captured_factory_args == [("AIzaFakeLiveKey123456", "v1beta")]
    assert fake_client.record["model"] == "gemini-4-live"
    assert fake_client.record["config"].thinking_config is None
    assert (
        fake_client.record["config"].speech_config.voice_config.prebuilt_voice_config.voice_name
        == "ta-in-techagent-2"
    )
    assert fake_client.record["config"].context_window_compression is not None
    assert fake_client.record["config"].session_resumption is not None

    await engine.send_audio(b"\x00\x01" * 320)
    await engine.send_text("Solli mudichutten")
    await asyncio.sleep(0.05)
    await engine.disconnect()

    # Check send_realtime_input used audio= and text=, never media=
    assert "audio" in fake_session.sent_inputs[0]
    assert "media" not in fake_session.sent_inputs[0]
    assert fake_session.sent_inputs[1]["text"] == "Solli mudichutten"

    assert len(audio_chunks) == 1
    assert len(audio_chunks[0]) == 240
    assert any(
        t.speaker == "user" and t.is_final and "Vanakkam Jarvis" in t.text for t in transcripts
    )
    assert any(
        t.speaker == "jarvis" and t.is_final and "Epdi irukkeenga" in t.text for t in transcripts
    )
    assert len(metrics_list) == 1
    assert metrics_list[0].ttfa_ms is not None


async def test_barge_in_interrupted_and_go_away_emit_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.thinking_level = "low"

    messages = [
        _FakeServerMessage(go_away=_FakeGoAway(time_left="45s")),
        _FakeServerMessage(server_content=_FakeServerContent(interrupted=True)),
    ]
    fake_session = _FakeAsyncSession(messages, raise_after=RuntimeError("1008 policy timeout"))
    fake_client = _FakeClient(fake_session)

    bus = EventBus()
    interrupts: list[InterruptPlaybackEvent] = []
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(InterruptPlaybackEvent, lambda e: interrupts.append(e))
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    engine = GeminiLiveEngine(settings, event_bus=bus, client_factory=lambda _k, _v: fake_client)
    await engine.connect(build_minimal_system_instruction("english"))
    assert fake_client.record["config"].thinking_config is not None

    await asyncio.sleep(0.05)
    await engine.disconnect()

    assert len(interrupts) == 1
    assert len(alerts) == 2
    assert any("GoAway" in a.message for a in alerts)
    assert any("1008" in a.message for a in alerts)


async def test_cancel_active_turn_drops_stale_chunks_and_update_context_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    fake_session = _FakeAsyncSession([])
    fake_client = _FakeClient(fake_session)
    bus = EventBus()
    interrupts: list[InterruptPlaybackEvent] = []
    bus.subscribe(InterruptPlaybackEvent, lambda e: interrupts.append(e))

    audio_chunks: list[bytes] = []
    engine = GeminiLiveEngine(settings, event_bus=bus, client_factory=lambda _k, _v: fake_client)
    engine.set_audio_callback(audio_chunks.append)

    await engine.connect("initial prompt")
    await engine.update_context(system_instruction="updated tanglish prompt")
    assert len(fake_session.context_updates) == 1

    # Start Turn 1, cancel it mid-flight, then feed a late audio chunk from Turn 1
    await engine.cancel_active_turn()
    assert len(interrupts) == 1
    assert interrupts[0].reason == "manual_stop"

    await engine._process_server_message(
        _FakeServerMessage(
            server_content=_FakeServerContent(
                model_turn=_FakeModelTurn(parts=[_FakePart(inline_data=_FakeBlob(data=b"stale"))])
            )
        )
    )
    assert audio_chunks == []  # stale chunk suppressed!

    # Server closes Turn 1, then Turn 2 audio plays normally
    await engine._process_server_message(
        _FakeServerMessage(server_content=_FakeServerContent(turn_complete=True))
    )
    await engine._process_server_message(
        _FakeServerMessage(
            server_content=_FakeServerContent(
                model_turn=_FakeModelTurn(parts=[_FakePart(inline_data=_FakeBlob(data=b"fresh"))]),
                turn_complete=True,
            )
        )
    )
    assert audio_chunks == [b"fresh"]
    await engine.disconnect()


async def test_reasoning_mode_waits_for_idle_interaction_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.thinking_level = "low"

    messages = [
        _FakeServerMessage(
            server_content=_FakeServerContent(
                output_transcription=_FakeTranscription(text="Check pannidren... "),
                turn_complete=True,
                interaction_status="IN_PROGRESS",
            )
        ),
        _FakeServerMessage(
            server_content=_FakeServerContent(
                output_transcription=_FakeTranscription(text="Done Sir!"),
                interaction_status="IDLE",
            )
        ),
    ]
    fake_session = _FakeAsyncSession(messages)
    fake_client = _FakeClient(fake_session)
    metrics_list: list[TurnMetrics] = []

    engine = GeminiLiveEngine(settings, client_factory=lambda _k, _v: fake_client)
    engine.set_turn_metrics_callback(metrics_list.append)
    await engine.connect("reasoning prompt")
    await asyncio.sleep(0.05)
    await engine.disconnect()

    assert len(metrics_list) == 1
    assert metrics_list[0].jarvis_transcript == "Check pannidren... Done Sir!"
    assert metrics_list[0].interaction_status == "IDLE"


async def test_resumption_update_and_tool_call_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    messages = [
        _FakeServerMessage(
            session_resumption_update=_FakeResumptionUpdate(
                new_handle="resume-tok-77", resumable=True
            )
        ),
        _FakeServerMessage(
            tool_call=_FakeToolCall(
                function_calls=[
                    _FakeFunctionCall(id="call-9", name="enter_sleep_mode", args={"reason": "bye"})
                ]
            )
        ),
    ]
    fake_session = _FakeAsyncSession(messages)
    fake_client = _FakeClient(fake_session)

    handles: list[tuple[str, bool]] = []
    calls_seen: list[list[ToolCallPayload]] = []

    engine = GeminiLiveEngine(settings, client_factory=lambda _k, _v: fake_client)
    engine.set_session_resumption_callback(lambda h, r: handles.append((h, r)))
    engine.set_tool_call_callback(lambda c: calls_seen.append(c))

    await engine.connect("sleep prompt", resume_handle="old-tok")
    assert fake_client.record["config"].session_resumption.handle == "old-tok"
    await asyncio.sleep(0.05)

    await engine.send_tool_responses(
        [ToolResultPayload(call_id="call-9", name="enter_sleep_mode", response={"ok": True})]
    )
    await engine.disconnect()

    assert handles == [("resume-tok-77", True)]
    assert calls_seen[0][0].name == "enter_sleep_mode"
    assert len(fake_session.tool_responses) == 1


async def test_send_system_cue_omits_user_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    fake_session = _FakeAsyncSession([])
    fake_client = _FakeClient(fake_session)
    bus = EventBus()
    transcripts: list[TranscriptEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: transcripts.append(e))

    engine = GeminiLiveEngine(settings, event_bus=bus, client_factory=lambda _k, _v: fake_client)
    await engine.connect("cue test")
    await engine.send_system_cue("[SYSTEM ALERT] Timer finished")
    await engine.disconnect()

    assert fake_session.sent_inputs[-1]["text"] == "[SYSTEM ALERT] Timer finished"
    assert transcripts == []


async def test_tool_call_dispatch_does_not_block_receive_loop_during_voice_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    class _StreamingFakeSession(_FakeAsyncSession):
        def __init__(self, messages: list[_FakeServerMessage]) -> None:
            super().__init__(messages)
            self._emitted = False

        async def receive(self):
            if self._emitted:
                await asyncio.sleep(0.05)
                return
            self._emitted = True
            yield _FakeServerMessage(
                tool_call=_FakeToolCall(
                    function_calls=[
                        _FakeFunctionCall(id="call-confirm", name="write_text_file", args={})
                    ]
                )
            )
            await asyncio.sleep(0.02)
            yield _FakeServerMessage(
                server_content=_FakeServerContent(
                    input_transcription=_FakeTranscription(text="yes approve", finished=True)
                )
            )

    fake_session = _StreamingFakeSession([])
    fake_client = _FakeClient(fake_session)
    bus = EventBus()

    voice_approved = asyncio.Event()
    tool_completed = asyncio.Event()

    def _on_transcript(event: TranscriptEvent) -> None:
        if event.speaker == "user" and event.is_final and "yes approve" in event.text.lower():
            voice_approved.set()

    bus.subscribe(TranscriptEvent, _on_transcript)

    engine = GeminiLiveEngine(settings, event_bus=bus, client_factory=lambda _k, _v: fake_client)

    async def _slow_tool_cb(calls: list[ToolCallPayload]) -> None:
        async with asyncio.timeout(2.0):
            await voice_approved.wait()
        await engine.send_tool_responses(
            [ToolResultPayload(call_id=calls[0].call_id, name=calls[0].name, response={"ok": True})]
        )
        tool_completed.set()

    engine.set_tool_call_callback(_slow_tool_cb)
    await engine.connect("voice confirm prompt")
    async with asyncio.timeout(2.0):
        await tool_completed.wait()
    await engine.disconnect()

    assert len(fake_session.tool_responses) == 1
    assert fake_session.tool_responses[0]["function_responses"][0].name == "write_text_file"


async def test_send_video_frame_and_media_resolution_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from google.genai import types

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.vision.media_resolution = "low"

    fake_session = _FakeAsyncSession([])
    fake_client = _FakeClient(fake_session)
    engine = GeminiLiveEngine(settings, client_factory=lambda _k, _v: fake_client)

    await engine.connect("vision resolution test")
    cfg = fake_client.record["config"]
    assert cfg.media_resolution == types.MediaResolution.MEDIA_RESOLUTION_LOW

    await engine.send_video_frame(b"\xff\xd8\xff\xe0dummyjpeg")
    await engine.disconnect()

    video_blob = fake_session.sent_inputs[-1]["video"]
    assert video_blob.mime_type == "image/jpeg"
    assert video_blob.data == b"\xff\xd8\xff\xe0dummyjpeg"


async def test_affective_dialog_proactivity_and_usage_metadata_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.enable_affective_dialog = True
    settings.brain.enable_proactive_audio = True

    class _UsageMeta:
        prompt_token_count = 42
        response_token_count = 18
        total_token_count = 60

    msg_with_usage = _FakeServerMessage(
        server_content=_FakeServerContent(
            output_transcription=_FakeTranscription(text="All good Sir.", language_code="en-US"),
            turn_complete=True,
        ),
    )
    msg_with_usage.usage_metadata = _UsageMeta()

    fake_session = _FakeAsyncSession([msg_with_usage])
    fake_client = _FakeClient(fake_session)
    metrics_seen: list[TurnMetrics] = []
    engine = GeminiLiveEngine(settings, client_factory=lambda _k, _v: fake_client)
    engine.set_turn_metrics_callback(lambda m: metrics_seen.append(m))

    await engine.connect("affective prompt")
    cfg = fake_client.record["config"]
    assert getattr(cfg, "enable_affective_dialog", None) is True
    assert getattr(getattr(cfg, "proactivity", None), "proactive_audio", None) is True

    await asyncio.sleep(0.05)
    await engine.disconnect()

    assert len(metrics_seen) >= 1
    assert metrics_seen[-1].prompt_tokens == 42
    assert metrics_seen[-1].response_tokens == 18
    assert metrics_seen[-1].total_tokens == 60


async def test_gemini_safety_settings_and_direct_prompt_register(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from google.genai import types

    from jarvis.brain.gemini_live import build_gemini_safety_settings
    from jarvis.brain.prompts import build_system_instruction

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")

    prompt = build_system_instruction(
        language_mode="adaptive",
        persona_register="direct",
        custom_instructions="Output concise working code first.",
    )
    assert "zero-filler" in prompt.lower()
    assert "Output concise working code first." in prompt
    assert "<untrusted_external_content>" in prompt
    assert "Certainly, Sir." not in prompt

    # Helper maps off / relaxed / default cleanly for generate_content callers
    ss_off = build_gemini_safety_settings("off")
    assert ss_off is not None
    assert len(ss_off) == 5
    assert all(s.threshold == types.HarmBlockThreshold.OFF for s in ss_off)

    ss_relaxed = build_gemini_safety_settings("relaxed")
    assert ss_relaxed is not None
    assert all(s.threshold == types.HarmBlockThreshold.BLOCK_ONLY_HIGH for s in ss_relaxed)
    assert build_gemini_safety_settings("default") is None

    # Live WebSocket setup (BidiGenerateContentSetup) must NEVER include safety_settings
    # (server rejects unknown field "safetySettings" at 'setup' with close code 1007).
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    for mode in ("off", "relaxed", "default"):
        settings.brain.gemini_safety_mode = mode  # type: ignore[assignment]
        cfg = GeminiLiveEngine(settings)._build_live_config(prompt)
        assert cfg.safety_settings is None


async def test_prompts_and_live_transcripts_enforce_tanglish_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from jarvis.brain.prompts import build_system_instruction
    from jarvis.core.tanglish import contains_tamil

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")

    for mode in ("adaptive", "tamil", "english"):
        for reg in ("direct", "respectful_tanglish", "casual_buddy", "formal_butler"):
            p = build_system_instruction(language_mode=mode, persona_register=reg)
            assert contains_tamil(p) is False
            assert "never output tamil unicode script" in p.lower()

    bus = EventBus()
    emitted: list[TranscriptEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: emitted.append(e))
    metrics_out: list[TurnMetrics] = []

    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    engine = GeminiLiveEngine(settings, event_bus=bus)
    engine.set_turn_metrics_callback(metrics_out.append)

    # Stream split Tamil chunks through _handle_server_message
    msg1 = SimpleNamespace(
        server_content=SimpleNamespace(
            input_transcription=SimpleNamespace(text="வணக்", language_code="ta-IN", finished=False),
            output_transcription=None,
            model_turn=None,
            interrupted=False,
            turn_complete=False,
        )
    )
    msg2 = SimpleNamespace(
        server_content=SimpleNamespace(
            input_transcription=SimpleNamespace(text="கம் ", language_code="ta-IN", finished=True),
            output_transcription=SimpleNamespace(text="சரி ", language_code="ta-IN"),
            model_turn=None,
            interrupted=False,
            turn_complete=True,
        )
    )
    await engine._process_server_message(msg1)
    await engine._process_server_message(msg2)

    assert len(emitted) >= 2
    assert all(not contains_tamil(e.text) for e in emitted)
    user_final = [e for e in emitted if e.speaker == "user" and e.is_final]
    jarvis_final = [e for e in emitted if e.speaker == "jarvis" and e.is_final]
    assert user_final and user_final[-1].text == "vanakkam"
    assert jarvis_final and jarvis_final[-1].text == "seri"
    assert metrics_out and metrics_out[-1].jarvis_transcript == "seri"
    assert not contains_tamil(metrics_out[-1].user_transcript)


async def test_gemini_live_grounding_temperature_and_verification_badge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeLiveKey123456")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.grounding_mode = "strict"

    bus = EventBus()
    emitted: list[TranscriptEvent] = []
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: emitted.append(e))
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    engine = GeminiLiveEngine(settings, event_bus=bus)
    cfg = engine._build_live_config("Be accurate.")
    assert cfg.temperature == 0.0

    # Simulate failed tool outcome followed by false success claim
    engine._turn_tool_outcomes.record("conn_gmail_send", {"success": False, "error": "HTTP 403"})
    msg = SimpleNamespace(
        server_content=SimpleNamespace(
            input_transcription=None,
            output_transcription=SimpleNamespace(text="I sent the email.", language_code="en"),
            model_turn=None,
            interrupted=False,
            turn_complete=True,
        )
    )
    await engine._process_server_message(msg)
    final_j = [e for e in emitted if e.speaker == "jarvis" and e.is_final]
    assert final_j and final_j[-1].verification == "action_failed"
    assert any(a.source == "brain.grounding" and "conn_gmail_send" in a.message for a in alerts)
