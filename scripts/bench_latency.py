"""Side-by-side latency micro-benchmark for Rust native_accel vs pure-Python fallback."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from jarvis.audio import pcm as pcm_mod
from jarvis.audio import ring_buffer as rb_mod
from jarvis.core import grounding as grounding_mod
from jarvis.core import native_accel
from jarvis.core import tanglish as tanglish_mod
from jarvis.native_app import _collectors as collectors_mod
from jarvis.rag import extractors as extractors_mod
from jarvis.tools.builtin import system_control as syscontrol_mod

_CONSUMER_MODULES = (
    native_accel,
    pcm_mod,
    rb_mod,
    syscontrol_mod,
    collectors_mod,
    tanglish_mod,
    grounding_mod,
    extractors_mod,
)


def _fmt_duration(seconds: float) -> str:
    us = seconds * 1_000_000.0
    if us >= 1000.0:
        return f"{us / 1000.0:.2f} ms"
    return f"{us:.1f} us"


def _measure(
    fn: Callable[[], Any],
    *,
    warmup: int = 3,
    iterations: int = 50,
) -> tuple[float, float]:
    for _ in range(warmup):
        fn()
    samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - t0)
    samples.sort()
    median = statistics.median(samples)
    p95_idx = min(len(samples) - 1, int(len(samples) * 0.95))
    return median, samples[p95_idx]


def _set_backend(rs_obj: Any | None) -> dict[Any, Any]:
    saved: dict[Any, Any] = {}
    fn = lambda: rs_obj  # noqa: E731
    for mod in _CONSUMER_MODULES:
        saved[mod] = mod.rs_module
        mod.rs_module = fn
    return saved


def _restore_backend(saved: dict[Any, Any]) -> None:
    for mod, orig in saved.items():
        mod.rs_module = orig


def _build_benchmarks() -> list[tuple[str, int, Callable[[], Any]]]:
    # 20 ms stereo 48 kHz frame (960 frames * 2 channels * 2 bytes)
    t = np.linspace(0.0, 0.02, 960, endpoint=False)
    stereo = np.column_stack(
        [
            np.round(np.sin(2.0 * np.pi * 440.0 * t) * 12000).astype("<i2"),
            np.round(np.cos(2.0 * np.pi * 440.0 * t) * 8000).astype("<i2"),
        ]
    )
    stereo_bytes = stereo.tobytes()
    mono_24k = pcm_mod.bytes_to_int16(
        pcm_mod.generate_tone_pcm16(440.0, 0.02, sample_rate=24000, amplitude=0.35)
    )
    fade_buf = np.full(240, 12000, dtype="<i2")  # 10 ms @ 24 kHz
    frame_bytes = mono_24k.tobytes()  # 960 bytes
    ring_holder: dict[str, rb_mod.PCMByteRingBuffer] = {}

    def _ring_rw() -> tuple[bytes, bool]:
        ring = ring_holder.get("buf")
        if ring is None:
            ring = rb_mod.PCMByteRingBuffer(
                capacity_bytes=48000 * 2,
                prebuffer_bytes=960,
                fade_out_bytes=240,
            )
            ring_holder["buf"] = ring
        ring.write(frame_bytes)
        return ring.read(len(frame_bytes))

    backend = syscontrol_mod.WindowsSystemBackend(workspace_root=Path.cwd())
    tamil_text = (
        "வணக்கம் சார், இன்னைக்கு காலைல க்ஷேமம் ஸ்ரீனிவாஸ் meeting schedule பண்ணிட்டேன். "
        "ரொம்ப நன்றி, எல்லாம் சரியா இருக்கு."
    )
    grounding_text = (
        "I have scheduled the meeting and sent the email to the team. "
        "Also deleted the old draft file as requested."
    )
    empty_outcomes = grounding_mod.TurnToolOutcome()
    doc_text = "\n\n".join(
        f"Section {i}: " + ("Jarvis local latency benchmark sentence. " * 10) for i in range(25)
    )
    doc_sections = [extractors_mod.ExtractedSection(section_label="Bench", text=doc_text)]

    return [
        (
            "resample_pcm16 (48k stereo -> 16k mono, 20ms)",
            200,
            lambda: pcm_mod.resample_pcm16(stereo_bytes, 48000, 16000, channels=2),
        ),
        ("compute_rms (20ms @ 24kHz)", 500, lambda: pcm_mod.compute_rms(mono_24k)),
        (
            "apply_fade_out_int16 (10ms @ 24kHz)",
            500,
            lambda: pcm_mod.apply_fade_out_int16(fade_buf),
        ),
        ("ring_buffer write+read (20ms @ 24kHz)", 500, _ring_rw),
        ("get_system_status()", 30, backend.get_system_status),
        ("list_running_windows()", 15, lambda: collectors_mod.collect_running_windows_sync("")),
        ("tamil_to_tanglish()", 200, lambda: tanglish_mod.tamil_to_tanglish(tamil_text)),
        (
            "verify_reply_against_tools()",
            500,
            lambda: grounding_mod.verify_reply_against_tools(grounding_text, empty_outcomes),
        ),
        (
            "RAG chunk_sections (~10 KB)",
            100,
            lambda: extractors_mod.chunk_sections(doc_sections, chunk_chars=900, overlap_chars=160),
        ),
    ]


def main() -> int:
    status = native_accel.native_accel_status()
    rs = native_accel.rs_module()
    print(f"native_accel status: available={status['available']} backend={status['backend']}")
    print(f"reason: {status['reason']}")
    print()

    # Build Python-fallback timings first
    saved = _set_backend(None)
    try:
        py_benchmarks = _build_benchmarks()
        py_results: dict[str, tuple[float, float]] = {}
        for name, iters, fn in py_benchmarks:
            py_results[name] = _measure(fn, warmup=3, iterations=iters)
    finally:
        _restore_backend(saved)

    rs_results: dict[str, tuple[float, float]] = {}
    if rs is not None:
        saved_rs = _set_backend(rs)
        try:
            rs_benchmarks = _build_benchmarks()
            for name, iters, fn in rs_benchmarks:
                rs_results[name] = _measure(fn, warmup=3, iterations=iters)
        finally:
            _restore_backend(saved_rs)

    header = (
        f"{'Benchmark':<46} | {'Python med':>10} | {'Python p95':>10} | "
        f"{'Rust med':>13} | {'Rust p95':>13} | {'Speedup':>8}"
    )
    print(header)
    print("-" * len(header))
    for name, _, _ in py_benchmarks:
        py_med, py_p95 = py_results[name]
        if name in rs_results:
            rs_med, rs_p95 = rs_results[name]
            speedup = f"{py_med / rs_med:.2f}x" if rs_med > 0 else "inf"
            rs_med_s = _fmt_duration(rs_med)
            rs_p95_s = _fmt_duration(rs_p95)
        else:
            rs_med_s = "N/A (no .pyd)"
            rs_p95_s = "N/A (no .pyd)"
            speedup = "N/A"
        print(
            f"{name:<46} | {_fmt_duration(py_med):>10} | {_fmt_duration(py_p95):>10} | "
            f"{rs_med_s:>13} | {rs_p95_s:>13} | {speedup:>8}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
