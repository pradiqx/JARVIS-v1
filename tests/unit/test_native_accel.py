"""Unit tests for native_accel loader, Rust/Python parity, delegation contract, and fallbacks."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pytest

from jarvis.audio import pcm as pcm_mod
from jarvis.audio import ring_buffer as rb_mod
from jarvis.config.settings import AudioConfig
from jarvis.core import grounding as grounding_mod
from jarvis.core import native_accel
from jarvis.core import tanglish as tanglish_mod
from jarvis.native_app import _collectors as collectors_mod
from jarvis.rag import extractors as extractors_mod
from jarvis.tools.builtin import system_control as syscontrol_mod


def _patch_all_rs_modules(monkeypatch: pytest.MonkeyPatch, replacement: Any) -> None:
    """Patch rs_module across native_accel and every consumer module."""
    fn = lambda: replacement  # noqa: E731
    for mod in (
        native_accel,
        pcm_mod,
        rb_mod,
        syscontrol_mod,
        collectors_mod,
        tanglish_mod,
        grounding_mod,
        extractors_mod,
    ):
        monkeypatch.setattr(mod, "rs_module", fn)


class _SpyRustRingBuffer:
    """In-memory spy matching the exact RustPCMByteRingBuffer contract (#8)."""

    def __init__(
        self,
        capacity_bytes: int,
        prebuffer_bytes: int = 0,
        fade_out_bytes: int = 0,
        sample_width_bytes: int = 2,
    ) -> None:
        self.init_args = (capacity_bytes, prebuffer_bytes, fade_out_bytes, sample_width_bytes)
        self.calls: list[tuple[str, Any]] = []
        self._buf = bytearray()
        self._capacity = (capacity_bytes // sample_width_bytes) * sample_width_bytes
        self._prebuffer = min(max(0, prebuffer_bytes), self._capacity)
        self._fade_out_bytes = (
            min(max(0, fade_out_bytes), self._capacity) // sample_width_bytes
        ) * sample_width_bytes
        self._sample_width = sample_width_bytes
        self._primed = self._prebuffer == 0
        self._eos = False
        self._overflow = 0
        self._underrun = 0

    @property
    def capacity_bytes(self) -> int:
        return self._capacity

    @property
    def available_bytes(self) -> int:
        return len(self._buf)

    @property
    def overflow_count(self) -> int:
        return self._overflow

    @property
    def underrun_count(self) -> int:
        return self._underrun

    @property
    def is_primed(self) -> bool:
        return self._primed

    def mark_end_of_stream(self) -> None:
        self.calls.append(("mark_end_of_stream", None))
        self._eos = True
        if self._buf:
            self._primed = True

    def write(self, data: bytes) -> int:
        self.calls.append(("write", len(data)))
        aligned_len = (len(data) // self._sample_width) * self._sample_width
        if aligned_len == 0:
            return 0
        payload = data[:aligned_len]
        self._eos = False
        if aligned_len >= self._capacity:
            self._overflow += len(self._buf) + (aligned_len - self._capacity)
            self._buf[:] = payload[-self._capacity :]
            self._primed = True
            return self._capacity
        overflow = len(self._buf) + aligned_len - self._capacity
        if overflow > 0:
            del self._buf[:overflow]
            self._overflow += overflow
        self._buf.extend(payload)
        if len(self._buf) >= self._prebuffer:
            self._primed = True
        return aligned_len

    def read(self, num_bytes: int) -> tuple[bytes, bool]:
        self.calls.append(("read", num_bytes))
        if not self._primed:
            if self._eos and self._buf:
                self._primed = True
            else:
                return b"\x00" * num_bytes, False
        if not self._buf:
            underrun = not self._eos
            if underrun:
                self._underrun += 1
            self._primed = self._prebuffer == 0
            return b"\x00" * num_bytes, underrun
        to_read = min(num_bytes, len(self._buf))
        chunk = bytes(self._buf[:to_read])
        del self._buf[:to_read]
        if to_read < num_bytes:
            underrun = not self._eos
            if underrun:
                self._underrun += 1
            self._primed = self._prebuffer == 0
            return chunk + (b"\x00" * (num_bytes - to_read)), underrun
        return chunk, False

    def flush_with_fade(self) -> int:
        self.calls.append(("flush_with_fade", None))
        discarded = len(self._buf)
        if discarded == 0:
            self._primed = self._prebuffer == 0
            self._eos = False
            return 0
        if self._fade_out_bytes > 0 and self._sample_width == 2:
            tail_len = min(len(self._buf), self._fade_out_bytes)
            tail = bytes(self._buf[:tail_len])
            self._buf[:] = tail
            self._primed = True
            self._eos = True
            return max(0, discarded - tail_len)
        self._buf.clear()
        self._primed = self._prebuffer == 0
        self._eos = False
        return discarded

    def clear(self) -> int:
        self.calls.append(("clear", None))
        discarded = len(self._buf)
        self._buf.clear()
        self._primed = self._prebuffer == 0
        self._eos = False
        return discarded


def test_native_accel_status_shape_and_types() -> None:
    status = native_accel.native_accel_status()
    assert set(status.keys()) == {"available", "backend", "reason"}
    assert isinstance(status["available"], bool)
    assert status["backend"] in {"rust", "python"}
    assert isinstance(status["reason"], str) and status["reason"]
    assert status["available"] is (native_accel.rs_module() is not None)
    assert status["backend"] == ("rust" if status["available"] else "python")
    assert isinstance(native_accel.NATIVE_ACCEL_AVAILABLE, bool)


def test_audio_config_low_latency_defaults() -> None:
    cfg = AudioConfig()
    assert cfg.prebuffer_ms == 20
    assert cfg.vad_silence_ms == 420
    assert cfg.echo_tail_holdoff_ms == 220


def test_python_fallback_when_rs_module_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_all_rs_modules(monkeypatch, None)

    status = native_accel.native_accel_status()
    assert status["available"] is False
    assert status["backend"] == "python"
    assert status["reason"]

    # Audio PCM
    tone = pcm_mod.generate_tone_pcm16(440.0, 0.02, sample_rate=48000, amplitude=0.4)
    downsampled = pcm_mod.resample_pcm16(tone, src_rate=48000, dst_rate=16000, channels=1)
    samples = pcm_mod.bytes_to_int16(downsampled)
    assert len(samples) == 320
    assert 0.05 < pcm_mod.compute_rms(samples) < 1.0
    faded = pcm_mod.apply_fade_out_int16(np.full(64, 10000, dtype=np.int16))
    assert faded[0] == 10000
    assert faded[-1] == 0

    # Ring buffer
    ring = rb_mod.PCMByteRingBuffer(capacity_bytes=200, prebuffer_bytes=40, fade_out_bytes=16)
    assert ring._rust is None
    assert ring.write(b"\x01\x00" * 20) == 40
    assert ring.is_primed is True
    out, underrun = ring.read(40)
    assert len(out) == 40 and underrun is False
    assert ring.flush(soft=False) == 0

    # Tanglish
    assert tanglish_mod.contains_tamil("வணக்கம்") is True
    assert tanglish_mod.contains_tamil("hello") is False
    assert "vanakkam" in tanglish_mod.tamil_to_tanglish("வணக்கம்").lower()

    # Grounding
    empty_outcomes = grounding_mod.TurnToolOutcome()
    verdict = grounding_mod.verify_reply_against_tools("I sent the email.", empty_outcomes)
    assert verdict.contradiction is True
    assert verdict.status == "unverified"

    # RAG chunking
    long_text = " ".join(f"sentence_{i}." for i in range(120))
    drafts = extractors_mod.chunk_sections(
        [extractors_mod.ExtractedSection(section_label="Body", text=long_text)],
        chunk_chars=200,
        overlap_chars=40,
    )
    assert len(drafts) > 1
    assert all(d.text for d in drafts)

    # System status (must be non-blocking)
    backend = syscontrol_mod.WindowsSystemBackend(workspace_root=Path.cwd())
    sys_status = backend.get_system_status()
    assert {"cpu_percent", "ram_percent", "disks", "battery", "uptime"}.issubset(sys_status)


def test_mock_rs_delegation_contract_audio_and_ring_buffer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_rs = SimpleNamespace(
        compute_rms_bytes=MagicMock(return_value=0.42),
        downmix_to_mono_int16_bytes=MagicMock(return_value=b"\x05\x00\x06\x00"),
        resample_pcm16_bytes=MagicMock(return_value=b"\x01\x00\x02\x00"),
        apply_fade_out_bytes=MagicMock(return_value=np.array([100, 0], dtype="<i2").tobytes()),
        RustPCMByteRingBuffer=_SpyRustRingBuffer,
    )
    _patch_all_rs_modules(monkeypatch, fake_rs)

    samples = np.array([1000, -1000], dtype="<i2")
    assert pcm_mod.compute_rms(samples) == pytest.approx(0.42)
    fake_rs.compute_rms_bytes.assert_called_once_with(samples.tobytes())

    # Passthrough returns exact object without calling Rust
    mono_bytes = b"\x01\x00\x02\x00"
    assert pcm_mod.resample_pcm16(mono_bytes, 16000, 16000, channels=1) is mono_bytes
    fake_rs.downmix_to_mono_int16_bytes.assert_not_called()
    fake_rs.resample_pcm16_bytes.assert_not_called()

    # Same-rate multi-channel delegates to downmix_to_mono_int16_bytes
    stereo = b"\x01\x00\x02\x00\x03\x00\x04\x00"
    assert pcm_mod.resample_pcm16(stereo, 16000, 16000, channels=2) == b"\x05\x00\x06\x00"
    fake_rs.downmix_to_mono_int16_bytes.assert_called_once_with(stereo, 2)

    # Rate conversion delegates to resample_pcm16_bytes
    assert pcm_mod.resample_pcm16(stereo, 48000, 16000, channels=2) == b"\x01\x00\x02\x00"
    fake_rs.resample_pcm16_bytes.assert_called_once_with(stereo, 48000, 16000, 2)

    # Fade-out returns writable <i2 copy
    faded = pcm_mod.apply_fade_out_int16(samples)
    assert faded.tolist() == [100, 0]
    assert faded.flags.writeable is True
    fake_rs.apply_fade_out_bytes.assert_called_once_with(samples.tobytes())

    # Non-<i2 dtype bypasses Rust safely
    f32 = np.array([1000.0, -1000.0], dtype=np.float32)
    assert 0.0 < pcm_mod.compute_rms(f32) < 1.0
    assert fake_rs.compute_rms_bytes.call_count == 1

    # Ring buffer delegates every operation using #8 contract
    ring = rb_mod.PCMByteRingBuffer(capacity_bytes=64, prebuffer_bytes=8, fade_out_bytes=4)
    assert isinstance(ring._rust, _SpyRustRingBuffer)
    assert not hasattr(ring, "_buf")
    assert ring.capacity_bytes == 64
    assert ring.is_primed is False
    assert ring.write(b"\x10\x00" * 6) == 12
    assert ring.available_bytes == 12
    assert ring.is_primed is True
    chunk, underrun = ring.read(4)
    assert chunk == b"\x10\x00\x10\x00"
    assert underrun is False
    assert ring.flush(soft=True) == 4
    assert ring.available_bytes == 4
    ring.mark_end_of_stream()
    assert ring.flush(soft=False) == 4
    assert ring.available_bytes == 0
    assert ring.overflow_count == 0
    assert ring.underrun_count == 0
    call_names = [name for name, _ in ring._rust.calls]
    assert call_names == ["write", "read", "flush_with_fade", "mark_end_of_stream", "clear"]


def test_mock_rs_delegation_contract_system_collectors_and_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snap = {
        "cpu_percent": 12.34,
        "cpu_cores_logical": 8,
        "ram_percent": 50.12,
        "ram_used_gb": 8.019,
        "ram_total_gb": 16.0,
        "disk_percent": 40.5,
        "disk_free_gb": 120.4,
        "disk_total_gb": 200.0,
        "disk_path": "C:\\",
        "battery_percent": 82,
        "battery_plugged": True,
        "uptime_seconds": 3660.0,
    }
    fake_windows = [
        {"hwnd": i + 1, "pid": 100 + i, "title": f"Win {i}", "process_name": "app.exe"}
        for i in range(105)
    ]
    fake_rs = SimpleNamespace(
        get_system_status_fast=MagicMock(return_value=snap),
        list_running_windows_fast=MagicMock(return_value=fake_windows),
        get_volume_fast=MagicMock(return_value=(120, 1)),
        set_volume_fast=MagicMock(return_value=(55, 0)),
        set_mute_fast=MagicMock(return_value=(55, 1)),
        lock_workstation_fast=MagicMock(return_value=True),
        suspend_system_fast=MagicMock(return_value=False),
        contains_tamil_fast=MagicMock(return_value=True),
        tamil_to_tanglish_fast=MagicMock(return_value="mocked-tanglish"),
        has_action_claim_fast=MagicMock(return_value=True),
        has_failure_ack_fast=MagicMock(return_value=False),
        chunk_text_fast=MagicMock(return_value=["chunk-a", "chunk-b"]),
    )
    _patch_all_rs_modules(monkeypatch, fake_rs)

    # system_control
    backend = syscontrol_mod.WindowsSystemBackend(workspace_root=Path("C:/"))
    status = backend.get_system_status()
    fake_rs.get_system_status_fast.assert_called_once()
    assert status["cpu_percent"] == 12.3
    assert status["cpu_cores_logical"] == 8
    assert status["ram_used_gb"] == 8.02
    assert status["ram_total_gb"] == 16.0
    assert status["battery"] == {
        "has_battery": True,
        "percent": 82,
        "plugged_in": True,
        "minutes_left": None,
    }
    assert status["uptime"] == "1h 1m"
    assert status["disks"]["C:\\"] == {
        "free_gb": 120.4,
        "total_gb": 200.0,
        "percent_used": 40.5,
    }

    assert backend.get_volume() == (100, True)  # clamped
    assert backend.set_volume(150) == (55, False)
    fake_rs.set_volume_fast.assert_called_once_with(100)
    assert backend.set_mute(True) == (55, True)
    assert backend.power_action("lock") == "Workstation locked."
    with pytest.raises(RuntimeError, match="SetSuspendState"):
        backend.power_action("sleep")

    # _collectors
    wins = collectors_mod.collect_running_windows_sync("  win  ")
    fake_rs.list_running_windows_fast.assert_called_once_with("win")
    assert len(wins) == 100
    assert wins[0] == {"hwnd": 1, "title": "Win 0", "processName": "app.exe", "pid": 100}

    # tanglish
    assert tanglish_mod.contains_tamil("abc") is True
    assert tanglish_mod.tamil_to_tanglish("வணக்கம்") == "mocked-tanglish"

    # grounding
    verdict = grounding_mod.verify_reply_against_tools("ok", grounding_mod.TurnToolOutcome())
    assert verdict.contradiction is True
    assert verdict.status == "unverified"
    fake_rs.has_action_claim_fast.assert_called_once_with("ok")
    fake_rs.has_failure_ack_fast.assert_called_once_with("ok")

    # extractors: short text bypasses Rust, long text delegates
    short_res = extractors_mod._split_long_block("short", chunk_chars=20, overlap_chars=5)
    assert short_res == ["short"]
    fake_rs.chunk_text_fast.assert_not_called()
    long_res = extractors_mod._split_long_block("a" * 50, chunk_chars=20, overlap_chars=5)
    assert long_res == ["chunk-a", "chunk-b"]
    fake_rs.chunk_text_fast.assert_called_once_with("a" * 50, 20, 5)


def test_oserror_from_rs_falls_back_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("simulated WDAC error")

    failing_rs = SimpleNamespace(
        get_system_status_fast=_boom,
        list_running_windows_fast=_boom,
        contains_tamil_fast=_boom,
        tamil_to_tanglish_fast=_boom,
        has_action_claim_fast=_boom,
        has_failure_ack_fast=_boom,
        chunk_text_fast=_boom,
    )
    _patch_all_rs_modules(monkeypatch, failing_rs)

    assert tanglish_mod.contains_tamil("வணக்கம்") is True
    assert "vanakkam" in tanglish_mod.tamil_to_tanglish("வணக்கம்").lower()
    verdict = grounding_mod.verify_reply_against_tools(
        "I deleted the file.", grounding_mod.TurnToolOutcome()
    )
    assert verdict.contradiction is True
    chunks = extractors_mod._split_long_block("word " * 100, chunk_chars=120, overlap_chars=20)
    assert len(chunks) > 1
    status = syscontrol_mod.WindowsSystemBackend().get_system_status()
    assert "cpu_percent" in status


@pytest.mark.skipif(
    not native_accel.NATIVE_ACCEL_AVAILABLE,
    reason="jarvis_core_rs .pyd not loaded (e.g., WDAC blocked build/load on this host)",
)
def test_live_rust_vs_python_parity(monkeypatch: pytest.MonkeyPatch) -> None:
    rs = native_accel.rs_module()
    assert rs is not None

    # Audio DSP parity
    stereo_48k = np.column_stack(
        [
            np.round(np.sin(np.linspace(0, 20, 960)) * 12000).astype("<i2"),
            np.round(np.cos(np.linspace(0, 20, 960)) * 8000).astype("<i2"),
        ]
    ).tobytes()
    mono_16k_rs = pcm_mod.resample_pcm16(stereo_48k, 48000, 16000, channels=2)
    rms_rs = pcm_mod.compute_rms(pcm_mod.bytes_to_int16(mono_16k_rs))
    fade_in = np.linspace(-10000, 10000, 128, dtype="<i2")
    fade_rs = pcm_mod.apply_fade_out_int16(fade_in)

    # Ring buffer parity sequence
    def _exercise_ring() -> tuple[list[Any], int, int, int, bool]:
        ring = rb_mod.PCMByteRingBuffer(capacity_bytes=64, prebuffer_bytes=16, fade_out_bytes=8)
        events: list[Any] = [
            ring.write(b"\x01\x00" * 4),
            ring.read(8),
            ring.write(b"\x02\x00" * 40),
            ring.read(16),
            ring.flush(soft=True),
            ring.read(8),
        ]
        ring.mark_end_of_stream()
        events.append(ring.read(8))
        return (
            events,
            ring.overflow_count,
            ring.underrun_count,
            ring.available_bytes,
            ring.is_primed,
        )

    ring_rs = _exercise_ring()

    # Text parity samples
    tamil_samples = [
        "வணக்கம் சார், எப்படி இருக்கீங்க?",
        "க்ஷேமம் ஸ்ரீனிவாஸ் ௧௨௩",
        "Pure English text",
        "மிக்ஸ் test ஆமா சரி வேண்டாம்",
    ]
    tanglish_rs = [tanglish_mod.tamil_to_tanglish(s) for s in tamil_samples]

    claim_samples = [
        "I sent the email.",
        "Email has been sent",
        "Delete pannitten",
        "I could not send it, failed.",
        "Just chatting here.",
    ]
    empty_out = grounding_mod.TurnToolOutcome()
    grounding_rs = [grounding_mod.verify_reply_against_tools(s, empty_out) for s in claim_samples]

    doc_text = "\n\n".join(f"Paragraph {i}: " + ("hello world " * 25) for i in range(6))
    chunks_rs = extractors_mod._split_long_block(doc_text, chunk_chars=300, overlap_chars=60)

    sys_rs = rs.get_system_status_fast("C:\\")
    wins_rs = rs.list_running_windows_fast("")

    # Compare against pure-Python fallback
    _patch_all_rs_modules(monkeypatch, None)

    mono_16k_py = pcm_mod.resample_pcm16(stereo_48k, 48000, 16000, channels=2)
    rms_py = pcm_mod.compute_rms(pcm_mod.bytes_to_int16(mono_16k_py))
    fade_py = pcm_mod.apply_fade_out_int16(fade_in)
    ring_py = _exercise_ring()
    tanglish_py = [tanglish_mod.tamil_to_tanglish(s) for s in tamil_samples]
    grounding_py = [grounding_mod.verify_reply_against_tools(s, empty_out) for s in claim_samples]
    chunks_py = extractors_mod._split_long_block(doc_text, chunk_chars=300, overlap_chars=60)

    rs_arr = np.frombuffer(mono_16k_rs, dtype="<i2")
    py_arr = np.frombuffer(mono_16k_py, dtype="<i2")
    assert rs_arr.shape == py_arr.shape
    assert np.max(np.abs(rs_arr.astype(np.int32) - py_arr.astype(np.int32))) <= 1
    assert rms_rs == pytest.approx(rms_py, abs=1e-5)
    assert np.max(np.abs(fade_rs.astype(np.int32) - fade_py.astype(np.int32))) <= 1
    assert ring_rs == ring_py
    assert tanglish_rs == tanglish_py
    assert grounding_rs == grounding_py
    assert chunks_rs == chunks_py

    for key in (
        "cpu_percent",
        "cpu_cores_logical",
        "ram_percent",
        "ram_used_gb",
        "ram_total_gb",
        "disk_percent",
        "disk_free_gb",
        "disk_total_gb",
        "disk_path",
        "battery_percent",
        "battery_plugged",
        "uptime_seconds",
    ):
        assert key in sys_rs
    assert isinstance(wins_rs, list)
    for row in wins_rs[:5]:
        assert {"hwnd", "pid", "title", "process_name"}.issubset(row)
