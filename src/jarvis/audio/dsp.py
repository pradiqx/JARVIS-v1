"""Zero-dependency pure-NumPy streaming DSP engine for voice audio pipelines."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

try:
    from scipy.signal import lfilter as _scipy_lfilter
except (ImportError, OSError):  # pragma: no cover - optional C-backed accelerator
    _scipy_lfilter = None

__all__ = [
    "BiquadHighPass",
    "DspConfig",
    "MicPreprocessor",
    "StreamingResampler",
]

_MAX_EXACT_PHASES = 512
_FALLBACK_PHASES = 512
_MAX_KERNEL_TAPS = 192
_INITIAL_NOISE_FLOOR = 0.0025
_MIN_NOISE_FLOOR = 0.0015
_MAX_NOISE_FLOOR = 0.008
_NOISE_UP_MAX_RATIO = 1.6
_NOISE_DOWN_TAU_S = 0.12
_NOISE_UP_QUIET_TAU_S = 0.60
_GATE_ATTACK_TAU_S = 0.008
_GATE_RELEASE_TAU_S = 0.140
_AGC_ATTACK_TAU_S = 0.120
_AGC_RELEASE_TAU_S = 0.400
_AGC_DECAY_TAU_S = 1.500
_AGC_MIN_GAIN = 0.25
_INV_INT16_SCALE = 1.0 / 32768.0
_INT16_CLIP_LIMIT = 32767.0


@dataclass(frozen=True, slots=True)
class DspConfig:
    """Configuration for the streaming microphone DSP chain."""

    enabled: bool = True
    transparent: bool = False
    hpf_hz: float = 80.0
    noise_gate_enabled: bool = False
    gate_floor_gain: float = 0.45
    gate_open_multiplier: float = 2.8
    gate_hangover_ms: float = 250.0
    agc_enabled: bool = True
    agc_target_rms: float = 0.09
    agc_max_gain_db: float = 9.0
    limiter_ceiling: float = 0.95


def _build_polyphase_bank(
    src_rate: int,
    dst_rate: int,
    taps: int,
    num_phases: int,
) -> np.ndarray:
    """Build a Hamming-windowed sinc polyphase FIR bank with unit DC gain per phase."""
    cutoff = min(1.0, 0.92 * float(dst_rate) / float(src_rate))
    half = taps // 2
    offsets = np.arange(-half + 1, half + 1, dtype=np.float64)
    # Include index num_phases (frac == 1.0) so rounding never pushes integer indices out of bounds.
    bank = np.empty((num_phases + 1, taps), dtype=np.float32)
    half_f = float(half)
    for phase_idx in range(num_phases + 1):
        frac = float(phase_idx) / float(num_phases)
        t = offsets - frac
        in_window = np.abs(t) <= half_f
        window = np.where(in_window, 0.54 + 0.46 * np.cos(np.pi * t / half_f), 0.0)
        kernel = cutoff * np.sinc(cutoff * t) * window
        kernel_sum = float(np.sum(kernel))
        if kernel_sum != 0.0:
            kernel /= kernel_sum
        bank[phase_idx] = kernel.astype(np.float32)
    return bank


class StreamingResampler:
    """Stateful windowed-sinc polyphase FIR resampler with continuous phase tracking."""

    def __init__(self, src_rate: int, dst_rate: int, taps_per_phase: int = 16) -> None:
        if src_rate <= 0 or dst_rate <= 0:
            raise ValueError(f"Sample rates must be positive, got {src_rate} -> {dst_rate}")
        if taps_per_phase < 2:
            raise ValueError(f"taps_per_phase must be >= 2, got {taps_per_phase}")

        self.src_rate = int(src_rate)
        self.dst_rate = int(dst_rate)
        self.taps_per_phase = int(taps_per_phase)
        self._passthrough = self.src_rate == self.dst_rate
        self._phase: float = 0.0

        if self._passthrough:
            self._taps = 0
            self._num_phases = 1
            self._use_exact_phases = True
            self._step_num = 1
            self._step_den = 1
            self._phase_num = 0
            self._step = 1.0
            self._bank = np.empty((0, 0), dtype=np.float32)
            self._tap_indices = np.empty(0, dtype=np.intp)
            self._history = np.empty(0, dtype=np.float32)
            return

        ratio = float(self.src_rate) / float(self.dst_rate)
        scaled_taps = math.ceil(self.taps_per_phase * max(1.0, ratio))
        taps = max(self.taps_per_phase, min(_MAX_KERNEL_TAPS, scaled_taps))
        if taps % 2 != 0:
            taps += 1
        self._taps = taps

        gcd = math.gcd(self.src_rate, self.dst_rate)
        exact_num = self.src_rate // gcd
        exact_den = self.dst_rate // gcd
        if exact_den <= _MAX_EXACT_PHASES:
            self._use_exact_phases = True
            self._num_phases = exact_den
            self._step_num = exact_num
            self._step_den = exact_den
        else:
            self._use_exact_phases = False
            self._num_phases = _FALLBACK_PHASES
            self._step_num = 0
            self._step_den = 0

        self._phase_num = 0
        self._step = ratio
        self._bank = _build_polyphase_bank(
            self.src_rate,
            self.dst_rate,
            self._taps,
            self._num_phases,
        )
        self._tap_indices = np.arange(self._taps, dtype=np.intp)
        self._history = np.zeros(self._taps - 1, dtype=np.float32)

    def reset(self) -> None:
        """Clear filter overlap history and rewind continuous fractional phase."""
        self._phase = 0.0
        self._phase_num = 0
        if not self._passthrough:
            self._history.fill(0.0)

    def process_int16(self, samples: np.ndarray) -> np.ndarray:
        """Resample a 1D int16 chunk while preserving phase and overlap state."""
        arr = np.asarray(samples, dtype=np.int16)
        if arr.ndim != 1:
            raise ValueError(f"Expected 1D int16 array, got shape {arr.shape}")
        if arr.size == 0:
            return np.empty(0, dtype=np.int16)
        if self._passthrough:
            return arr

        n_in = arr.size
        buf = np.concatenate((self._history, arr.astype(np.float32)))

        if self._use_exact_phases:
            limit_num = n_in * self._step_den
            if self._phase_num >= limit_num:
                self._phase_num -= limit_num
                self._phase = float(self._phase_num) / float(self._step_den)
                self._history = buf[n_in:]
                return np.empty(0, dtype=np.int16)
            remaining = limit_num - self._phase_num
            n_out = (remaining + self._step_num - 1) // self._step_num
            pos_num = self._phase_num + np.arange(n_out, dtype=np.int64) * self._step_num
            int_idx = (pos_num // self._step_den).astype(np.intp)
            phase_idx = (pos_num % self._step_den).astype(np.intp)
            self._phase_num = int(self._phase_num + n_out * self._step_num - limit_num)
            self._phase = float(self._phase_num) / float(self._step_den)
        else:
            n_in_f = float(n_in)
            if self._phase >= n_in_f:
                self._phase -= n_in_f
                self._history = buf[n_in:]
                return np.empty(0, dtype=np.int16)
            est_out = math.ceil((n_in_f - self._phase) / self._step)
            positions = self._phase + np.arange(est_out, dtype=np.float64) * self._step
            if positions.size > 0 and positions[-1] >= n_in_f:
                positions = positions[positions < n_in_f]
            n_out = int(positions.size)
            if n_out == 0:
                self._phase = max(0.0, self._phase - n_in_f)
                self._history = buf[n_in:]
                return np.empty(0, dtype=np.int16)
            floor_pos = np.floor(positions)
            int_idx = floor_pos.astype(np.intp)
            frac = positions - floor_pos
            phase_idx = np.rint(frac * float(self._num_phases)).astype(np.intp)
            np.clip(phase_idx, 0, self._num_phases, out=phase_idx)
            self._phase = max(0.0, self._phase + n_out * self._step - n_in_f)

        windows = buf[int_idx[:, None] + self._tap_indices]
        if self._num_phases == 1:
            out = windows @ self._bank[0]
        else:
            kernels = self._bank[phase_idx]
            out = np.einsum("ij,ij->i", windows, kernels)

        self._history = buf[n_in:]
        return np.clip(np.rint(out), -32768.0, 32767.0).astype(np.int16)

    def process_bytes(self, pcm_bytes: bytes) -> bytes:
        """Resample little-endian mono PCM16 bytes while preserving stream state."""
        if not pcm_bytes:
            return b""
        if len(pcm_bytes) % 2 != 0:
            raise ValueError(f"PCM16 byte buffer length must be even, got {len(pcm_bytes)}")
        if self._passthrough:
            return pcm_bytes
        samples = np.frombuffer(pcm_bytes, dtype="<i2")
        return self.process_int16(samples).astype("<i2", copy=False).tobytes()


class BiquadHighPass:
    """2nd-order Butterworth high-pass filter (Direct Form II Transposed)."""

    def __init__(self, sample_rate: int, cutoff_hz: float = 80.0) -> None:
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        nyquist = 0.5 * float(sample_rate)
        if cutoff_hz <= 0.0 or cutoff_hz >= nyquist:
            raise ValueError(
                f"cutoff_hz must be in (0, {nyquist}), got {cutoff_hz}"
            )
        self.sample_rate = int(sample_rate)
        self.cutoff_hz = float(cutoff_hz)

        w0 = 2.0 * math.pi * self.cutoff_hz / float(self.sample_rate)
        cos_w0 = math.cos(w0)
        # Q = 1 / sqrt(2) for maximally flat Butterworth response.
        alpha = math.sin(w0) / math.sqrt(2.0)
        a0 = 1.0 + alpha
        half_one_plus_cos = 0.5 * (1.0 + cos_w0)
        self._b0 = half_one_plus_cos / a0
        self._b1 = -(1.0 + cos_w0) / a0
        self._b2 = half_one_plus_cos / a0
        self._a1 = (-2.0 * cos_w0) / a0
        self._a2 = (1.0 - alpha) / a0

        self._b = np.array([self._b0, self._b1, self._b2], dtype=np.float64)
        self._a = np.array([1.0, self._a1, self._a2], dtype=np.float64)
        self._zi = np.zeros(2, dtype=np.float64)
        self._z1 = 0.0
        self._z2 = 0.0

    def reset(self) -> None:
        """Reset filter delay states."""
        self._zi.fill(0.0)
        self._z1 = 0.0
        self._z2 = 0.0

    def process(self, samples_f32: np.ndarray) -> np.ndarray:
        """Filter a 1D float32 array with persistent DF2T state and return 1D float32."""
        arr = np.asarray(samples_f32, dtype=np.float32)
        if arr.ndim != 1:
            raise ValueError(f"Expected 1D float32 array, got shape {arr.shape}")
        if arr.size == 0:
            return np.empty(0, dtype=np.float32)

        if _scipy_lfilter is not None:
            filtered, zi = _scipy_lfilter(
                self._b,
                self._a,
                arr.astype(np.float64, copy=False),
                zi=self._zi,
            )
            self._zi = zi
            self._z1 = float(zi[0])
            self._z2 = float(zi[1])
            return np.asarray(filtered, dtype=np.float32)

        b0 = self._b0
        b1 = self._b1
        b2 = self._b2
        a1 = self._a1
        a2 = self._a2
        z1 = self._z1
        z2 = self._z2

        src = arr.tolist()
        out = [0.0] * len(src)
        for i, x in enumerate(src):
            y = b0 * x + z1
            z1 = b1 * x - a1 * y + z2
            z2 = b2 * x - a2 * y
            out[i] = y

        self._z1 = z1
        self._z2 = z2
        self._zi[0] = z1
        self._zi[1] = z2
        return np.asarray(out, dtype=np.float32)


def _smooth_step(current: float, target: float, dt: float, tau: float) -> float:
    if tau <= 0.0:
        return target
    alpha = 1.0 - math.exp(-dt / tau)
    return current + (target - current) * alpha


class MicPreprocessor:
    """Streaming mic conditioning: HPF -> adaptive soft gate -> speech-only AGC -> tanh limiter."""

    def __init__(self, sample_rate: int = 16000, config: DspConfig | None = None) -> None:
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        self.sample_rate = int(sample_rate)
        self.config = config if config is not None else DspConfig()

        max_hpf = 0.49 * float(self.sample_rate)
        hpf_hz = min(max(self.config.hpf_hz, 1.0), max_hpf)
        self._hpf = BiquadHighPass(sample_rate=self.sample_rate, cutoff_hz=hpf_hz)

        self._gate_floor_gain = min(1.0, max(0.0, float(self.config.gate_floor_gain)))
        self._gate_open_multiplier = max(1.0, float(self.config.gate_open_multiplier))
        self._hangover_s = max(0.0, float(self.config.gate_hangover_ms)) / 1000.0
        self._agc_target_rms = max(1e-4, float(self.config.agc_target_rms))
        self._agc_max_gain = 10.0 ** (max(0.0, float(self.config.agc_max_gain_db)) / 20.0)
        self._limiter_ceiling = min(0.95, max(0.1, float(self.config.limiter_ceiling)))
        self._limiter_knee = 0.7 * self._limiter_ceiling
        self._limiter_headroom = self._limiter_ceiling - self._limiter_knee

        self._noise_floor = _INITIAL_NOISE_FLOOR
        self._hangover_remaining_s = 0.0
        self._gate_gain = self._initial_gate_gain()
        self._agc_gain = 1.0

    def _initial_gate_gain(self) -> float:
        if self.config.transparent or not self.config.noise_gate_enabled:
            return 1.0
        return self._gate_floor_gain

    def reset(self) -> None:
        """Reset HPF, adaptive noise floor, gate hangover/envelope, and AGC gain."""
        self._hpf.reset()
        self._noise_floor = _INITIAL_NOISE_FLOOR
        self._hangover_remaining_s = 0.0
        self._gate_gain = self._initial_gate_gain()
        self._agc_gain = 1.0

    def process(self, samples_int16: np.ndarray) -> np.ndarray:
        """Process a 1D int16 microphone chunk and return conditioned 1D int16."""
        arr = np.asarray(samples_int16, dtype=np.int16)
        if arr.ndim != 1:
            raise ValueError(f"Expected 1D int16 array, got shape {arr.shape}")
        if arr.size == 0:
            return np.empty(0, dtype=np.int16)
        if not self.config.enabled:
            return arr

        n = arr.size
        dt = float(n) / float(self.sample_rate)

        signal = self._hpf.process(arr.astype(np.float32) * _INV_INT16_SCALE)
        if self.config.transparent:
            limited = self._apply_soft_limiter(signal)
            return np.clip(np.rint(limited * _INT16_CLIP_LIMIT), -32767.0, 32767.0).astype(
                np.int16
            )

        rms = math.sqrt(float(np.mean(np.multiply(signal, signal, dtype=np.float64))))

        if rms < self._noise_floor:
            self._noise_floor = min(
                _MAX_NOISE_FLOOR,
                max(_MIN_NOISE_FLOOR, _smooth_step(self._noise_floor, rms, dt, _NOISE_DOWN_TAU_S)),
            )
        elif rms < self._noise_floor * _NOISE_UP_MAX_RATIO:
            self._noise_floor = min(
                _MAX_NOISE_FLOOR,
                max(
                    _MIN_NOISE_FLOOR,
                    _smooth_step(self._noise_floor, rms, dt, _NOISE_UP_QUIET_TAU_S),
                ),
            )

        gate_threshold = self._noise_floor * self._gate_open_multiplier
        speech_active = rms >= gate_threshold and rms > 1e-6
        if speech_active:
            self._hangover_remaining_s = self._hangover_s
            in_hangover = False
        elif self._hangover_remaining_s > 0.0:
            self._hangover_remaining_s = max(0.0, self._hangover_remaining_s - dt)
            in_hangover = True
        else:
            in_hangover = False

        prev_gate = self._gate_gain
        if self.config.noise_gate_enabled:
            if speech_active or in_hangover:
                target_gate = 1.0
            elif rms <= 0.5 * gate_threshold:
                target_gate = self._gate_floor_gain
            else:
                blend = (rms - 0.5 * gate_threshold) / max(0.5 * gate_threshold, 1e-9)
                target_gate = self._gate_floor_gain + (1.0 - self._gate_floor_gain) * blend
            gate_tau = _GATE_ATTACK_TAU_S if target_gate > prev_gate else _GATE_RELEASE_TAU_S
            next_gate = _smooth_step(prev_gate, target_gate, dt, gate_tau)
            if abs(target_gate - next_gate) < 1e-4:
                next_gate = target_gate
        else:
            next_gate = 1.0
        self._gate_gain = next_gate

        prev_agc = self._agc_gain
        if self.config.agc_enabled and speech_active:
            desired_gain = self._agc_target_rms / max(rms, 1e-6)
            desired_gain = min(self._agc_max_gain, max(_AGC_MIN_GAIN, desired_gain))
            agc_tau = _AGC_ATTACK_TAU_S if desired_gain < prev_agc else _AGC_RELEASE_TAU_S
            next_agc = _smooth_step(prev_agc, desired_gain, dt, agc_tau)
        elif self.config.agc_enabled and in_hangover:
            next_agc = prev_agc
        elif self.config.agc_enabled:
            next_agc = _smooth_step(prev_agc, 1.0, dt, _AGC_DECAY_TAU_S)
        else:
            next_agc = 1.0
        self._agc_gain = next_agc

        start_gain = prev_gate * prev_agc
        end_gain = next_gate * next_agc
        if abs(end_gain - start_gain) > 1e-6 and n > 1:
            gain_ramp = np.linspace(start_gain, end_gain, n, dtype=np.float32)
            gained = signal * gain_ramp
        else:
            gained = signal * np.float32(end_gain)

        limited = self._apply_soft_limiter(gained)
        return np.clip(np.rint(limited * _INT16_CLIP_LIMIT), -32767.0, 32767.0).astype(np.int16)

    def _apply_soft_limiter(self, samples: np.ndarray) -> np.ndarray:
        """Apply transparent linear response below knee and C1 tanh compression above."""
        abs_x = np.abs(samples)
        knee = self._limiter_knee
        if float(np.max(abs_x)) <= knee:
            return samples
        headroom = self._limiter_headroom
        over = np.maximum(abs_x - knee, 0.0)
        compressed = knee + headroom * np.tanh(over / headroom)
        limited_mag = np.where(abs_x <= knee, abs_x, compressed)
        return np.copysign(limited_mag, samples).astype(np.float32, copy=False)
