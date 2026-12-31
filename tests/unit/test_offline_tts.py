"""Tests for Inch 26 neural/warm offline TTS, NDJSON sentence streaming, VLM & Ollama listing."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import wave
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from jarvis.brain.offline_fallback import OfflineFallbackEngine, list_local_ollama_models
from jarvis.brain.offline_tts import (
    KOKORO_MODEL_FILENAME,
    KOKORO_VOICES_FILENAME,
    AutoLocalTTSBackend,
    KokoroOnnxTTSBackend,
    PersistentWinRtTTSWorker,
    _decode_sapi_tts_output,
    pcm16_to_wav_bytes,
    pop_complete_sentences,
    select_sapi_voice,
)
from jarvis.config.settings import load_settings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import TranscriptEvent


def _make_wav_bytes(sample_rate: int = 16000, frames: int = 160) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


def test_sentence_splitter_and_voice_selection_helpers() -> None:
    ready, rem = pop_complete_sentences("Vanakkam Sir! Epdi irukkeenga? Next part")
    assert ready == ["Vanakkam Sir!", "Epdi irukkeenga?"]
    assert rem == "Next part"

    flushed, rem2 = pop_complete_sentences(rem, flush=True)
    assert flushed == ["Next part"]
    assert rem2 == ""

    assert (
        select_sapi_voice(
            "வணக்கம் சார்",
            english_voice="Microsoft David Desktop",
            tamil_voice="Microsoft Valluvar",
        )
        == "Microsoft Valluvar"
    )
    assert (
        select_sapi_voice(
            "Good morning Sir.",
            english_voice="Microsoft David Desktop",
            tamil_voice="Microsoft Valluvar",
        )
        == "Microsoft David Desktop"
    )

    pcm_payload = "PCM:" + base64.b64encode(b"\x02\x00\x03\x00").decode("ascii")
    assert _decode_sapi_tts_output(pcm_payload) == b"\x02\x00\x03\x00"

    wav_payload = "WAV:" + base64.b64encode(_make_wav_bytes(16000, 160)).decode("ascii")
    resampled = _decode_sapi_tts_output(wav_payload)
    assert len(resampled) > 0

    wrapped = pcm16_to_wav_bytes(b"\x01\x00\x02\x00", sample_rate=16000)
    assert wrapped.startswith(b"RIFF")


class _FakePipeStdin:
    def __init__(self, proc: _FakeWarmProc) -> None:
        self._proc = proc
        self.lines: list[str] = []
        self.closed = False

    def write(self, data: str) -> int:
        self.lines.append(data)
        self._proc.on_write(data)
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _FakePipeStdout:
    def __init__(self) -> None:
        self.queue: list[str] = []

    def readline(self) -> str:
        if not self.queue:
            return ""
        return self.queue.pop(0)


class _FakeWarmProc:
    def __init__(self, fail_first: bool = False) -> None:
        self.stdin = _FakePipeStdin(self)
        self.stdout = _FakePipeStdout()
        self.terminated = False
        self.fail_first = fail_first
        self.calls = 0

    def poll(self) -> int | None:
        return 1 if self.terminated else None

    def on_write(self, line: str) -> None:
        self.calls += 1
        req = json.loads(line.strip())
        _ = req
        if self.fail_first and self.calls == 1:
            return  # simulate empty stdout pipe break
        pcm = "PCM:" + base64.b64encode(b"\x05\x00\x06\x00").decode("ascii")
        self.stdout.queue.append(pcm + "\n")

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float = 1.0) -> int:
        _ = timeout
        return 0


async def test_persistent_winrt_worker_reuses_process_restarts_and_closes() -> None:
    procs: list[_FakeWarmProc] = []

    def _factory() -> _FakeWarmProc:
        p = _FakeWarmProc(fail_first=(len(procs) == 0))
        procs.append(p)
        return p

    worker = PersistentWinRtTTSWorker(popen_factory=_factory)
    # First call triggers retry on pipe break, spawns second worker and succeeds
    audio1 = await worker.synthesize("Hello Sir.")
    assert audio1 == b"\x05\x00\x06\x00"
    assert len(procs) == 2

    # Second call reuses warm second worker
    audio2 = await worker.synthesize("Vanakkam.")
    assert audio2 == b"\x05\x00\x06\x00"
    assert len(procs) == 2
    assert procs[1].calls == 2

    worker.close()
    assert procs[1].terminated is True


class _FakeKokoro:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def create(self, text: str, *, voice: str, speed: float, lang: str) -> tuple[Any, int]:
        _ = (speed, lang)
        self.calls.append((text, voice))
        return np.array([0.25, -0.25, 0.5, -0.5], dtype=np.float32), 24000


class _RecordingTTS:
    def __init__(self, out: bytes = b"\x09\x00") -> None:
        self.spoken: list[str] = []
        self.out = out
        self.closed = False

    async def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return self.out

    def close(self) -> None:
        self.closed = True


async def test_kokoro_backend_synthesizes_delegates_tamil_and_handles_wdac_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    kokoro_dir = settings.cache_path / "kokoro"
    kokoro_dir.mkdir(parents=True, exist_ok=True)
    (kokoro_dir / KOKORO_MODEL_FILENAME).write_bytes(b"stub")
    (kokoro_dir / KOKORO_VOICES_FILENAME).write_bytes(b"stub")

    fallback = _RecordingTTS(b"\x11\x00")
    fake_engine = _FakeKokoro()
    backend = KokoroOnnxTTSBackend(
        settings,
        tamil_fallback=fallback,
        kokoro_factory=lambda _m, _v: fake_engine,
    )

    pcm_en = await backend.synthesize("Good afternoon **Sir**.")
    assert len(pcm_en) == 8
    assert fake_engine.calls == [("Good afternoon Sir .", "af_heart")]
    assert fallback.spoken == []

    # Tamil text automatically delegates to WinRT/SAPI fallback
    pcm_ta = await backend.synthesize("வணக்கம் சார்")
    assert pcm_ta == b"\x11\x00"
    assert fallback.spoken == ["வணக்கம் சார்"]

    # Simulate WDAC DLL load block during Kokoro init -> graceful soft fallback
    def _wdac_fail(_m: Path, _v: Path) -> Any:
        raise OSError("An Application Control policy has blocked this file.")

    broken = KokoroOnnxTTSBackend(settings, tamil_fallback=fallback, kokoro_factory=_wdac_fail)
    assert await broken.synthesize("Fallback works.") == b"\x11\x00"
    assert "Fallback works." in fallback.spoken


async def test_auto_local_tts_respects_mode_and_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    warm = _RecordingTTS(b"warm")
    sapi = _RecordingTTS(b"sapi")
    kokoro = KokoroOnnxTTSBackend(settings, tamil_fallback=warm)

    auto = AutoLocalTTSBackend(settings, kokoro=kokoro, warm_winrt=warm, sapi=sapi)  # type: ignore[arg-type]
    settings.offline.tts_backend = "none"
    assert await auto.synthesize("silent") == b""

    settings.offline.tts_backend = "sapi5"
    assert await auto.synthesize("sapi test") == b"sapi"

    settings.offline.tts_backend = "winrt_warm"
    assert await auto.synthesize("warm test") == b"warm"

    auto.close()
    assert warm.closed is True


async def test_offline_ndjson_sentence_streaming_vision_and_model_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.offline.ollama_vision_model = "qwen2.5vl:3b"
    settings.offline.stream_sentences = True

    ndjson_lines = [
        json.dumps({"message": {"role": "assistant", "content": "First sentence. "}}),
        json.dumps({"message": {"role": "assistant", "content": "Second sentence? Final"}}),
        json.dumps(
            {
                "message": {"role": "assistant", "content": " bit!"},
                "done": True,
                "prompt_eval_count": 14,
                "eval_count": 9,
            }
        ),
    ]
    ndjson_body = "\n".join(ndjson_lines) + "\n"
    captured_payloads: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "gemma3:4b"}, {"name": "qwen2.5vl:3b"}]},
            )
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(payload)
            return httpx.Response(
                200,
                content=ndjson_body.encode("utf-8"),
                headers={"content-type": "application/x-ndjson"},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)

    def _client_factory(timeout: float = 30.0, **kwargs: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport, timeout=timeout, **kwargs)

    models = await list_local_ollama_models(
        settings.offline.ollama_base_url, http_client_factory=_client_factory
    )
    assert models == ["gemma3:4b", "qwen2.5vl:3b"]

    bus = EventBus()
    transcripts: list[TranscriptEvent] = []
    done_event = asyncio.Event()

    def _on_tx(e: TranscriptEvent) -> None:
        transcripts.append(e)
        if e.speaker == "jarvis" and e.is_final:
            done_event.set()

    bus.subscribe(TranscriptEvent, _on_tx)
    tts = _RecordingTTS(b"\x01\x00\x02\x00")
    metrics_seen: list[Any] = []
    audio_seen: list[bytes] = []

    engine = OfflineFallbackEngine(
        settings,
        event_bus=bus,
        tts_backend=tts,
        http_client_factory=_client_factory,
    )
    engine.set_audio_callback(lambda b: audio_seen.append(b))
    engine.set_turn_metrics_callback(lambda m: metrics_seen.append(m))

    await engine.connect("System prompt")
    await engine.send_video_frame(b"\xff\xd8\xff\xe0jpegbytes")
    await engine.send_text("What is on screen?")
    async with asyncio.timeout(2.0):
        await done_event.wait()
    await asyncio.sleep(0.02)
    await engine.disconnect()

    assert tts.closed is True
    # Vision model chosen when frame present + image attached base64
    assert captured_payloads[0]["model"] == "qwen2.5vl:3b"
    assert captured_payloads[0]["stream"] is True
    assert captured_payloads[0]["messages"][-1]["images"] == [
        base64.b64encode(b"\xff\xd8\xff\xe0jpegbytes").decode("ascii")
    ]
    # Streamed sentence-by-sentence in order
    assert tts.spoken == ["First sentence.", "Second sentence?", "Final bit!"]
    assert len(audio_seen) == 3
    assert metrics_seen[-1].prompt_tokens == 14
    assert metrics_seen[-1].response_tokens == 9
    assert metrics_seen[-1].total_tokens == 23
    assert transcripts[-1].text == "First sentence. Second sentence? Final bit!"
