"""Standalone read-only benchmark for Windows audio latency and streaming DSP quality."""

from __future__ import annotations

import math
import statistics
import time
from collections.abc import Callable
from typing import Any

import numpy as np

SAMPLE_RATES = (48000, 24000, 16000, 8000)
FRAME_MS = 20


def _fmt_us(seconds: float) -> str:
    return f"{seconds * 1_000_000.0:.1f} us"


def _fmt_db(ratio: float) -> str:
    if ratio <= 1e-12:
        return "-inf dB"
    return f"{20.0 * math.log10(ratio):+.2f} dB"


def _measure_median_us(
    fn: Callable[[], Any],
    *,
    warmup: int = 10,
    iterations: int = 50,
) -> tuple[float, float]:
    for _ in range(warmup):
        fn()
    timings: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        timings.append(time.perf_counter() - t0)
    timings.sort()
    p95_idx = min(len(timings) - 1, int(len(timings) * 0.95))
    return statistics.median(timings), timings[p95_idx]


def _make_sine_int16(
    freq_hz: float,
    sample_rate: int,
    num_samples: int,
    amplitude: float = 0.35,
) -> np.ndarray:
    t = np.arange(num_samples, dtype=np.float64) / float(sample_rate)
    wave = np.sin(2.0 * np.pi * freq_hz * t) * amplitude * 32767.0
    return np.clip(np.rint(wave), -32767, 32767).astype("<i2")


def _print_section(title: str) -> None:
    print()
    print(f"=== {title} ===")


def _run_hostapi_and_device_report() -> None:
    _print_section("1. PortAudio MME vs Windows WASAPI Latencies & Resolution")
    try:
        import sounddevice as sd

        from jarvis.audio.devices import resolve_device
    except ImportError as exc:
        print(f"Unavailable (import error): {exc}")
        return

    try:
        raw_hostapis = list(sd.query_hostapis())
        raw_devices = list(sd.query_devices())
    except Exception as exc:
        print(f"PortAudio query failed: {exc}")
        return

    api_names = {idx: str(api.get("name", f"API-{idx}")) for idx, api in enumerate(raw_hostapis)}
    target_apis: list[tuple[int, dict[str, Any]]] = []
    for idx, api in enumerate(raw_hostapis):
        name_l = api_names[idx].lower()
        if "mme" in name_l or "wasapi" in name_l:
            target_apis.append((idx, api))

    if not target_apis:
        print("No MME or Windows WASAPI host APIs reported by PortAudio.")
    else:
        print(
            f"{'HostAPI':<18} | {'Kind':<6} | {'Idx':>3} | {'Low Lat':>9} | {'Device'}"
        )
        print("-" * 82)
        for api_idx, api in target_apis:
            api_label = api_names[api_idx]
            for kind, dev_key, lat_key in (
                ("input", "default_input_device", "default_low_input_latency"),
                ("output", "default_output_device", "default_low_output_latency"),
            ):
                dev_idx = int(api.get(dev_key, -1))
                if 0 <= dev_idx < len(raw_devices):
                    dev = raw_devices[dev_idx]
                    lat_ms = float(dev.get(lat_key, 0.0)) * 1000.0
                    print(
                        f"{api_label:<18} | {kind:<6} | {dev_idx:>3} | "
                        f"{lat_ms:>6.2f} ms | {dev.get('name', '?')}"
                    )
                else:
                    print(f"{api_label:<18} | {kind:<6} | {'-':>3} | {'N/A':>9} | (none)")

    print()
    for kind in ("input", "output"):
        try:
            dev, used_fallback = resolve_device(None, kind)
        except Exception as exc:
            print(f"resolve_device(None, {kind!r}) failed: {exc}")
            continue
        lat_key = (
            "default_low_input_latency" if kind == "input" else "default_low_output_latency"
        )
        lat_ms = (
            float(raw_devices[dev.index].get(lat_key, 0.0)) * 1000.0
            if 0 <= dev.index < len(raw_devices)
            else float("nan")
        )
        print(
            f"resolve_device(None, {kind!r}) -> #{dev.index} '{dev.name}' "
            f"[{dev.hostapi}] default_rate={dev.default_samplerate} Hz "
            f"low_latency={lat_ms:.2f} ms fallback={used_fallback}"
        )


def _run_frame_benchmarks() -> None:
    _print_section("2. Per-20 ms Frame Latency (warmup=10, iterations=50)")
    try:
        from jarvis.audio import dsp as dsp_mod
        from jarvis.audio import pcm as pcm_mod
    except ImportError as exc:
        print(f"Unavailable (import error): {exc}")
        return

    frames: dict[int, np.ndarray] = {
        rate: _make_sine_int16(440.0, rate, int(rate * FRAME_MS / 1000))
        for rate in SAMPLE_RATES
    }
    bytes_48k = frames[48000].tobytes()
    bytes_24k = frames[24000].tobytes()

    rs_48_16 = dsp_mod.StreamingResampler(48000, 16000)
    rs_8_16 = dsp_mod.StreamingResampler(8000, 16000)
    rs_24_48 = dsp_mod.StreamingResampler(24000, 48000)
    mic_pre = dsp_mod.MicPreprocessor(sample_rate=16000)

    benchmarks: list[tuple[str, Callable[[], Any]]] = [
        (
            "pcm.resample_pcm16 (48k->16k)",
            lambda: pcm_mod.resample_pcm16(bytes_48k, 48000, 16000, channels=1),
        ),
        (
            "pcm.resample_pcm16 (24k->48k)",
            lambda: pcm_mod.resample_pcm16(bytes_24k, 24000, 48000, channels=1),
        ),
        ("dsp.StreamingResampler (48k->16k)", lambda: rs_48_16.process_int16(frames[48000])),
        ("dsp.StreamingResampler (8k->16k)", lambda: rs_8_16.process_int16(frames[8000])),
        ("dsp.StreamingResampler (24k->48k)", lambda: rs_24_48.process_int16(frames[24000])),
        ("dsp.MicPreprocessor (16k, 20 ms)", lambda: mic_pre.process(frames[16000])),
        ("pcm.compute_rms (16k, 20 ms)", lambda: pcm_mod.compute_rms(frames[16000])),
    ]

    print(f"{'Operation':<36} | {'Median':>10} | {'P95':>10}")
    print("-" * 62)
    for label, fn in benchmarks:
        med, p95 = _measure_median_us(fn, warmup=10, iterations=50)
        print(f"{label:<36} | {_fmt_us(med):>10} | {_fmt_us(p95):>10}")


def _measure_boundary_continuity(
    src_rate: int,
    dst_rate: int,
    dsp_mod: Any,
    pcm_mod: Any,
    *,
    num_chunks: int = 25,
) -> tuple[int, int, int, int]:
    chunk_len = int(src_rate * FRAME_MS / 1000)
    full_signal = _make_sine_int16(440.0, src_rate, chunk_len * num_chunks, amplitude=0.5)
    chunks = [full_signal[i * chunk_len : (i + 1) * chunk_len] for i in range(num_chunks)]

    stream_resampler = dsp_mod.StreamingResampler(src_rate, dst_rate)
    stream_outs = [stream_resampler.process_int16(chunk) for chunk in chunks]
    stateless_outs = [
        pcm_mod.bytes_to_int16(
            pcm_mod.resample_pcm16(chunk.tobytes(), src_rate, dst_rate, channels=1)
        )
        for chunk in chunks
    ]

    def _edge_and_interior_max(outs: list[np.ndarray]) -> tuple[int, int]:
        max_edge = 0
        max_interior = 0
        for idx, curr in enumerate(outs):
            if curr.size >= 2:
                diff = int(np.max(np.abs(np.diff(curr.astype(np.int32)))))
                if diff > max_interior:
                    max_interior = diff
            if idx > 0 and outs[idx - 1].size and curr.size:
                jump = abs(int(curr[0]) - int(outs[idx - 1][-1]))
                if jump > max_edge:
                    max_edge = jump
        return max_edge, max_interior

    s_edge, s_int = _edge_and_interior_max(stream_outs)
    b_edge, b_int = _edge_and_interior_max(stateless_outs)
    return s_edge, s_int, b_edge, b_int


def _run_quality_checks() -> None:
    _print_section("3. Quantitative DSP Quality Checks")
    try:
        from jarvis.audio import dsp as dsp_mod
        from jarvis.audio import pcm as pcm_mod
    except ImportError as exc:
        print(f"Unavailable (import error): {exc}")
        return

    # 3a. Chunk-boundary continuity across 20 ms edges (440 Hz sine).
    print("Chunk-boundary continuity (440 Hz sine, 25 x 20 ms chunks):")
    for src_rate, dst_rate in ((48000, 16000), (24000, 48000)):
        s_edge, s_int, b_edge, b_int = _measure_boundary_continuity(
            src_rate, dst_rate, dsp_mod, pcm_mod
        )
        s_ratio = s_edge / max(1, s_int)
        b_ratio = b_edge / max(1, b_int)
        print(
            f"  {src_rate // 1000}k->{dst_rate // 1000}k | "
            f"StreamingResampler max_edge={s_edge:>5} (interior={s_int:>4}, {s_ratio:.2f}x) | "
            f"resample_pcm16 max_edge={b_edge:>5} (interior={b_int:>4}, {b_ratio:.2f}x)"
        )

    # 3b. BiquadHighPass 40 Hz rumble attenuation vs 1 kHz passband gain.
    print()
    print("BiquadHighPass(16000, cutoff_hz=80.0) steady-state response:")
    sr = 16000
    n_total = sr  # 1.0 s
    settle = sr // 4  # discard first 250 ms transient
    t = np.arange(n_total, dtype=np.float32) / float(sr)
    gains: dict[float, float] = {}
    for freq_hz in (40.0, 1000.0):
        hpf = dsp_mod.BiquadHighPass(sr, cutoff_hz=80.0)
        x = (0.5 * np.sin(2.0 * np.pi * freq_hz * t)).astype(np.float32)
        y = hpf.process(x)
        in_rms = float(np.sqrt(np.mean(x[settle:] ** 2)))
        out_rms = float(np.sqrt(np.mean(y[settle:] ** 2)))
        ratio = out_rms / max(1e-12, in_rms)
        gains[freq_hz] = 20.0 * math.log10(max(1e-12, ratio))
        print(f"  {freq_hz:>6.0f} Hz: gain={_fmt_db(ratio)}")
    print(f"  40 Hz attenuation vs 1 kHz: {gains[1000.0] - gains[40.0]:.2f} dB")

    # 3c. Quiet Bluetooth HFP mic lift + idle floor + peak safety.
    print()
    print("MicPreprocessor quiet Bluetooth HFP simulation (16 kHz, 20 ms frames):")
    frame_len = int(sr * FRAME_MS / 1000)
    rng = np.random.default_rng(42)

    def _scaled_noise(num_frames: int, target_rms: float) -> np.ndarray:
        raw = rng.standard_normal(num_frames * frame_len)
        raw *= target_rms / max(1e-12, float(np.sqrt(np.mean(raw * raw))))
        return raw

    idle_pre = _scaled_noise(50, 0.002)
    idle_post = _scaled_noise(50, 0.002)

    speech_frames = 100  # 2.0 s
    ts = np.arange(speech_frames * frame_len, dtype=np.float64) / float(sr)
    syllable_env = 0.65 + 0.35 * np.sin(2.0 * np.pi * 3.5 * ts)
    voice = (
        0.55 * np.sin(2.0 * np.pi * 180.0 * ts)
        + 0.25 * np.sin(2.0 * np.pi * 360.0 * ts)
        + 0.12 * np.sin(2.0 * np.pi * 540.0 * ts)
        + 0.08 * np.sin(2.0 * np.pi * 900.0 * ts)
    ) * syllable_env
    speech_sig = voice + _scaled_noise(speech_frames, 0.002)
    speech_sig *= 0.021 / max(1e-12, float(np.sqrt(np.mean(speech_sig * speech_sig))))

    def _to_i16(x: np.ndarray) -> np.ndarray:
        return np.clip(np.rint(x * 32767.0), -32767, 32767).astype("<i2")

    in_idle_pre = _to_i16(idle_pre)
    in_speech = _to_i16(speech_sig)
    in_idle_post = _to_i16(idle_post)

    mic_pre = dsp_mod.MicPreprocessor(sample_rate=sr)

    def _process_stream(samples: np.ndarray) -> np.ndarray:
        outs = [
            mic_pre.process(samples[i * frame_len : (i + 1) * frame_len])
            for i in range(samples.size // frame_len)
        ]
        return np.concatenate(outs) if outs else np.empty(0, dtype="<i2")

    out_idle_pre = _process_stream(in_idle_pre)
    out_speech = _process_stream(in_speech)
    out_idle_post = _process_stream(in_idle_post)

    settled_start = out_speech.size // 2
    in_speech_rms = pcm_mod.compute_rms(in_speech)
    out_speech_rms = pcm_mod.compute_rms(out_speech)
    out_settled_rms = pcm_mod.compute_rms(out_speech[settled_start:])
    in_idle_pre_rms = pcm_mod.compute_rms(in_idle_pre)
    out_idle_pre_rms = pcm_mod.compute_rms(out_idle_pre)
    in_idle_post_rms = pcm_mod.compute_rms(in_idle_post)
    out_idle_post_rms = pcm_mod.compute_rms(out_idle_post)
    speech_peak_i16 = int(np.max(np.abs(out_speech.astype(np.int32))))
    speech_peak_norm = speech_peak_i16 / 32767.0
    speech_clipped = speech_peak_i16 >= 32767

    print(
        f"  Idle floor (pre)   : in_rms={in_idle_pre_rms:.5f} -> out_rms={out_idle_pre_rms:.5f} "
        f"({_fmt_db(out_idle_pre_rms / max(1e-12, in_idle_pre_rms))})"
    )
    print(
        f"  Quiet speech (all) : in_rms={in_speech_rms:.5f} -> out_rms={out_speech_rms:.5f} "
        f"({_fmt_db(out_speech_rms / max(1e-12, in_speech_rms))})"
    )
    print(
        f"  Quiet speech (tail): in_rms={pcm_mod.compute_rms(in_speech[settled_start:]):.5f} -> "
        f"out_rms={out_settled_rms:.5f} "
        f"({_fmt_db(out_settled_rms / max(1e-12, pcm_mod.compute_rms(in_speech[settled_start:])))})"
    )
    print(
        f"  Quiet speech peak  : {speech_peak_norm:.4f} ({speech_peak_i16}/32767) "
        f"clipped={speech_clipped}"
    )
    print(
        f"  Idle floor (post)  : in_rms={in_idle_post_rms:.5f} -> out_rms={out_idle_post_rms:.5f} "
        f"({_fmt_db(out_idle_post_rms / max(1e-12, in_idle_post_rms))})"
    )

    # Loud transient limiter check.
    loud_in = _make_sine_int16(1000.0, sr, frame_len * 10, amplitude=0.98)
    loud_out = _process_stream(loud_in)
    loud_peak_i16 = int(np.max(np.abs(loud_out.astype(np.int32))))
    print(
        f"  Loud peak (0.98)   : out_peak={loud_peak_i16 / 32767.0:.4f} ({loud_peak_i16}/32767) "
        f"clipped={loud_peak_i16 >= 32767}"
    )


def main() -> int:
    _run_hostapi_and_device_report()
    _run_frame_benchmarks()
    _run_quality_checks()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
