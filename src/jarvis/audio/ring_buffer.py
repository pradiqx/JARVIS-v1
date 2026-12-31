"""Thread-safe circular PCM ring buffer with pre-buffering and soft barge-in flush."""

from __future__ import annotations

import threading
from typing import Any

from jarvis.audio.pcm import apply_fade_out_int16, bytes_to_int16
from jarvis.core.native_accel import rs_module


class PCMByteRingBuffer:
    """Fixed-capacity circular byte buffer for real-time audio playback."""

    def __init__(
        self,
        capacity_bytes: int,
        prebuffer_bytes: int = 0,
        fade_out_bytes: int = 0,
        sample_width_bytes: int = 2,
    ) -> None:
        if sample_width_bytes <= 0:
            raise ValueError("sample_width_bytes must be positive")
        aligned_cap = (capacity_bytes // sample_width_bytes) * sample_width_bytes
        if aligned_cap <= 0:
            raise ValueError("capacity_bytes must hold at least one sample")

        self._sample_width = sample_width_bytes
        self._capacity = aligned_cap
        self._prebuffer = min(max(0, prebuffer_bytes), aligned_cap)
        self._fade_out_bytes = (
            min(max(0, fade_out_bytes), aligned_cap) // sample_width_bytes
        ) * sample_width_bytes

        rs = rs_module()
        self._rust: Any | None = None
        if rs is not None:
            rust_cls = getattr(rs, "RustPCMByteRingBuffer", None)
            if rust_cls is not None:
                self._rust = rust_cls(
                    capacity_bytes,
                    prebuffer_bytes,
                    fade_out_bytes,
                    sample_width_bytes,
                )

        if self._rust is None:
            self._buf = bytearray(aligned_cap)
            self._read_pos = 0
            self._write_pos = 0
            self._size = 0
            self._primed = self._prebuffer == 0
            self._eos = False
            self._overflow_count = 0
            self._underrun_count = 0
            self._lock = threading.Lock()

    @property
    def capacity_bytes(self) -> int:
        """Maximum ring buffer capacity in bytes."""
        if self._rust is not None:
            return int(self._rust.capacity_bytes)
        return self._capacity

    @property
    def available_bytes(self) -> int:
        """Currently buffered unread bytes."""
        if self._rust is not None:
            return int(self._rust.available_bytes)
        with self._lock:
            return self._size

    @property
    def overflow_count(self) -> int:
        """Total bytes dropped due to producer overflow."""
        if self._rust is not None:
            return int(self._rust.overflow_count)
        with self._lock:
            return self._overflow_count

    @property
    def underrun_count(self) -> int:
        """Total mid-stream underruns where playback starved before EOS."""
        if self._rust is not None:
            return int(self._rust.underrun_count)
        with self._lock:
            return self._underrun_count

    @property
    def is_primed(self) -> bool:
        """Return True once pre-buffer threshold has been reached for active playback."""
        if self._rust is not None:
            return bool(self._rust.is_primed)
        with self._lock:
            return self._primed

    def buffered_ms(self, sample_rate: int, channels: int = 1) -> float:
        """Return currently queued audio duration in milliseconds."""
        bytes_per_sec = sample_rate * channels * self._sample_width
        if bytes_per_sec <= 0:
            return 0.0
        return (self.available_bytes / bytes_per_sec) * 1000.0

    def mark_end_of_stream(self) -> None:
        """Allow draining any remaining bytes below the prebuffer threshold."""
        if self._rust is not None:
            self._rust.mark_end_of_stream()
            return
        with self._lock:
            self._eos = True
            if self._size > 0:
                self._primed = True

    def write(self, data: bytes) -> int:
        """Append PCM bytes into the ring buffer, dropping oldest bytes on overflow."""
        if not data:
            return 0
        if self._rust is not None:
            payload = data if isinstance(data, bytes) else bytes(data)
            return int(self._rust.write(payload))
        aligned_len = (len(data) // self._sample_width) * self._sample_width
        if aligned_len == 0:
            return 0
        payload = data[:aligned_len]

        with self._lock:
            self._eos = False
            if aligned_len >= self._capacity:
                dropped = self._size + (aligned_len - self._capacity)
                self._overflow_count += dropped
                tail = payload[-self._capacity :]
                self._buf[:] = tail
                self._read_pos = 0
                self._write_pos = 0
                self._size = self._capacity
                self._primed = True
                return self._capacity

            overflow = (self._size + aligned_len) - self._capacity
            if overflow > 0:
                self._read_pos = (self._read_pos + overflow) % self._capacity
                self._size -= overflow
                self._overflow_count += overflow

            first = min(aligned_len, self._capacity - self._write_pos)
            self._buf[self._write_pos : self._write_pos + first] = payload[:first]
            remaining = aligned_len - first
            if remaining > 0:
                self._buf[0:remaining] = payload[first:]
            self._write_pos = (self._write_pos + aligned_len) % self._capacity
            self._size += aligned_len

            if self._size >= self._prebuffer:
                self._primed = True
            return aligned_len

    def _pop_unlocked(self, count: int) -> bytes:
        first = min(count, self._capacity - self._read_pos)
        out = bytes(self._buf[self._read_pos : self._read_pos + first])
        remaining = count - first
        if remaining > 0:
            out += bytes(self._buf[0:remaining])
        self._read_pos = (self._read_pos + count) % self._capacity
        self._size -= count
        return out

    def read(self, num_bytes: int) -> tuple[bytes, bool]:
        """Read num_bytes for the speaker callback, returning (pcm_bytes, underrun)."""
        if num_bytes <= 0:
            return b"", False
        if self._rust is not None:
            chunk, underrun = self._rust.read(num_bytes)
            return chunk, bool(underrun)

        with self._lock:
            if not self._primed:
                if self._eos and self._size > 0:
                    self._primed = True
                else:
                    return b"\x00" * num_bytes, False

            if self._size == 0:
                underrun = not self._eos
                if underrun:
                    self._underrun_count += 1
                self._primed = self._prebuffer == 0
                return b"\x00" * num_bytes, underrun

            to_read = min(num_bytes, self._size)
            chunk = self._pop_unlocked(to_read)
            if to_read < num_bytes:
                underrun = not self._eos
                if underrun:
                    self._underrun_count += 1
                self._primed = self._prebuffer == 0
                return chunk + (b"\x00" * (num_bytes - to_read)), underrun
            return chunk, False

    def flush(self, soft: bool = True) -> int:
        """Clear queued playback immediately, optionally preserving a 5 ms fade-out tail."""
        if self._rust is not None:
            if soft:
                return int(self._rust.flush_with_fade())
            return int(self._rust.clear())
        with self._lock:
            discarded = self._size
            if discarded == 0:
                self._read_pos = 0
                self._write_pos = 0
                self._primed = self._prebuffer == 0
                self._eos = False
                return 0

            if soft and self._fade_out_bytes > 0 and self._sample_width == 2:
                tail_len = min(self._size, self._fade_out_bytes)
                tail_len = (tail_len // self._sample_width) * self._sample_width
                if tail_len > 0:
                    raw_tail = self._pop_unlocked(tail_len)
                    faded = apply_fade_out_int16(bytes_to_int16(raw_tail)).tobytes()
                    self._buf[:tail_len] = faded
                    self._read_pos = 0
                    self._write_pos = tail_len % self._capacity
                    self._size = tail_len
                    self._primed = True
                    self._eos = True
                    return max(0, discarded - tail_len)

            self._read_pos = 0
            self._write_pos = 0
            self._size = 0
            self._primed = self._prebuffer == 0
            self._eos = False
            return discarded
