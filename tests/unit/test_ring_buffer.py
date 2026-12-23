"""Unit tests for PCMByteRingBuffer pre-buffering, overflow, underrun, and soft flush."""

from __future__ import annotations

import numpy as np

from jarvis.audio.pcm import bytes_to_int16
from jarvis.audio.ring_buffer import PCMByteRingBuffer


def test_prebuffer_gates_until_threshold_or_end_of_stream() -> None:
    ring = PCMByteRingBuffer(capacity_bytes=200, prebuffer_bytes=40, fade_out_bytes=10)
    ring.write(b"\x10\x00" * 10)  # 20 bytes < 40 prebuffer

    chunk, underrun = ring.read(20)
    assert chunk == b"\x00" * 20
    assert underrun is False
    assert ring.is_primed is False

    # Reaching prebuffer unlocks playback
    ring.write(b"\x20\x00" * 10)  # total 40 bytes
    assert ring.is_primed is True
    out, underrun = ring.read(40)
    assert underrun is False
    assert out[:20] == b"\x10\x00" * 10
    assert out[20:] == b"\x20\x00" * 10

    # Writing tiny tail + EOS allows draining without waiting for prebuffer
    ring.write(b"\x30\x00" * 4)
    ring.mark_end_of_stream()
    tail, underrun = ring.read(8)
    assert underrun is False
    assert tail == b"\x30\x00" * 4


def test_circular_wraparound_and_overflow_drop_oldest() -> None:
    ring = PCMByteRingBuffer(capacity_bytes=16, prebuffer_bytes=0)
    ring.write(b"AABBCCDD")  # 8 bytes
    first, _ = ring.read(4)
    assert first == b"AABB"

    # Now read_pos=4, write_pos=8, size=4. Write 16 bytes -> overflows 4 oldest bytes ("CCDD")
    ring.write(b"1122334455667788")
    assert ring.overflow_count == 4
    remaining, _ = ring.read(16)
    assert remaining == b"1122334455667788"


def test_underrun_rearms_prebuffer() -> None:
    ring = PCMByteRingBuffer(capacity_bytes=100, prebuffer_bytes=20)
    ring.write(b"\x01\x00" * 10)  # 20 bytes
    _, underrun1 = ring.read(20)
    assert underrun1 is False

    _, underrun2 = ring.read(20)
    assert underrun2 is True
    assert ring.underrun_count == 1
    assert ring.is_primed is False


def test_soft_flush_leaves_faded_tail_and_discards_rest() -> None:
    ring = PCMByteRingBuffer(capacity_bytes=400, prebuffer_bytes=20, fade_out_bytes=20)
    samples = np.full(100, 12000, dtype=np.int16)
    ring.write(samples.tobytes())

    discarded = ring.flush(soft=True)
    assert discarded == 180
    assert ring.available_bytes == 20

    tail_bytes, underrun = ring.read(20)
    assert underrun is False
    tail = bytes_to_int16(tail_bytes)
    assert tail[0] == 12000
    assert tail[-1] == 0
