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


async def test_audio_start_falls_back_to_default_on_stream_open_error() -> None:
    import sounddevice as sd

    from jarvis.audio.capture import AudioCapture
    from jarvis.audio.playback import AudioPlayback
    from jarvis.config.settings import AudioConfig

    devs = [
        *_sample_devices(),
        AudioDeviceInfo(
            index=16,
            name=r"Input (@System32\drivers\btha2dp.sys,#1;(OnePlus Nord Buds 4 Pro))",
            hostapi="Windows WDM-KS",
            max_input_channels=2,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]
    bus = EventBus()
    alerts: list[SystemAlertEvent] = []
    bus.subscribe(SystemAlertEvent, lambda e: alerts.append(e))

    class _FakeStream:
        def __init__(self, device: int) -> None:
            self.device = device
            self.closed = False

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    class _StartFailStream(_FakeStream):
        def start(self) -> None:
            raise sd.PortAudioError("Error starting stream: Invalid device", -9996)

    created_streams: list[_FakeStream] = []

    def _in_factory(*, device: int, **_kwargs: object) -> _FakeStream:
        if device == 16:
            raise sd.PortAudioError("Error opening InputStream: Invalid device", -9996)
        s = _FakeStream(device)
        created_streams.append(s)
        return s

    def _out_factory(*, device: int, **_kwargs: object) -> _FakeStream:
        if device == 16:
            s = _StartFailStream(device)
            created_streams.append(s)
            return s
        s = _FakeStream(device)
        created_streams.append(s)
        return s

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(input_device=16, output_device=16)
    cap = AudioCapture(
        cfg,
        event_bus=bus,
        stream_factory=_in_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )
    play = AudioPlayback(
        cfg,
        event_bus=bus,
        stream_factory=_out_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )

    await cap.start()
    await play.start()
    await asyncio.sleep(0.01)
    await bus.drain()

    assert cap.device is not None and cap.device.index == 0
    assert play.device is not None and play.device.index == 1
    # Failed stream created on playback device 16 must be closed before fallback.
    assert created_streams[1].device == 16 and created_streams[1].closed is True
    # User config stays intact; warning alerts are emitted for both fallbacks.
    assert cfg.input_device == 16
    assert cfg.output_device == 16
    assert len(alerts) == 2
    assert all(a.level == "warning" for a in alerts)
    assert "falling back to 'Intel Digital Mic' (#0)" in alerts[0].message
    assert "falling back to 'Realtek HD Speakers' (#1)" in alerts[1].message

    # Explicit switch_device() must still fail and roll back rather than silently falling back.
    with pytest.raises(sd.PortAudioError):
        await cap.switch_device(16)
    assert cap.device is not None and cap.device.index == 0
    with pytest.raises(sd.PortAudioError):
        await play.switch_device(16)
    assert play.device is not None and play.device.index == 1

    await cap.stop()
    await play.stop()


async def test_audio_start_reraises_when_default_device_fails() -> None:
    import sounddevice as sd

    from jarvis.audio.capture import AudioCapture
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()

    def _always_fail(*, device: int, **_kwargs: object) -> object:
        raise sd.PortAudioError("No host audio", -9996)

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cap = AudioCapture(
        AudioConfig(input_device=None),
        stream_factory=_always_fail,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )
    with pytest.raises(sd.PortAudioError):
        await cap.start()


async def test_stale_finished_callback_ignored_after_switch() -> None:
    from jarvis.audio.capture import AudioCapture
    from jarvis.audio.playback import AudioPlayback
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()
    in_callbacks: list[object] = []
    out_callbacks: list[object] = []
    in_opens: list[int] = []
    out_opens: list[int] = []

    class _FakeStream:
        def __init__(self, device: int) -> None:
            self.device = device

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def _in_factory(*, device: int, finished_callback: object = None, **_kw: object) -> object:
        in_opens.append(device)
        in_callbacks.append(finished_callback)
        return _FakeStream(device)

    def _out_factory(*, device: int, finished_callback: object = None, **_kw: object) -> object:
        out_opens.append(device)
        out_callbacks.append(finished_callback)
        return _FakeStream(device)

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(input_device=0, output_device=1)
    cap = AudioCapture(
        cfg,
        stream_factory=_in_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )
    play = AudioPlayback(
        cfg,
        stream_factory=_out_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )

    await cap.start()
    await play.start()
    await cap.switch_device(2)
    await play.switch_device(2)

    # Simulate delayed PortAudio finished_callback from the closed old streams (index 0 / 1).
    in_callbacks[0]()  # type: ignore[operator]
    out_callbacks[0]()  # type: ignore[operator]
    await asyncio.sleep(0.05)

    # No spurious recovery or extra stream open should occur.
    assert in_opens == [0, 2]
    assert out_opens == [1, 2]
    assert cap._recovering is False
    assert play._recovering is False

    await cap.stop()
    await play.stop()


def test_resolve_default_prefers_wasapi_with_mme_truncation_and_avoids_wdm_ks() -> None:
    from jarvis.audio.devices import _hostapi_rank

    assert _hostapi_rank("Windows WASAPI") == 0
    assert _hostapi_rank("Windows DirectSound") == 1
    assert _hostapi_rank("MME") == 2
    assert _hostapi_rank("ALSA") == 10
    assert _hostapi_rank("Windows WDM-KS") == 99

    devs = [
        AudioDeviceInfo(
            index=1,
            name="Microphone Array (Intel® Smart ",
            hostapi="MME",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=44100,
            is_default_input=True,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=3,
            name="Headphones (OnePlus Nord Buds 4",
            hostapi="MME",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=44100,
            is_default_input=False,
            is_default_output=True,
        ),
        AudioDeviceInfo(
            index=10,
            name="Microphone Array (Intel® Smart Sound Technology for Digital Microphones)",
            hostapi="Windows WDM-KS",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=12,
            name="Microphone Array (Intel® Smart Sound Technology for Digital Microphones)",
            hostapi="Windows WASAPI",
            max_input_channels=2,
            max_output_channels=0,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=14,
            name="Headphones (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WDM-KS",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=15,
            name="Headphones (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]

    in_dev, in_fb = resolve_device(None, "input", devices=devs)
    assert in_dev.index == 12
    assert in_dev.hostapi == "Windows WASAPI"
    assert in_fb is False

    out_dev, out_fb = resolve_device("   ", "output", devices=devs)
    assert out_dev.index == 15
    assert out_dev.hostapi == "Windows WASAPI"
    assert out_fb is False

    # No WASAPI match exists -> fall back to OS default (never select WDM-KS).
    no_wasapi = [d for d in devs if d.hostapi != "Windows WASAPI"]
    fallback_in, fb = resolve_device(None, "input", devices=no_wasapi)
    assert fallback_in.index == 1
    assert fb is False

    # Explicit numeric index still resolves directly.
    explicit_mme, fb = resolve_device(3, "output", devices=devs)
    assert explicit_mme.index == 3
    assert fb is False

    # Substring match sorts by (hostapi_rank, is_default, index).
    sub_in, fb = resolve_device("Intel", "input", devices=devs)
    assert sub_in.index == 12
    assert fb is False


async def test_capture_low_latency_and_off_thread_dsp_frames() -> None:
    import numpy as np

    from jarvis.audio.capture import AudioCapture
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()
    stream_kwargs: list[dict[str, object]] = []
    captured_cb: dict[str, object] = {}

    class _FakeStream:
        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def _factory(**kwargs: object) -> _FakeStream:
        stream_kwargs.append(dict(kwargs))
        captured_cb["cb"] = kwargs["callback"]
        return _FakeStream()

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(input_device=0, low_latency_streams=True, dsp_enabled=True)
    cap = AudioCapture(
        cfg,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 2),
    )

    await cap.start()
    assert stream_kwargs[0]["latency"] == "low"

    # Feed 48 kHz stereo 20 ms chunks (960 frames x 2 ch) into callback.
    cb = captured_cb["cb"]
    assert callable(cb)
    t = np.arange(960, dtype=np.float64) / 48000.0
    mono_wave = np.clip(np.rint(np.sin(2.0 * np.pi * 440.0 * t) * 4000.0), -32768, 32767)
    stereo_chunk = np.column_stack([mono_wave, mono_wave]).astype(np.int16)

    for _ in range(6):
        cb(stereo_chunk, 960, None, None)

    # Callback itself must NOT populate the processed frame queue synchronously.
    assert cap._queue is not None and cap._queue.empty()

    # Yield to event loop so _dsp_worker_loop processes the raw chunks.
    frames: list[bytes] = []
    for _ in range(4):
        async with asyncio.timeout(1.0):
            frame = await cap.read_frame()
        assert frame is not None
        assert len(frame) == 640  # 20 ms @ 16 kHz mono int16
        frames.append(frame)

    assert len(frames) == 4
    await cap.stop()

    # TypeError retry path when a custom stream factory does not accept latency=...
    retry_calls: list[dict[str, object]] = []

    def _no_latency_factory(
        *,
        device: int,
        samplerate: int,
        channels: int,
        dtype: str,
        blocksize: int,
        callback: object,
        finished_callback: object,
    ) -> _FakeStream:
        retry_calls.append({"device": device, "samplerate": samplerate, "channels": channels})
        return _FakeStream()

    cap_retry = AudioCapture(
        cfg,
        stream_factory=_no_latency_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )
    await cap_retry.start()
    assert len(retry_calls) == 1
    assert retry_calls[0]["device"] == 0
    await cap_retry.stop()


async def test_playback_low_latency_and_stateful_resampler() -> None:
    import numpy as np

    from jarvis.audio.playback import AudioPlayback
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()
    stream_kwargs: list[dict[str, object]] = []

    class _FakeStream:
        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def _factory(**kwargs: object) -> _FakeStream:
        stream_kwargs.append(dict(kwargs))
        return _FakeStream()

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(output_device=1, low_latency_streams=True, prebuffer_ms=0)
    play = AudioPlayback(
        cfg,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )

    await play.start()
    assert stream_kwargs[0]["latency"] == "low"
    first_resampler = play._resampler

    # Enqueue two contiguous 20 ms chunks of a 440 Hz sine at 24 kHz -> 48 kHz.
    n = 480
    t1 = np.arange(0, n, dtype=np.float64) / 24000.0
    t2 = np.arange(n, 2 * n, dtype=np.float64) / 24000.0
    c1 = np.clip(np.rint(np.sin(2.0 * np.pi * 440.0 * t1) * 12000.0), -32768, 32767).astype("<i2")
    c2 = np.clip(np.rint(np.sin(2.0 * np.pi * 440.0 * t2) * 12000.0), -32768, 32767).astype("<i2")

    written1 = play.enqueue(c1.tobytes())
    written2 = play.enqueue(c2.tobytes())
    assert written1 > 0 and written2 > 0

    out_bytes, underrun = play.ring_buffer.read(written1 + written2)
    assert underrun is False
    out_samples = np.frombuffer(out_bytes, dtype="<i2").astype(np.float64)
    # Check smooth continuity across the chunk seam (no click jump).
    seam = written1 // 2
    assert seam > 0 and seam < out_samples.size
    max_step = float(np.max(np.abs(np.diff(out_samples[max(0, seam - 8) : seam + 8]))))
    # For 440 Hz at 48 kHz amp 12000, ideal max sample-to-sample diff is ~691.
    assert max_step < 1500.0

    # Reopening/switching rebuilds the stateful resampler.
    await play.switch_device(2)
    assert play._resampler is not first_resampler
    assert play.hardware_format == (48000, 1)

    await play.stop()

    # TypeError retry path when stream factory does not accept latency=...
    retry_calls: list[int] = []

    def _no_latency_factory(
        *,
        device: int,
        samplerate: int,
        channels: int,
        dtype: str,
        blocksize: int,
        callback: object,
        finished_callback: object,
    ) -> _FakeStream:
        retry_calls.append(device)
        return _FakeStream()

    play_retry = AudioPlayback(
        cfg,
        stream_factory=_no_latency_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )
    await play_retry.start()
    assert retry_calls == [2]
    await play_retry.stop()


async def test_capture_uses_blocksize_zero_and_hfp_transparent_dsp() -> None:
    from jarvis.audio.capture import AudioCapture
    from jarvis.config.settings import AudioConfig

    hfp_mic = AudioDeviceInfo(
        index=15,
        name="Headset (OnePlus Nord Buds 4 Pro)",
        hostapi="Windows WASAPI",
        max_input_channels=1,
        max_output_channels=0,
        default_samplerate=16000,
        is_default_input=False,
        is_default_output=False,
    )
    sys_mic = AudioDeviceInfo(
        index=14,
        name="Microphone Array (Intel® Smart Sound Technology for Digital Microphones)",
        hostapi="Windows WASAPI",
        max_input_channels=2,
        max_output_channels=0,
        default_samplerate=48000,
        is_default_input=True,
        is_default_output=False,
    )
    devs = [sys_mic, hfp_mic]
    stream_kwargs: list[dict[str, object]] = []

    class _FakeStream:
        latency = 0.022

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def _factory(**kwargs: object) -> _FakeStream:
        stream_kwargs.append(dict(kwargs))
        return _FakeStream()

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(input_device=15, low_latency_streams=True, dsp_enabled=True)
    cap = AudioCapture(
        cfg,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (d.default_samplerate, 1),
    )

    await cap.start()
    assert stream_kwargs[0]["blocksize"] == 0
    assert stream_kwargs[0]["latency"] == "low"
    assert cap._preprocessor.config.transparent is True

    await cap.switch_device(14)
    assert stream_kwargs[1]["blocksize"] == 0
    assert cap._preprocessor.config.transparent is False
    await cap.stop()

    cfg_fixed = AudioConfig(input_device=14, low_latency_streams=False, chunk_ms=20)
    cap_fixed = AudioCapture(
        cfg_fixed,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )
    await cap_fixed.start()
    assert stream_kwargs[2]["blocksize"] == 960
    assert "latency" not in stream_kwargs[2]
    await cap_fixed.stop()


async def test_playback_uses_blocksize_zero_when_low_latency() -> None:
    from jarvis.audio.playback import AudioPlayback
    from jarvis.config.settings import AudioConfig

    devs = _sample_devices()
    stream_kwargs: list[dict[str, object]] = []

    class _FakeStream:
        latency = 0.021

        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def _factory(**kwargs: object) -> _FakeStream:
        stream_kwargs.append(dict(kwargs))
        return _FakeStream()

    def _resolver(
        spec: str | int | None, kind: str, **_kwargs: object
    ) -> tuple[AudioDeviceInfo, bool]:
        return resolve_device(spec, kind, devices=devs)  # type: ignore[arg-type]

    cfg = AudioConfig(output_device=1, low_latency_streams=True)
    play = AudioPlayback(
        cfg,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )
    await play.start()
    assert stream_kwargs[0]["blocksize"] == 0
    assert stream_kwargs[0]["latency"] == "low"
    await play.stop()

    cfg_fixed = AudioConfig(output_device=1, low_latency_streams=False, chunk_ms=20)
    play_fixed = AudioPlayback(
        cfg_fixed,
        stream_factory=_factory,
        device_resolver=_resolver,
        format_negotiator=lambda d, _r, _k, preferred_channels=1: (48000, 1),
    )
    await play_fixed.start()
    assert stream_kwargs[1]["blocksize"] == 960
    assert "latency" not in stream_kwargs[1]
    await play_fixed.stop()
