"""Unit tests for pure-NumPy PCM DSP helpers."""

from __future__ import annotations

import numpy as np
import pytest

from jarvis.audio.pcm import (
    apply_fade_out_int16,
    bytes_to_int16,
    compute_rms,
    downmix_to_mono_int16,
    generate_tone_pcm16,
    resample_pcm16,
)


def test_bytes_to_int16_rejects_odd_length() -> None:
    with pytest.raises(ValueError, match="even"):
        bytes_to_int16(b"\x00\x01\x02")


def test_resample_passthrough_when_rates_match() -> None:
    pcm = generate_tone_pcm16(440.0, 0.02, sample_rate=16000)
    assert resample_pcm16(pcm, 16000, 16000, channels=1) is pcm


def test_resample_48k_to_16k_and_24k_to_48k_preserve_duration_and_tone() -> None:
    pcm_48k = generate_tone_pcm16(500.0, 0.1, sample_rate=48000, amplitude=0.5)
    pcm_16k = resample_pcm16(pcm_48k, src_rate=48000, dst_rate=16000)
    samples_16k = bytes_to_int16(pcm_16k)
    assert len(samples_16k) == 1600
    assert compute_rms(samples_16k) > 0.1

    pcm_24k = generate_tone_pcm16(660.0, 0.05, sample_rate=24000, amplitude=0.4)
    pcm_up = resample_pcm16(pcm_24k, src_rate=24000, dst_rate=48000)
    samples_up = bytes_to_int16(pcm_up)
    assert len(samples_up) == 2400
    assert compute_rms(samples_up) > 0.1


def test_downmix_stereo_to_mono() -> None:
    stereo = np.array([[1000, 3000], [-2000, -4000]], dtype=np.int16)
    mono = downmix_to_mono_int16(stereo, channels=2)
    assert mono.tolist() == [2000, -3000]


def test_apply_fade_out_tapers_to_zero() -> None:
    flat = np.full(100, 10000, dtype=np.int16)
    faded = apply_fade_out_int16(flat)
    assert faded[0] == 10000
    assert faded[-1] == 0
    assert faded[50] < faded[10]
