"""Integration tests for AudioCapture and AudioPlayback stream callbacks & recovery."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis.audio.capture import AudioCapture
from jarvis.audio.devices import AudioDeviceInfo
from jarvis.audio.playback import AudioPlayback
from jarvis.config.settings import AudioConfig
from jarvis.core import AudioLevelEvent, EventBus, InterruptPlaybackEvent, SystemAlertEvent


class _FakeStream:
    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.callback: Callable[..., None] = kwargs["callback"]
        self.finished_callback: Callable[[], None] = kwargs["finished_callback"]
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def close(self) -> None:
        self.closed = True


def _fake_device(kind: str) -> tuple[AudioDeviceInfo, bool]:
    return (
        AudioDeviceInfo(
            index=0,
            name=f"Fake {kind}",
            hostapi="Windows WASAPI",
            max_input_channels=2 if kind == "input" else 0,
            max_output_channels=2 if kind == "output" else 0,
            default_samplerate=48000,
            is_default_input=kind == "input",
            is_default_output=kind == "output",
        ),
        False,
    )


async def test_capture_resamples_48k_stereo_to_16k_mono_and_emits_rms() -> None:
    streams: list[_FakeStream] = []
    bus = EventBus()
    levels: list[AudioLevelEvent] = []
    bus.subscribe(AudioLevelEvent, lambda e: levels.append(e))

    def factory(**kwargs: Any) -> _FakeStream:
        s = _FakeStream(**kwargs)
        streams.append(s)
        return s

    cfg = AudioConfig(chunk_ms=20, rms_emit_hz=50)
    capture = AudioCapture(
        cfg,
        event_bus=bus,
        stream_factory=factory,
        device_resolver=lambda *_a, **_kw: _fake_device("input"),
        format_negotiator=lambda *_a, **_kw: (48000, 2),
    )

    async with capture:
        # 20 ms @ 48 kHz = 960 frames, stereo
        indata = np.full((960, 2), 4000, dtype=np.int16)
        streams[0].callback(indata, 960, None, None)

        async with asyncio.timeout(0.5):
            frame = await capture.read_frame()
        assert frame is not None
        assert len(frame) == 640  # 20 ms @ 16 kHz mono int16

        await asyncio.sleep(0.02)
        await bus.drain()
        assert any(ev.direction == "input" and ev.rms > 0.05 for ev in levels)


async def test_playback_interrupt_flushes_on_event_bus() -> None:
    streams: list[_FakeStream] = []
    bus = EventBus()

    def factory(**kwargs: Any) -> _FakeStream:
        s = _FakeStream(**kwargs)
        streams.append(s)
        return s

    cfg = AudioConfig(chunk_ms=20, prebuffer_ms=40, fade_out_ms=5)
    playback = AudioPlayback(
        cfg,
        event_bus=bus,
        stream_factory=factory,
        device_resolver=lambda *_a, **_kw: _fake_device("output"),
        format_negotiator=lambda *_a, **_kw: (24000, 1),
    )

    async with playback:
        # Enqueue 500 ms of 24 kHz audio
        tone = np.full(12000, 8000, dtype=np.int16).tobytes()
        playback.enqueue(tone)
        assert playback.ring_buffer.available_bytes == 24000

        await bus.publish(InterruptPlaybackEvent(reason="user_spoke"))
        # Only 5 ms fade tail remains (120 samples * 2 = 240 bytes)
        assert playback.ring_buffer.available_bytes == 240

        outdata = np.zeros((480, 1), dtype=np.int16)
        streams[0].callback(outdata, 480, None, None)
        assert outdata[0, 0] == 8000
        assert outdata[119, 0] == 0
        assert outdata[200, 0] == 0

        async with asyncio.timeout(0.5):
            await playback.drain()


async def test_capture_auto_recovers_on_unexpected_stream_finish() -> None:
    streams: list[_FakeStream] = []
    bus = EventBus()
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    def factory(**kwargs: Any) -> _FakeStream:
        s = _FakeStream(**kwargs)
        streams.append(s)
        return s

    capture = AudioCapture(
        AudioConfig(),
        event_bus=bus,
        stream_factory=factory,
        device_resolver=lambda *_a, **_kw: _fake_device("input"),
        format_negotiator=lambda *_a, **_kw: (16000, 1),
    )

    async with capture:
        assert len(streams) == 1
        streams[0].finished_callback()
        await asyncio.sleep(0.4)
        await bus.drain()

        assert len(streams) == 2
        assert any("recovered" in a.message.lower() for a in alerts)
