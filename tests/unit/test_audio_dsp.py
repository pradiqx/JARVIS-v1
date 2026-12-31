"""Unit tests for pure-NumPy streaming DSP engine and compute_rms parity."""

from __future__ import annotations

import math

import numpy as np
import pytest

from jarvis.audio.dsp import (
    BiquadHighPass,
    DspConfig,
    MicPreprocessor,
    StreamingResampler,
)
from jarvis.audio.pcm import compute_rms


def _sine_int16(
    freq_hz: float,
    sample_rate: int,
    duration_s: float,
    amplitude: float = 0.5,
) -> np.ndarray:
    n = round(duration_s * sample_rate)
    t = np.arange(n, dtype=np.float64) / float(sample_rate)
    wave = amplitude * np.sin(2.0 * np.pi * freq_hz * t)
    return np.clip(np.rint(wave * 32767.0), -32768, 32767).astype(np.int16)


def _chunked_resample(
    resampler: StreamingResampler,
    samples: np.ndarray,
    chunk_size: int,
) -> np.ndarray:
    parts = [
        resampler.process_int16(samples[i : i + chunk_size])
        for i in range(0, samples.size, chunk_size)
    ]
    return np.concatenate(parts) if parts else np.empty(0, dtype=np.int16)


def test_dsp_config_defaults_and_frozen() -> None:
    cfg = DspConfig()
    assert cfg.enabled is True
    assert cfg.transparent is False
    assert cfg.hpf_hz == 80.0
    assert cfg.noise_gate_enabled is False
    assert cfg.gate_floor_gain == 0.45
    assert cfg.gate_open_multiplier == 2.8
    assert cfg.gate_hangover_ms == 250.0
    assert cfg.agc_enabled is True
    assert cfg.agc_target_rms == 0.09
    assert cfg.agc_max_gain_db == 9.0
    assert cfg.limiter_ceiling == 0.95
    with pytest.raises(AttributeError):
        cfg.enabled = False  # type: ignore[misc]


@pytest.mark.parametrize(
    ("src_rate", "dst_rate"),
    [
        (48000, 16000),
        (44100, 16000),
        (8000, 16000),
        (24000, 48000),
        (16000, 48000),
        (16000, 44100),
        (48000, 24000),
    ],
)
def test_streaming_resampler_chunk_continuity_matches_oneshot(
    src_rate: int,
    dst_rate: int,
) -> None:
    signal = _sine_int16(440.0, src_rate, duration_s=0.25, amplitude=0.5)
    chunk_size = round(src_rate * 0.02)

    oneshot = StreamingResampler(src_rate, dst_rate).process_int16(signal)
    chunked = _chunked_resample(StreamingResampler(src_rate, dst_rate), signal, chunk_size)

    assert abs(chunked.size - oneshot.size) <= 1
    common = min(chunked.size, oneshot.size)
    # Chunked streaming must match single-shot output with zero boundary clicks.
    max_diff = int(
        np.max(np.abs(chunked[:common].astype(np.int32) - oneshot[:common].astype(np.int32)))
    )
    assert max_diff <= 1

    # Verify smoothness across every 20 ms output edge after filter startup.
    diffs = np.abs(np.diff(chunked[200:].astype(np.float64)))
    expected_max_step = 0.5 * 32767.0 * (2.0 * math.pi * 440.0 / dst_rate) * 1.15
    assert float(np.max(diffs)) <= expected_max_step


def test_streaming_resampler_passthrough_and_bytes_api() -> None:
    signal = _sine_int16(440.0, 16000, duration_s=0.06, amplitude=0.4)
    pcm = signal.astype("<i2", copy=False).tobytes()

    rs = StreamingResampler(16000, 16000)
    out = rs.process_int16(signal)
    assert np.array_equal(out, signal)
    assert rs.process_bytes(pcm) is pcm
    assert rs.process_bytes(b"") == b""
    with pytest.raises(ValueError, match="even"):
        rs.process_bytes(b"\x00\x01\x02")


def test_streaming_resampler_reset_reproduces_identical_output() -> None:
    signal = _sine_int16(520.0, 44100, duration_s=0.1, amplitude=0.45)
    chunk = round(44100 * 0.02)
    rs = StreamingResampler(44100, 16000)
    first = _chunked_resample(rs, signal, chunk)
    assert rs._phase >= 0.0

    rs.reset()
    assert rs._phase == 0.0
    second = _chunked_resample(rs, signal, chunk)
    assert np.array_equal(first, second)


def test_streaming_resampler_bytes_matches_int16() -> None:
    signal = _sine_int16(660.0, 48000, duration_s=0.08, amplitude=0.35)
    rs_arr = StreamingResampler(48000, 16000)
    rs_bytes = StreamingResampler(48000, 16000)
    chunk = 960

    out_arr = _chunked_resample(rs_arr, signal, chunk)
    out_bytes = b"".join(
        rs_bytes.process_bytes(signal[i : i + chunk].astype("<i2", copy=False).tobytes())
        for i in range(0, signal.size, chunk)
    )
    assert np.array_equal(out_arr, np.frombuffer(out_bytes, dtype="<i2"))


def test_streaming_resampler_anti_aliasing_48k_to_16k() -> None:
    # 12 kHz tone at 48 kHz would alias to 4 kHz without strong low-pass filtering.
    hi = _sine_int16(12000.0, 48000, duration_s=0.2, amplitude=0.6)
    lo = _sine_int16(1000.0, 48000, duration_s=0.2, amplitude=0.6)

    out_hi = _chunked_resample(StreamingResampler(48000, 16000), hi, 960)[400:]
    out_lo = _chunked_resample(StreamingResampler(48000, 16000), lo, 960)[400:]

    atten_db = 20.0 * math.log10(max(compute_rms(out_hi), 1e-9) / compute_rms(out_lo))
    assert atten_db <= -40.0


def test_streaming_resampler_validates_inputs() -> None:
    with pytest.raises(ValueError, match="positive"):
        StreamingResampler(0, 16000)
    with pytest.raises(ValueError, match="taps_per_phase"):
        StreamingResampler(48000, 16000, taps_per_phase=1)


def test_biquad_highpass_attenuates_40hz_and_preserves_1khz() -> None:
    sr = 16000
    t = np.arange(sr // 2, dtype=np.float64) / float(sr)
    rumble = (0.5 * np.sin(2.0 * np.pi * 40.0 * t)).astype(np.float32)
    voice = (0.5 * np.sin(2.0 * np.pi * 1000.0 * t)).astype(np.float32)

    hpf = BiquadHighPass(sr, cutoff_hz=80.0)
    # Process in 20 ms chunks to validate persistent z1/z2 state.
    rumble_out = np.concatenate(
        [hpf.process(rumble[i : i + 320]) for i in range(0, rumble.size, 320)]
    )
    hpf.reset()
    voice_out = np.concatenate(
        [hpf.process(voice[i : i + 320]) for i in range(0, voice.size, 320)]
    )

    in_r = float(np.sqrt(np.mean(rumble[1600:] ** 2)))
    out_r = float(np.sqrt(np.mean(rumble_out[1600:] ** 2)))
    rumble_db = 20.0 * math.log10(out_r / in_r)

    in_v = float(np.sqrt(np.mean(voice[1600:] ** 2)))
    out_v = float(np.sqrt(np.mean(voice_out[1600:] ** 2)))
    voice_db = 20.0 * math.log10(out_v / in_v)

    assert rumble_db <= -11.0
    assert abs(voice_db) <= 0.3


def test_biquad_highpass_scipy_matches_python_fallback_and_chunk_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import jarvis.audio.dsp as dsp_mod

    sr = 16000
    rng = np.random.default_rng(7)
    signal = rng.normal(0.0, 0.3, size=sr // 5).astype(np.float32)

    assert dsp_mod._scipy_lfilter is not None, "Expected scipy.signal.lfilter to be available"
    hpf_scipy = BiquadHighPass(sr, cutoff_hz=80.0)
    out_scipy_oneshot = hpf_scipy.process(signal)
    hpf_scipy.reset()
    out_scipy_chunked = np.concatenate(
        [hpf_scipy.process(signal[i : i + 320]) for i in range(0, signal.size, 320)]
    )
    assert np.allclose(out_scipy_oneshot, out_scipy_chunked, atol=1e-6)

    monkeypatch.setattr(dsp_mod, "_scipy_lfilter", None)
    hpf_py = BiquadHighPass(sr, cutoff_hz=80.0)
    out_py_chunked = np.concatenate(
        [hpf_py.process(signal[i : i + 320]) for i in range(0, signal.size, 320)]
    )
    assert np.allclose(out_scipy_chunked, out_py_chunked, atol=1e-6)


def test_mic_preprocessor_boosts_quiet_hfp_speech_without_pumping_hiss() -> None:
    sr = 16000
    frame = 320
    rng = np.random.default_rng(42)
    cfg = DspConfig(noise_gate_enabled=True, gate_floor_gain=0.45, agc_max_gain_db=9.0)
    mic = MicPreprocessor(sample_rate=sr, config=cfg)

    # 1. Idle hiss (RMS ~0.002) should stay attenuated, never pumped.
    hiss_chunks = []
    for _ in range(25):
        noise = rng.normal(0.0, 0.002, size=frame)
        pcm = np.clip(np.rint(noise * 32767.0), -32768, 32767).astype(np.int16)
        hiss_chunks.append(mic.process(pcm))
    hiss_out = np.concatenate(hiss_chunks[10:])
    assert compute_rms(hiss_out) < 0.0015

    # 2. Quiet HFP speech (RMS ~0.021) lifts cleanly within the 9 dB AGC ceiling.
    speech_sig = _sine_int16(350.0, sr, duration_s=1.0, amplitude=0.021 * math.sqrt(2.0))
    assert 0.019 <= compute_rms(speech_sig) <= 0.023
    speech_chunks = [
        mic.process(speech_sig[i : i + frame]) for i in range(0, speech_sig.size, frame)
    ]
    steady_speech = np.concatenate(speech_chunks[25:])
    assert compute_rms(steady_speech) >= 0.05
    assert mic._gate_gain == 1.0

    # 3. Trailing idle hiss after hangover (250 ms) + release must settle below raw 0.002.
    tail_chunks = []
    for _ in range(60):
        noise = rng.normal(0.0, 0.002, size=frame)
        pcm = np.clip(np.rint(noise * 32767.0), -32768, 32767).astype(np.int16)
        tail_chunks.append(mic.process(pcm))
    tail_out = np.concatenate(tail_chunks[45:])
    assert compute_rms(tail_out) < 0.002


def test_mic_preprocessor_no_floor_poisoning_with_noise_008_and_speech_021() -> None:
    sr = 16000
    frame = 320
    rng = np.random.default_rng(99)
    cfg = DspConfig(noise_gate_enabled=True)
    mic = MicPreprocessor(sample_rate=sr, config=cfg)

    # Feed 1.0 s of ambient noise (RMS ~0.008) followed by 1.0 s of voice (0.021) + noise (0.008).
    for _ in range(50):
        noise = rng.normal(0.0, 0.008, size=frame)
        pcm = np.clip(np.rint(noise * 32767.0), -32768, 32767).astype(np.int16)
        mic.process(pcm)
    assert mic._noise_floor <= 0.008

    t = np.arange(sr, dtype=np.float64) / float(sr)
    speech = 0.021 * math.sqrt(2.0) * np.sin(2.0 * np.pi * 350.0 * t)
    noisy_speech = speech + rng.normal(0.0, 0.008, size=sr)
    pcm_all = np.clip(np.rint(noisy_speech * 32767.0), -32768, 32767).astype(np.int16)

    out_chunks = []
    for i in range(0, pcm_all.size, frame):
        out_chunks.append(mic.process(pcm_all[i : i + frame]))
        assert mic._gate_gain == 1.0
        assert mic._noise_floor <= 0.008

    steady = np.concatenate(out_chunks[20:])
    assert compute_rms(steady) >= 0.045
    assert int(np.max(np.abs(steady))) < round(0.95 * 32767)


def test_mic_preprocessor_hangover_holds_gate_across_100ms_pause() -> None:
    sr = 16000
    frame = 320
    cfg = DspConfig(noise_gate_enabled=True, gate_hangover_ms=250.0)
    mic = MicPreprocessor(sample_rate=sr, config=cfg)

    speech = _sine_int16(400.0, sr, duration_s=0.2, amplitude=0.08)
    for i in range(0, speech.size, frame):
        mic.process(speech[i : i + frame])
    assert mic._gate_gain == 1.0
    agc_before_pause = mic._agc_gain

    # 100 ms pause (5 x 20 ms) stays strictly inside 250 ms hangover.
    pause = np.zeros(frame, dtype=np.int16)
    for _ in range(5):
        mic.process(pause)
        assert mic._gate_gain == 1.0
        assert mic._agc_gain == agc_before_pause

    # After hangover expires, gate relaxes toward floor and AGC decays gently toward 1.0.
    for _ in range(40):
        mic.process(pause)
    assert mic._gate_gain < 0.7
    assert abs(mic._agc_gain - 1.0) < abs(agc_before_pause - 1.0)


def test_mic_preprocessor_transparent_mode_hpf_and_limiter_only() -> None:
    sr = 16000
    frame = 320
    mic = MicPreprocessor(sample_rate=sr, config=DspConfig(transparent=True))

    speech = _sine_int16(1000.0, sr, duration_s=0.2, amplitude=0.03)
    out = np.concatenate([mic.process(speech[i : i + frame]) for i in range(0, speech.size, frame)])
    assert mic._gate_gain == 1.0
    assert mic._agc_gain == 1.0
    # 1 kHz voice passes through nearly unity with zero gating or AGC lift.
    assert math.isclose(
        compute_rms(out[frame * 2 :]),
        compute_rms(speech[frame * 2 :]),
        rel_tol=0.03,
    )

    # Loud transient still soft-limited safely below 0.95.
    loud = _sine_int16(1000.0, sr, duration_s=0.06, amplitude=0.99)
    loud_out = np.concatenate(
        [mic.process(loud[i : i + frame]) for i in range(0, loud.size, frame)]
    )
    assert int(np.max(np.abs(loud_out))) <= round(0.95 * 32767) + 1
    assert mic._gate_gain == 1.0
    assert mic._agc_gain == 1.0


def test_streaming_resampler_fallback_nonexact_ratio() -> None:
    signal = _sine_int16(440.0, 44101, duration_s=0.12, amplitude=0.45)
    oneshot = StreamingResampler(44101, 16000).process_int16(signal)
    chunked = _chunked_resample(StreamingResampler(44101, 16000), signal, 882)
    assert abs(chunked.size - oneshot.size) <= 1
    common = min(chunked.size, oneshot.size)
    max_diff = int(
        np.max(np.abs(chunked[:common].astype(np.int32) - oneshot[:common].astype(np.int32)))
    )
    assert max_diff <= 1


def test_mic_preprocessor_soft_limiter_prevents_clipping() -> None:
    mic = MicPreprocessor(sample_rate=16000, config=DspConfig(limiter_ceiling=0.95))
    # First prime AGC upward with quiet speech, then hit a sudden loud transient.
    quiet = _sine_int16(350.0, 16000, duration_s=0.6, amplitude=0.03)
    for i in range(0, quiet.size, 320):
        mic.process(quiet[i : i + 320])
    loud = _sine_int16(1000.0, 16000, duration_s=0.1, amplitude=0.99)
    out = np.concatenate([mic.process(loud[i : i + 320]) for i in range(0, loud.size, 320)])
    assert out.dtype == np.int16
    assert int(np.max(np.abs(out))) <= round(0.95 * 32767) + 1
    assert int(np.min(out)) >= -32767
    assert int(np.max(out)) <= 32767


def test_mic_preprocessor_disabled_and_reset() -> None:
    sig = _sine_int16(440.0, 16000, duration_s=0.04, amplitude=0.1)
    disabled = MicPreprocessor(sample_rate=16000, config=DspConfig(enabled=False))
    assert np.array_equal(disabled.process(sig), sig)

    active = MicPreprocessor(sample_rate=16000, config=DspConfig())
    first = active.process(sig)
    active.reset()
    second = active.process(sig)
    assert np.array_equal(first, second)


def test_compute_rms_parity_contiguous_sliced_and_edge_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Exercise pure-Python/NumPy path directly.
    monkeypatch.setattr("jarvis.audio.pcm.rs_module", lambda: None)

    assert compute_rms(np.empty(0, dtype=np.int16)) == 0.0
    assert compute_rms(np.zeros(320, dtype=np.int16)) == 0.0
    assert compute_rms(np.full(320, -32768, dtype=np.int16)) == 1.0
    assert 0.0 <= compute_rms(np.full(320, 32767, dtype=np.int16)) <= 1.0

    rng = np.random.default_rng(123)
    buf = rng.integers(-32768, 32767, size=1000, dtype=np.int16)
    samples = [
        buf,
        buf[17:657],          # contiguous slice
        buf[::2],             # non-contiguous strided slice
        buf.reshape(10, 100), # 2D contiguous
        buf.astype(np.float32),
    ]
    for arr in samples:
        expected_f64 = float(np.sqrt(np.mean(arr.astype(np.float64) ** 2)) / 32768.0)
        expected = min(1.0, max(0.0, expected_f64))
        got = compute_rms(arr)
        assert math.isclose(got, expected, rel_tol=1e-12, abs_tol=1e-12)
