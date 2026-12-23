"""Unit tests for audio device resolution, fallback alerts, and rate negotiation."""

from __future__ import annotations

import asyncio

import pytest

from jarvis.audio.devices import (
    AudioDeviceError,
    AudioDeviceInfo,
    negotiate_stream_format,
    resolve_device,
)
from jarvis.core import EventBus, SystemAlertEvent


def _sample_devices() -> list[AudioDeviceInfo]:
    return [
        AudioDeviceInfo(
            index=0,
            name="Intel Digital Mic",
            hostapi="Windows WASAPI",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=48000,
            is_default_input=True,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=1,
            name="Realtek HD Speakers",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=True,
        ),
        AudioDeviceInfo(
            index=2,
            name="Sony WH-1000XM5 Headset",
            hostapi="MME",
            max_input_channels=1,
            max_output_channels=2,
            default_samplerate=44100,
            is_default_input=False,
            is_default_output=False,
        ),
    ]


def test_resolve_device_by_default_index_and_substring() -> None:
    devs = _sample_devices()

    dev_default, fb = resolve_device(None, "input", devices=devs)
    assert dev_default.index == 0
    assert fb is False

    dev_sub, fb = resolve_device("Sony", "output", devices=devs)
    assert dev_sub.index == 2
    assert fb is False

    dev_idx, fb = resolve_device(2, "input", devices=devs)
    assert dev_idx.index == 2
    assert fb is False


async def test_resolve_missing_device_falls_back_and_emits_alert() -> None:
    devs = _sample_devices()
    bus = EventBus()
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    loop = asyncio.get_running_loop()
    dev, fell_back = resolve_device(
        "Unplugged USB Mic", "input", event_bus=bus, loop=loop, devices=devs
    )
    await asyncio.sleep(0.01)
    await bus.drain()

    assert fell_back is True
    assert dev.index == 0
    assert len(alerts) == 1
    assert alerts[0].level == "warning"


def test_resolve_raises_when_no_matching_direction_exists() -> None:
    with pytest.raises(AudioDeviceError):
        resolve_device(None, "input", devices=[])


def test_negotiate_stream_format_falls_back_to_supported_native_rate() -> None:
    dev = _sample_devices()[0]

    def fake_checker(*, device: int, samplerate: int, channels: int, dtype: str) -> None:
        assert device == 0
        assert dtype == "int16"
        if samplerate != 48000 or channels != 2:
            raise RuntimeError("unsupported")

    rate, channels = negotiate_stream_format(
        dev,
        preferred_rate=16000,
        kind="input",
        preferred_channels=1,
        settings_checker=fake_checker,
    )
    assert (rate, channels) == (48000, 2)


async def test_audio_capture_and_playback_switch_device_and_rollback() -> None:
    from jarvis.audio.capture import AudioCapture
    from jarvis.audio.playback import AudioPlayback
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()

    class _FakeStream:
        def __init__(self, device: int) -> None:
            self.device = device
            self.started = False
            self.stopped = False
            self.closed = False

        def start(self) -> None:
            self.started = True

        def stop(self) -> None:
            self.stopped = True

        def close(self) -> None:
            self.closed = True

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        if spec == "BrokenDevice":
            raise AudioDeviceError("No such device")
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    opened: list[int] = []

    def _stream_factory(*, device: int, **_kwargs: object) -> _FakeStream:
        opened.append(device)
        return _FakeStream(device)

    cfg = AudioConfig(input_device=0, output_device=1)
    cap = AudioCapture(
        cfg,
        stream_factory=_stream_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )
    play = AudioPlayback(
        cfg,
        stream_factory=_stream_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )

    await cap.start()
    await play.start()

    new_in = await cap.switch_device(2)
    new_out = await play.switch_device("Sony")
    assert new_in is not None and new_in.index == 2
    assert new_out is not None and new_out.index == 2
    assert cfg.input_device == 2
    assert cfg.output_device == "Sony"

    # Rollback cleanly on device open failure
    with pytest.raises(AudioDeviceError):
        await cap.switch_device("BrokenDevice")
    assert cfg.input_device == 2
    assert cap.device is not None and cap.device.index == 2

    await cap.stop()
    await play.stop()
