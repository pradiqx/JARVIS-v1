"""Unit tests for Inch 15 OfflineFallbackEngine, SAPI5 helpers, and Ollama tool schemas."""

from __future__ import annotations

import asyncio
import base64
import json
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis.brain.base import ToolCallPayload, ToolResultPayload, TurnMetrics
from jarvis.brain.offline_fallback import (
    OfflineFallbackEngine,
    _decode_sapi_tts_output,
    pcm16_to_wav_bytes,
    select_sapi_voice,
)
from jarvis.config.settings import load_settings
from jarvis.core import EventBus, InterruptPlaybackEvent, TranscriptEvent
from jarvis.security.tiers import RiskTier
from jarvis.tools import BaseTool, ToolRegistry, ToolResult
from jarvis.tools.base import EmptyArgs


class _StubLocalTool(BaseTool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"Stub {name}"
        self.risk_tier = RiskTier.SAFE
        self.args_schema = EmptyArgs

    async def execute(self, args: EmptyArgs) -> ToolResult:
        return ToolResult(success=True, data={"tool": self.name})


class _StubSTT:
    def __init__(self, transcripts: list[str]) -> None:
        self._transcripts = list(transcripts)
        self.calls: list[int] = []

    async def transcribe(self, pcm_16khz: bytes) -> str:
        self.calls.append(len(pcm_16khz))
        return self._transcripts.pop(0) if self._transcripts else ""


class _StubTTS:
    def __init__(self, pcm_bytes: bytes = b"\x01\x02" * 600) -> None:
        self._pcm = pcm_bytes
        self.spoken: list[str] = []

    async def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return self._pcm


def test_select_sapi_voice_pcm_wav_and_ollama_tool_filter() -> None:
    assert (
        select_sapi_voice(
            "வணக்கம் Sir",
            english_voice="Microsoft David Desktop",
            tamil_voice="Microsoft Valluvar",
        )
        == "Microsoft Valluvar"
    )
    assert (
        select_sapi_voice(
            "Vanakkam Sir",
            english_voice="Microsoft David Desktop",
            tamil_voice="Microsoft Valluvar",
        )
        == "Microsoft David Desktop"
    )

    wav_bytes = pcm16_to_wav_bytes(b"\x00\x01" * 160, sample_rate=16000)
    with wave.open(BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 16000
        assert wf.getsampwidth() == 2

    decoded_pcm = _decode_sapi_tts_output("PCM:" + base64.b64encode(b"\x01\x02" * 80).decode())
    assert decoded_pcm == b"\x01\x02" * 80

    decoded_wav = _decode_sapi_tts_output("WAV:" + base64.b64encode(wav_bytes).decode())
    assert len(decoded_wav) == 240 * 2  # 10 ms at 16 kHz resampled -> 10 ms at 24 kHz mono int16

    reg = ToolRegistry()
    reg.register(_StubLocalTool("get_current_time"))
    reg.register(_StubLocalTool("web_search"))
    ollama_tools = reg.build_ollama_tools(allowed_names={"get_current_time"})
    assert len(ollama_tools) == 1
    assert ollama_tools[0]["function"]["name"] == "get_current_time"


async def test_offline_engine_tool_loop_audio_stt_tts_and_barge_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()

    transcripts: list[TranscriptEvent] = []
    interrupts: list[InterruptPlaybackEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: transcripts.append(e))
    bus.subscribe(InterruptPlaybackEvent, lambda e: interrupts.append(e))

    ollama_requests: list[dict[str, Any]] = []
    responses_queue = [
        httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "function": {"name": "get_current_time", "arguments": "{}"},
                        }
                    ],
                }
            },
        ),
        httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "Time ippo 10:30 PM Sir.",
                }
            },
        ),
        # Turn 2: HTTP 400 when tools included -> retries automatically without tools
        httpx.Response(400, json={"error": "tools unsupported"}),
        httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": "Vanakkam! Offline-la ready-a irukken.",
                }
            },
        ),
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        ollama_requests.append(json.loads(request.content.decode("utf-8")))
        return responses_queue.pop(0)

    transport = httpx.MockTransport(_handler)
    stt = _StubSTT(["Vanakkam Jarvis"])
    tts = _StubTTS(pcm_bytes=b"\x01\x02" * 1000)

    engine = OfflineFallbackEngine(
        settings,
        event_bus=bus,
        stt_backend=stt,
        tts_backend=tts,
        http_client_factory=lambda timeout: httpx.AsyncClient(transport=transport, timeout=timeout),
    )

    audio_out: list[bytes] = []
    metrics_out: list[TurnMetrics] = []
    engine.set_audio_callback(audio_out.append)
    engine.set_turn_metrics_callback(metrics_out.append)

    async def _on_tool_calls(calls: list[ToolCallPayload]) -> None:
        await engine.send_tool_responses(
            [
                ToolResultPayload(call_id=c.call_id, name=c.name, response={"time": "22:30"})
                for c in calls
            ]
        )

    engine.set_tool_call_callback(_on_tool_calls)

    reg = ToolRegistry()
    reg.register(_StubLocalTool("get_current_time"))
    await engine.connect("Be concise", tools=reg.build_ollama_tools())
    assert engine.is_connected is True

    # Turn 1: text query triggering Ollama tool call -> TTS PCM output
    await engine.send_text("What time is it?")
    await asyncio.sleep(0.08)

    assert len(ollama_requests) == 2
    assert "tools" in ollama_requests[0]
    assert tts.spoken[-1] == "Time ippo 10:30 PM Sir."
    assert sum(len(chunk) for chunk in audio_out) == 2000
    assert len(metrics_out) == 1
    assert metrics_out[0].ttfa_ms is not None

    # Turn 2: 16 kHz audio utterance -> STT -> HTTP 400 tools fallback -> reply
    audio_out.clear()
    await engine.send_audio(b"\x02\x00" * 2400)
    await engine.send_audio_end()
    await asyncio.sleep(0.08)

    assert len(stt.calls) == 1
    assert any(t.speaker == "user" and t.text == "Vanakkam Jarvis" for t in transcripts)
    assert any("Offline-la ready-a irukken" in t.text for t in transcripts)

    # Barge-in cancellation emits InterruptPlaybackEvent cleanly
    await engine.cancel_active_turn()
    assert len(interrupts) == 1

    await engine.disconnect()
    assert engine.is_connected is False


@pytest.mark.asyncio
async def test_offline_engine_transliterates_transcripts_but_keeps_raw_tts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.core.tanglish import contains_tamil

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.offline.stream_sentences = False
    settings.offline.ollama_model = "qwen2.5:3b"

    bus = EventBus()
    transcripts: list[TranscriptEvent] = []
    metrics_out: list[TurnMetrics] = []
    bus.subscribe(TranscriptEvent, lambda e: transcripts.append(e))

    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": "வணக்கம் சார், சரி."}},
        )

    stt = _StubSTT(["வணக்கம் சார்"])
    tts = _StubTTS(pcm_bytes=b"\x01\x02" * 500)
    engine = OfflineFallbackEngine(
        settings,
        event_bus=bus,
        stt_backend=stt,
        tts_backend=tts,
        http_client_factory=lambda _t: httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
    )
    engine.set_turn_metrics_callback(metrics_out.append)
    await engine.connect("Tanglish only")

    # Voice STT in Tamil script -> emitted as Tanglish; TTS gets raw Tamil for Microsoft Valluvar.
    await engine.send_audio(b"\x02\x00" * 2400)
    await engine.send_audio_end()
    await asyncio.sleep(0.08)

    assert tts.spoken[-1] == "வணக்கம் சார், சரி."
    assert all(not contains_tamil(t.text) for t in transcripts)
    assert any(t.speaker == "user" and t.text == "vanakkam sir" for t in transcripts)
    assert any(t.speaker == "jarvis" and t.text == "vanakkam sir, seri." for t in transcripts)
    assert metrics_out and not contains_tamil(metrics_out[-1].jarvis_transcript)
    assert all(not contains_tamil(str(m.get("content", ""))) for m in engine._history)

    await engine.disconnect()


@pytest.mark.asyncio
async def test_offline_grounding_temperature_and_single_retry_on_contradiction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.core.events import SystemAlertEvent

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.offline.stream_sentences = False
    settings.offline.ollama_model = "qwen2.5:3b"
    settings.brain.grounding_mode = "strict"

    bus = EventBus()
    transcripts: list[TranscriptEvent] = []
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(TranscriptEvent, lambda e: transcripts.append(e))
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    bodies: list[dict[str, Any]] = []
    queue = [
        {"message": {"role": "assistant", "content": "I deleted the file."}},
        {"message": {"role": "assistant", "content": "I still have not run any deletion tool."}},
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json=queue.pop(0) if queue else {"message": {"content": "ok"}})

    engine = OfflineFallbackEngine(
        settings,
        event_bus=bus,
        stt_backend=_StubSTT([]),
        tts_backend=_StubTTS(pcm_bytes=b"\x01\x02" * 200),
        http_client_factory=lambda _t: httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
    )
    await engine.connect("Strict grounding.")
    await engine.send_text("Delete notes.txt")
    await asyncio.sleep(0.1)

    # 1. Both initial and retry calls sent deterministic temperature=0.0
    assert len(bodies) == 2
    assert bodies[0]["options"]["temperature"] == 0.0
    assert bodies[1]["options"]["temperature"] == 0.0
    assert any(
        "FACTUAL CORRECTION REQUIRED" in str(m.get("content", "")) for m in bodies[1]["messages"]
    )
    # 2. Retry succeeded with honest answer; transient system correction dropped from history
    jarvis_msgs = [t for t in transcripts if t.speaker == "jarvis" and t.is_final]
    assert jarvis_msgs and "not run any deletion tool" in jarvis_msgs[-1].text
    assert all(
        "FACTUAL CORRECTION REQUIRED" not in str(m.get("content", "")) for m in engine._history
    )
    assert alerts == []

    await engine.disconnect()
