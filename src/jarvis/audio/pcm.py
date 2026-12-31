"""Pure-NumPy PCM 16-bit conversion, RMS metering, anti-aliased resampling, and fades."""

from __future__ import annotations

import math

import numpy as np

from jarvis.core.native_accel import rs_module


def bytes_to_int16(pcm_bytes: bytes) -> np.ndarray:
    """Interpret little-endian 16-bit PCM bytes as a 1D NumPy int16 view."""
    if not pcm_bytes:
        return np.empty(0, dtype=np.int16)
    if len(pcm_bytes) % 2 != 0:
        raise ValueError(f"PCM16 byte buffer length must be even, got {len(pcm_bytes)}")
    return np.frombuffer(pcm_bytes, dtype="<i2")


def downmix_to_mono_int16(samples: np.ndarray, channels: int) -> np.ndarray:
    """Convert mono or multi-channel int16 samples into 1D mono int16."""
    if samples.size == 0:
        return np.empty(0, dtype=np.int16)
    if samples.ndim == 2:
        if samples.shape[1] == 1:
            return samples[:, 0].astype(np.int16, copy=False)
        averaged = np.mean(samples.astype(np.float32), axis=1)
        return np.clip(np.rint(averaged), -32768, 32767).astype(np.int16)
    if channels <= 1:
        return samples.astype(np.int16, copy=False)
    usable = (samples.size // channels) * channels
    reshaped = samples[:usable].reshape(-1, channels)
    averaged = np.mean(reshaped.astype(np.float32), axis=1)
    return np.clip(np.rint(averaged), -32768, 32767).astype(np.int16)


def compute_rms(samples: np.ndarray) -> float:
    """Return normalized RMS amplitude in [0.0, 1.0] for int16 PCM samples."""
    if samples.size == 0:
        return 0.0
    rs = rs_module()
    if rs is not None and samples.dtype == np.dtype("<i2"):
        rms = float(rs.compute_rms_bytes(samples.tobytes()))
        return min(1.0, max(0.0, rms))
    if samples.dtype == np.int16 and samples.flags.c_contiguous:
        flat = samples.ravel()
        sum_sq = float(np.square(flat, dtype=np.int64).sum())
        rms = math.sqrt(sum_sq / float(flat.size)) / 32768.0
        return min(1.0, max(0.0, rms))
    float_samples = samples.astype(np.float64, copy=False)
    rms = math.sqrt(float(np.mean(float_samples * float_samples))) / 32768.0
    return min(1.0, max(0.0, rms))


def resample_pcm16(
    pcm_bytes: bytes,
    src_rate: int,
    dst_rate: int,
    channels: int = 1,
) -> bytes:
    """Resample 16-bit LE PCM bytes to mono 16-bit LE at dst_rate using NumPy."""
    if src_rate <= 0 or dst_rate <= 0:
        raise ValueError(f"Sample rates must be positive, got {src_rate} -> {dst_rate}")
    if not pcm_bytes:
        return b""
    if src_rate == dst_rate and channels == 1:
        if len(pcm_bytes) % 2 != 0:
            raise ValueError(f"PCM16 byte buffer length must be even, got {len(pcm_bytes)}")
        return pcm_bytes

    if len(pcm_bytes) % 2 != 0:
        raise ValueError(f"PCM16 byte buffer length must be even, got {len(pcm_bytes)}")

    rs = rs_module()
    if rs is not None:
        eff_channels = channels if channels > 1 else 1
        raw = pcm_bytes if isinstance(pcm_bytes, bytes) else bytes(pcm_bytes)
        if src_rate == dst_rate:
            return bytes(rs.downmix_to_mono_int16_bytes(raw, eff_channels))
        return bytes(rs.resample_pcm16_bytes(raw, src_rate, dst_rate, eff_channels))

    mono = downmix_to_mono_int16(bytes_to_int16(pcm_bytes), channels=channels)
    if mono.size == 0:
        return b""
    if src_rate == dst_rate:
        return mono.astype("<i2", copy=False).tobytes()

    signal = mono.astype(np.float32)

    # Lightweight anti-alias box filter when downsampling by >= 2x (e.g. 48k -> 16k).
    if src_rate >= dst_rate * 2 and signal.size >= 4:
        taps = max(2, src_rate // dst_rate)
        kernel = np.ones(taps, dtype=np.float32) / float(taps)
        signal = np.convolve(signal, kernel, mode="same")

    dst_len = max(1, round(signal.size * dst_rate / src_rate))
    step = src_rate / dst_rate
    target_positions = np.arange(dst_len, dtype=np.float64) * step
    np.clip(target_positions, 0.0, float(signal.size - 1), out=target_positions)

    src_indices = np.arange(signal.size, dtype=np.float64)
    resampled = np.interp(target_positions, src_indices, signal)
    clipped = np.clip(np.rint(resampled), -32768, 32767).astype("<i2")
    return clipped.tobytes()


def apply_fade_out_int16(samples: np.ndarray) -> np.ndarray:
    """Apply a linear 1.0 -> 0.0 fade-out ramp to prevent clicks on barge-in flush."""
    if samples.size == 0:
        return np.empty(0, dtype=np.int16)
    rs = rs_module()
    if rs is not None and samples.dtype == np.dtype("<i2"):
        faded_bytes = rs.apply_fade_out_bytes(samples.tobytes())
        return np.frombuffer(faded_bytes, dtype="<i2").copy()
    ramp = np.linspace(1.0, 0.0, samples.size, dtype=np.float32)
    faded = samples.astype(np.float32) * ramp
    return np.clip(np.rint(faded), -32768, 32767).astype("<i2")


def generate_tone_pcm16(
    freq_hz: float,
    duration_s: float,
    sample_rate: int = 24000,
    amplitude: float = 0.2,
) -> bytes:
    """Generate a smooth sine-wave verification tone in 16-bit LE mono PCM."""
    if duration_s <= 0 or sample_rate <= 0:
        return b""
    total_samples = max(1, round(duration_s * sample_rate))
    t = np.arange(total_samples, dtype=np.float64) / float(sample_rate)
    wave = np.sin(2.0 * np.pi * freq_hz * t)

    # Apply brief 10 ms fade-in/out envelope to avoid start/end speaker clicks.
    fade_samples = min(total_samples // 4, int(0.01 * sample_rate))
    if fade_samples > 1:
        envelope = np.ones(total_samples, dtype=np.float64)
        envelope[:fade_samples] = np.linspace(0.0, 1.0, fade_samples)
        envelope[-fade_samples:] = np.linspace(1.0, 0.0, fade_samples)
        wave *= envelope

    scaled = np.clip(np.rint(wave * amplitude * 32767.0), -32768, 32767).astype("<i2")
    return scaled.tobytes()
