"""Unit tests for SileroVADDetector cursor compaction, EchoGuard smart mode, and SessionManager."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from jarvis.audio.devices import AudioDeviceInfo
from jarvis.audio.earbuds import ResolvedAudioRoute
from jarvis.audio.echo_guard import EchoGuard
from jarvis.audio.vad import _VAD_FRAME_BYTES, _VAD_FRAME_SAMPLES, SileroVADDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import AssistantState
from jarvis.native_app._bridge_audio_pc import _resolve_device_setting_value


class _SequenceVADModel:
    def __init__(self, scores: list[float]) -> None:
        self._scores = list(scores)
        self.calls = 0
        self.reset_calls = 0

    def predict(self, samples: Any, frame_size: int = _VAD_FRAME_SAMPLES) -> float:
        assert len(samples) == frame_size
        score = self._scores[min(self.calls, len(self._scores) - 1)]
        self.calls += 1
        return score

    def reset_states(self) -> None:
        self.reset_calls += 1


class _TrackingVAD(SileroVADDetector):
    def __init__(self, cache_dir: Path) -> None:
        super().__init__(cache_dir=cache_dir, model_factory=lambda _d: _SequenceVADModel([0.1]))
        self.reset_count = 0

    def reset(self) -> None:
        self.reset_count += 1
        super().reset()


class _FakeCapture:
    def __init__(self) -> None:
        self._active_spec: Any = None
        self.is_running = False
        self.switch_calls: list[tuple[Any, bool]] = []
        self.recovery_cb: Any = None

    def set_recovery_failed_callback(self, cb: Any) -> None:
        self.recovery_cb = cb

    async def start(self) -> None:
        self.is_running = True

    async def stop(self) -> None:
        self.is_running = False

    async def switch_device(self, spec: Any, *, persist_to_config: bool = True) -> None:
        self._active_spec = spec
        self.switch_calls.append((spec, persist_to_config))

    async def frames(self) -> AsyncIterator[bytes]:
        if False:
            yield b""


class _FakeRing:
    available_bytes = 0


class _FakePlayback:
    def __init__(self) -> None:
        self._active_spec: Any = None
        self.is_running = False
        self.ring_buffer = _FakeRing()
        self.switch_calls: list[tuple[Any, bool]] = []
        self.recovery_cb: Any = None

    def set_recovery_failed_callback(self, cb: Any) -> None:
        self.recovery_cb = cb

    async def start(self) -> None:
        self.is_running = True

    async def stop(self) -> None:
        self.is_running = False

    async def switch_device(self, spec: Any, *, persist_to_config: bool = True) -> None:
        self._active_spec = spec
        self.switch_calls.append((spec, persist_to_config))

    def enqueue(self, _data: bytes) -> int:
        return 0

    async def drain(self) -> None:
        return None


class _DummyEngine:
    is_connected = False

    def set_audio_callback(self, _cb: Any) -> None:
        return None

    def set_turn_metrics_callback(self, _cb: Any) -> None:
        return None

    def set_tool_call_callback(self, _cb: Any) -> None:
        return None

    def set_session_resumption_callback(self, _cb: Any) -> None:
        return None

    def set_go_away_callback(self, _cb: Any) -> None:
        return None

    def set_disconnect_callback(self, _cb: Any) -> None:
        return None

    async def connect(self, **_kwargs: Any) -> None:
        return None

    async def disconnect(self) -> None:
        return None


class _FakeEchoGuardNoSmart:
    def __init__(self) -> None:
        self.mode = "half_duplex"

    def is_playback_active(self, _buffered_bytes: int) -> bool:
        return False

    def reset_holdoff(self) -> None:
        return None


def _make_session_manager(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    echo_guard_mode: str = "half_duplex",
    earbuds_mode: str = "system",
    smart_echo_guard: bool = True,
    custom_echo_guard: Any = None,
) -> tuple[SessionManager, _TrackingVAD, _FakeCapture, _FakePlayback]:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.echo_guard_mode = echo_guard_mode  # type: ignore[assignment]
    settings.audio.earbuds.mode = earbuds_mode  # type: ignore[assignment]
    settings.audio.earbuds.auto_connect_hfp = False
    settings.audio.earbuds.auto_fallback_to_system = True
    settings.memory.enable_embeddings = False
    settings.plugins.auto_load_enabled_on_startup = False
    settings.mcp.auto_connect_on_startup = False
    settings.connectors.auto_load_on_startup = False
    settings.web.enabled = False
    object.__setattr__(settings.audio, "smart_echo_guard", smart_echo_guard)

    vad = _TrackingVAD(tmp_path)
    capture = _FakeCapture()
    playback = _FakePlayback()
    engine = _DummyEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=EventBus(),
        engine=engine,  # type: ignore[arg-type]
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        echo_guard=custom_echo_guard,
        text_only=True,
        enable_web_panel=False,
    )
    return mgr, vad, capture, playback


def test_silero_vad_zero_shift_cursor_across_many_20ms_chunks(tmp_path: Path) -> None:
    # 150 x 20 ms = 3000 ms = 100 VAD frames of 30 ms.
    # Speech on frames 10..29 (20 frames = 600 ms), then silence -> ends after 90 ms (frame 32).
    scores = [0.1] * 10 + [0.9] * 20 + [0.1] * 70
    model = _SequenceVADModel(scores)
    vad = SileroVADDetector(
        cache_dir=tmp_path,
        threshold=0.5,
        silence_ms=90,
        model_factory=lambda _d: model,
    )

    frame_20ms = b"\x01\x00" * 320  # 640 bytes
    starts: list[int] = []
    ends: list[int] = []
    for idx in range(150):
        res = vad.process_pcm(frame_20ms)
        if res.speech_started:
            starts.append(idx)
        if res.speech_ended:
            ends.append(idx)
        # Buffer must stay bounded (never accumulate all chunks without clearing/compacting).
        assert len(vad._buffer) < _VAD_FRAME_BYTES * 5

    assert model.calls == 100
    assert len(vad._buffer) == 0
    assert vad._buf_offset == 0
    # Frame index 10 (11th 30 ms frame) completes on 20 ms chunk 16 (17 * 640 = 10880 >= 10560)
    assert starts == [16]
    # Frame index 32 (33rd 30 ms frame) completes on 20 ms chunk 49 (50 * 640 = 32000 >= 31680)
    assert ends == [49]
    assert vad.is_speech_active is False


def test_silero_vad_compacts_at_four_frame_threshold_and_resets_cursor(tmp_path: Path) -> None:
    model = _SequenceVADModel([0.9, 0.9, 0.9, 0.9, 0.1])
    vad = SileroVADDetector(
        cache_dir=tmp_path,
        threshold=0.5,
        silence_ms=60,
        model_factory=lambda _d: model,
    )

    # Empty input must not load model or change buffer state.
    empty_res = vad.process_pcm(b"")
    assert empty_res.is_speech is False
    assert vad._model is None

    # Odd 1100-byte chunks never align to 960 bytes: offset advances until 4 frames trigger compact.
    odd_chunk = b"\x02\x00" * 550  # 1100 bytes
    vad.process_pcm(odd_chunk)
    assert vad._buf_offset == _VAD_FRAME_BYTES
    assert len(vad._buffer) == 1100

    vad.process_pcm(odd_chunk)
    assert vad._buf_offset == _VAD_FRAME_BYTES * 2
    assert len(vad._buffer) == 2200

    vad.process_pcm(odd_chunk)
    assert vad._buf_offset == _VAD_FRAME_BYTES * 3
    assert len(vad._buffer) == 3300

    vad.process_pcm(odd_chunk)
    # 4 * 960 = 3840 bytes consumed -> compacted in-place, leaving 4400 - 3840 = 560 bytes.
    assert vad._buf_offset == 0
    assert len(vad._buffer) == 560
    assert vad.is_speech_active is True

    # threshold_override prevents low-confidence update from clearing/staying in speech wrongly.
    vad.process_pcm(b"\x03\x00" * 200, threshold_override=0.95)  # +400 = 960 -> predicts 0.1
    assert vad._buf_offset == 0
    assert len(vad._buffer) == 0

    # Reset clears leftover residual bytes, cursor offset, and speech/model state.
    vad.process_pcm(odd_chunk)
    assert vad._buf_offset == _VAD_FRAME_BYTES
    assert len(vad._buffer) == 1100
    vad.reset()
    assert vad._buf_offset == 0
    assert len(vad._buffer) == 0
    assert vad.is_speech_active is False
    assert model.reset_calls == 1


def test_echo_guard_apply_smart_mode_and_evaluate(tmp_path: Path) -> None:
    model = _SequenceVADModel([0.4, 0.4, 0.91])
    vad = SileroVADDetector(cache_dir=tmp_path, threshold=0.5, model_factory=lambda _d: model)
    guard = EchoGuard(vad=vad, mode="half_duplex", echo_vad_threshold=0.85)
    frame_30ms = b"\x01\x00" * 480

    assert guard.apply_smart_mode(is_earbuds=True) == "full_duplex"
    assert guard.mode == "full_duplex"
    assert guard.evaluate(frame_30ms, buffered_output_bytes=1024).allow_forward is True

    assert guard.apply_smart_mode(is_earbuds=False) == "adaptive_vad"
    assert guard.mode == "adaptive_vad"
    assert guard.evaluate(frame_30ms, buffered_output_bytes=1024).allow_forward is False
    assert guard.evaluate(frame_30ms, buffered_output_bytes=1024).allow_forward is True

    # Existing setter and holdoff controls remain intact.
    guard.mode = "half_duplex"
    assert guard.mode == "half_duplex"
    guard.begin_speaker_turn(holdoff=1.0)
    assert guard.is_speaker_turn_active is True
    assert guard.evaluate(frame_30ms, buffered_output_bytes=0).allow_forward is False
    guard.reset_holdoff()
    assert guard.is_speaker_turn_active is False


@pytest.mark.asyncio
async def test_session_manager_smart_echo_guard_and_reset_on_route_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr, vad, _capture, _playback = _make_session_manager(
        tmp_path,
        monkeypatch,
        echo_guard_mode="half_duplex",
        earbuds_mode="system",
        smart_echo_guard=True,
    )

    def _fake_resolve(settings: Any, **_kwargs: Any) -> ResolvedAudioRoute:
        if settings.audio.earbuds.mode == "earbuds":
            return ResolvedAudioRoute(
                mode="earbuds",
                input_spec=18,
                output_spec=10,
                input_label="Buds Mic",
                output_label="Buds Stereo",
                message="Earbuds active",
            )
        return ResolvedAudioRoute(
            mode="system",
            input_spec=12,
            output_spec=11,
            input_label="System Mic",
            output_label="System Speakers",
            message="System active",
        )

    monkeypatch.setattr("jarvis.brain.session_manager.resolve_mode_devices", _fake_resolve)
    monkeypatch.setattr("jarvis.brain.session_manager.reinitialize_portaudio", lambda: None)
    monkeypatch.setattr(
        "jarvis.brain.session_manager.resolve_system_fallback_specs",
        lambda _s: (12, 11, "System Mic", "System Speakers"),
    )

    await mgr.start(start_sleeping=True)
    try:
        # Startup in system mode selects adaptive_vad without mutating configured echo_guard_mode.
        assert mgr.echo_guard.mode == "adaptive_vad"
        assert mgr.settings.audio.echo_guard_mode == "half_duplex"

        # Switching to earbuds sets full_duplex and clears stale preroll/VAD.
        mgr._preroll.append(b"stale-frame")
        resets_before = vad.reset_count
        await mgr.set_audio_mode("earbuds")
        assert mgr.echo_guard.mode == "full_duplex"
        assert mgr.settings.audio.echo_guard_mode == "half_duplex"
        assert len(mgr._preroll) == 0
        assert vad.reset_count == resets_before + 1

        # Rescan keeps earbuds full_duplex and clears stale preroll/VAD.
        mgr._preroll.append(b"stale-rescan")
        resets_before = vad.reset_count
        await mgr.rescan_and_refresh_audio()
        assert mgr.echo_guard.mode == "full_duplex"
        assert len(mgr._preroll) == 0
        assert vad.reset_count == resets_before + 1

        # Recovery failure from earbuds falls back to system adaptive_vad and resets buffers.
        mgr._preroll.append(b"stale-drop")
        resets_before = vad.reset_count
        await mgr._handle_audio_recovery_failed("output", RuntimeError("BT disconnected"))
        assert mgr.echo_guard.mode == "adaptive_vad"
        assert mgr.settings.audio.echo_guard_mode == "half_duplex"
        assert len(mgr._preroll) == 0
        assert vad.reset_count == resets_before + 1

        # Explicit switch back to system keeps adaptive_vad and resets buffers.
        mgr._preroll.append(b"stale-sys")
        resets_before = vad.reset_count
        await mgr.set_audio_mode("system")
        assert mgr.echo_guard.mode == "adaptive_vad"
        assert len(mgr._preroll) == 0
        assert vad.reset_count == resets_before + 1
    finally:
        await mgr.stop()


@pytest.mark.asyncio
async def test_session_manager_startup_earbuds_fallback_and_smart_guard_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Startup with earbuds mode connected -> full_duplex.
    mgr_eb, _vad_eb, _cap_eb, _pb_eb = _make_session_manager(
        tmp_path / "eb",
        monkeypatch,
        echo_guard_mode="half_duplex",
        earbuds_mode="earbuds",
        smart_echo_guard=True,
    )
    monkeypatch.setattr(
        "jarvis.brain.session_manager.resolve_mode_devices",
        lambda _s, **_kw: ResolvedAudioRoute(
            mode="earbuds",
            input_spec=18,
            output_spec=10,
            input_label="Buds Mic",
            output_label="Buds Stereo",
        ),
    )
    await mgr_eb.start(start_sleeping=True)
    try:
        assert mgr_eb.echo_guard.mode == "full_duplex"
        assert mgr_eb.settings.audio.echo_guard_mode == "half_duplex"
    finally:
        await mgr_eb.stop()

    # 2. Disconnected earbuds fallback during startup -> adaptive_vad.
    mgr_fb, _vad_fb, _cap_fb, _pb_fb = _make_session_manager(
        tmp_path / "fb",
        monkeypatch,
        echo_guard_mode="half_duplex",
        earbuds_mode="earbuds",
        smart_echo_guard=True,
    )
    monkeypatch.setattr(
        "jarvis.brain.session_manager.resolve_mode_devices",
        lambda _s, **_kw: ResolvedAudioRoute(
            mode="system",
            input_spec=12,
            output_spec=11,
            input_label="System Mic",
            output_label="System Speakers",
            disconnected_fallback=True,
            message="Fallback",
        ),
    )
    await mgr_fb.start(start_sleeping=True)
    try:
        assert mgr_fb.echo_guard.mode == "adaptive_vad"
        assert mgr_fb.settings.audio.echo_guard_mode == "half_duplex"
    finally:
        await mgr_fb.stop()

    # 3. smart_echo_guard=False preserves configured half_duplex across start and route changes.
    mgr_off, vad_off, _cap_off, _pb_off = _make_session_manager(
        tmp_path / "off",
        monkeypatch,
        echo_guard_mode="half_duplex",
        earbuds_mode="earbuds",
        smart_echo_guard=False,
    )
    monkeypatch.setattr(
        "jarvis.brain.session_manager.resolve_mode_devices",
        lambda _s, **_kw: ResolvedAudioRoute(
            mode="earbuds",
            input_spec=18,
            output_spec=10,
            input_label="Buds Mic",
            output_label="Buds Stereo",
        ),
    )
    await mgr_off.start(start_sleeping=True)
    try:
        assert mgr_off.echo_guard.mode == "half_duplex"
        mgr_off._preroll.append(b"stale")
        resets_before = vad_off.reset_count
        await mgr_off.set_audio_mode("earbuds")
        assert mgr_off.echo_guard.mode == "half_duplex"
        assert len(mgr_off._preroll) == 0
        assert vad_off.reset_count == resets_before + 1
    finally:
        await mgr_off.stop()

    # 4. Fake echo guard without apply_smart_mode is tolerated cleanly.
    fake_guard = _FakeEchoGuardNoSmart()
    mgr_fake, _vad_fake, _cap_fake, _pb_fake = _make_session_manager(
        tmp_path / "fake",
        monkeypatch,
        echo_guard_mode="half_duplex",
        earbuds_mode="system",
        smart_echo_guard=True,
        custom_echo_guard=fake_guard,
    )
    await mgr_fake.start(start_sleeping=True)
    try:
        assert fake_guard.mode == "half_duplex"
    finally:
        await mgr_fake.stop()


@pytest.mark.asyncio
async def test_session_manager_rescan_keeps_audio_loop_alive_and_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _StreamingCapture:
        def __init__(self) -> None:
            self._active_spec: Any = None
            self.is_running = False
            self.queue: asyncio.Queue[bytes] = asyncio.Queue()

        def set_recovery_failed_callback(self, _cb: Any) -> None:
            return None

        async def start(self) -> None:
            while not self.queue.empty():
                if self.queue.get_nowait() == b"__STOP__":
                    continue
            self.is_running = True

        async def stop(self) -> None:
            self.is_running = False
            self.queue.put_nowait(b"__STOP__")

        async def switch_device(self, spec: Any, *, persist_to_config: bool = True) -> None:
            self._active_spec = spec

        async def frames(self) -> AsyncIterator[bytes]:
            while self.is_running:
                frame = await self.queue.get()
                if frame == b"__STOP__" or not self.is_running:
                    break
                yield frame

    class _RecordingEngine(_DummyEngine):
        def __init__(self) -> None:
            self.is_connected = True
            self.sent_audio: list[bytes] = []

        async def send_audio(self, pcm: bytes) -> None:
            self.sent_audio.append(pcm)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.audio.earbuds.mode = "earbuds"
    settings.audio.earbuds.auto_connect_hfp = False
    settings.memory.enable_embeddings = False
    settings.plugins.auto_load_enabled_on_startup = False
    settings.mcp.auto_connect_on_startup = False
    settings.connectors.auto_load_on_startup = False
    settings.web.enabled = False
    object.__setattr__(settings.audio, "smart_echo_guard", True)

    capture = _StreamingCapture()
    playback = _FakePlayback()
    engine = _RecordingEngine()
    vad = _TrackingVAD(tmp_path)
    mgr = SessionManager(
        settings=settings,
        event_bus=EventBus(),
        engine=engine,  # type: ignore[arg-type]
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=vad,
        text_only=False,
        enable_web_panel=False,
    )

    monkeypatch.setattr(
        "jarvis.brain.session_manager.resolve_mode_devices",
        lambda _s, **_kw: ResolvedAudioRoute(
            mode="earbuds",
            input_spec=15,
            output_spec=12,
            input_label="Buds Mic",
            output_label="Buds Stereo",
        ),
    )
    monkeypatch.setattr("jarvis.brain.session_manager.reinitialize_portaudio", lambda: None)

    await mgr.start(start_sleeping=False)
    try:
        assert mgr.state == AssistantState.LISTENING
        old_task = mgr._audio_task
        assert old_task is not None and not old_task.done()

        async def _wait_for_frame(target: bytes) -> None:
            deadline = asyncio.get_running_loop().time() + 1.0
            while target not in engine.sent_audio:
                assert asyncio.get_running_loop().time() < deadline, "Timed out waiting for frame"
                await asyncio.sleep(0.01)

        frame_before = b"\x01\x00" * 320
        await capture.queue.put(frame_before)
        await _wait_for_frame(frame_before)

        await mgr.rescan_and_refresh_audio()
        assert mgr._audio_task is not None
        assert mgr._audio_task is not old_task
        assert not mgr._audio_task.done()
        assert capture.is_running is True

        frame_after = b"\x07\x00" * 320
        await capture.queue.put(frame_after)
        await _wait_for_frame(frame_after)

        # Even if capture.frames() exits transiently, outer while loop keeps _audio_task alive.
        task_before_transient = mgr._audio_task
        await capture.queue.put(b"__STOP__")
        await asyncio.sleep(0.08)
        assert not task_before_transient.done()
        frame_recovered = b"\x09\x00" * 320
        await capture.queue.put(frame_recovered)
        await _wait_for_frame(frame_recovered)
    finally:
        await mgr.stop()


def test_resolve_device_setting_value_persists_canonical_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    devices = [
        AudioDeviceInfo(
            index=12,
            name="Headphones (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WASAPI",
            max_input_channels=0,
            max_output_channels=2,
            default_samplerate=48000,
            is_default_input=False,
            is_default_output=False,
        ),
        AudioDeviceInfo(
            index=15,
            name="Headset (OnePlus Nord Buds 4 Pro)",
            hostapi="Windows WASAPI",
            max_input_channels=1,
            max_output_channels=0,
            default_samplerate=16000,
            is_default_input=False,
            is_default_output=False,
        ),
    ]
    monkeypatch.setattr(
        "jarvis.native_app._bridge_audio_pc.list_audio_devices",
        lambda: devices,
    )

    assert _resolve_device_setting_value("") is None
    assert _resolve_device_setting_value("   ") is None
    assert _resolve_device_setting_value("12") == "Headphones (OnePlus Nord Buds 4 Pro)"
    assert _resolve_device_setting_value("15") == "Headset (OnePlus Nord Buds 4 Pro)"
    assert (
        _resolve_device_setting_value("Speakers (Realtek(R) Audio)")
        == "Speakers (Realtek(R) Audio)"
    )
    # Index absent from live list falls back to numeric index.
    assert _resolve_device_setting_value("99") == 99

    def _boom() -> list[AudioDeviceInfo]:
        raise RuntimeError("PortAudio unavailable")

    monkeypatch.setattr("jarvis.native_app._bridge_audio_pc.list_audio_devices", _boom)
    assert _resolve_device_setting_value("12") == 12
