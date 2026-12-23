"""Unit tests for SileroVADDetector, WakeWordDetector, and EchoGuard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.audio.echo_guard import EchoGuard
from jarvis.audio.vad import SileroVADDetector
from jarvis.audio.wake_word import WakeWordDetector


class _SequenceVADModel:
    def __init__(self, scores: list[float]) -> None:
        self._scores = list(scores)
        self._idx = 0
        self.reset_calls = 0

    def predict(self, samples: Any, frame_size: int = 480) -> float:
        assert len(samples) == frame_size
        score = self._scores[min(self._idx, len(self._scores) - 1)]
        self._idx += 1
        return score

    def reset_states(self) -> None:
        self.reset_calls += 1


class _SequenceWakeModel:
    def __init__(self, scores: list[dict[str, float]]) -> None:
        self._scores = list(scores)
        self._idx = 0
        self.reset_calls = 0

    def predict(self, samples: Any) -> dict[str, float]:
        assert len(samples) == 1280
        res = self._scores[min(self._idx, len(self._scores) - 1)]
        self._idx += 1
        return res

    def reset(self) -> None:
        self.reset_calls += 1


def test_silero_vad_accumulates_20ms_to_30ms_and_tracks_hangover(tmp_path: Path) -> None:
    # 30 ms steps: speech(0.9), silence(0.1), silence(0.1) with 60ms hangover
    model = _SequenceVADModel([0.9, 0.1, 0.1])
    vad = SileroVADDetector(
        cache_dir=tmp_path,
        threshold=0.5,
        silence_ms=60,
        model_factory=lambda _d: model,
    )

    frame_20ms = b"\x01\x00" * 320  # 640 bytes = 20 ms
    r1 = vad.process_pcm(frame_20ms)  # 640 B < 960 B
    assert r1.is_speech is False
    assert r1.speech_started is False

    r2 = vad.process_pcm(frame_20ms)  # 1280 B -> pops 960 B (0.9 >= 0.5)
    assert r2.is_speech is True
    assert r2.speech_started is True

    r3 = vad.process_pcm(frame_20ms)  # 320+640 = 960 B -> pops 960 B (0.1 -> 30 ms silence)
    assert r3.is_speech is True
    assert r3.speech_ended is False

    vad.process_pcm(frame_20ms)  # 640 B
    r5 = vad.process_pcm(frame_20ms)  # 1280 B -> pops 960 B (0.1 -> 60 ms silence -> end!)
    assert r5.is_speech is False
    assert r5.speech_ended is True

    vad.reset()
    assert model.reset_calls == 1


def test_wake_word_detector_buffers_80ms_and_applies_cooldown(tmp_path: Path) -> None:
    model = _SequenceWakeModel(
        [
            {"hey_jarvis": 0.12},
            {"hey_jarvis": 0.88},
            {"hey_jarvis": 0.91},  # suppressed by cooldown
        ]
    )
    detector = WakeWordDetector(
        cache_dir=tmp_path,
        model_name="hey_jarvis",
        threshold=0.5,
        cooldown_seconds=5.0,
        model_factory=lambda _d, _m: model,
    )

    frame_20ms = b"\x02\x00" * 320
    # 4 x 20ms = 80ms -> prediction 1 (0.12 < 0.5)
    hits = [detector.process_pcm(frame_20ms) for _ in range(4)]
    assert all(h is None for h in hits)

    # Next 80ms -> prediction 2 (0.88 >= 0.5) -> hit!
    hits2 = [detector.process_pcm(frame_20ms) for _ in range(4)]
    found = [h for h in hits2 if h is not None]
    assert len(found) == 1
    assert found[0].phrase == "hey_jarvis"
    assert found[0].confidence == 0.88
    assert model.reset_calls == 1

    # Immediate repeat within 5s cooldown -> suppressed
    hits3 = [detector.process_pcm(frame_20ms) for _ in range(4)]
    assert all(h is None for h in hits3)


def test_echo_guard_modes_during_active_playback(tmp_path: Path) -> None:
    # Score 0.6 passes normal threshold (0.5) but fails adaptive echo threshold (0.85);
    # score 0.92 cuts through adaptive_vad for close-mic barge-in.
    model = _SequenceVADModel([0.6, 0.92, 0.6])
    vad = SileroVADDetector(cache_dir=tmp_path, threshold=0.5, model_factory=lambda _d: model)
    guard = EchoGuard(vad=vad, mode="adaptive_vad", echo_vad_threshold=0.85)
    frame_30ms = b"\x01\x00" * 480

    # Active speaker output + score 0.6 -> blocked in adaptive_vad
    d1 = guard.evaluate(frame_30ms, buffered_output_bytes=1200)
    assert d1.allow_forward is False

    # Active speaker output + score 0.92 -> barge-in allowed!
    d2 = guard.evaluate(frame_30ms, buffered_output_bytes=1200)
    assert d2.allow_forward is True

    # Half-duplex blocks everything when playback is active
    guard.mode = "half_duplex"
    d3 = guard.evaluate(frame_30ms, buffered_output_bytes=1200)
    assert d3.allow_forward is False

    # Full-duplex allows everything even while playback is active
    guard.mode = "full_duplex"
    d4 = guard.evaluate(frame_30ms, buffered_output_bytes=1200)
    assert d4.allow_forward is True


def test_echo_guard_speaker_turn_gate_and_just_finished_flush(tmp_path: Path) -> None:
    model = _SequenceVADModel([0.1, 0.2])
    vad = SileroVADDetector(cache_dir=tmp_path, threshold=0.5, model_factory=lambda _d: model)
    guard = EchoGuard(vad=vad, mode="half_duplex", tail_holdoff_seconds=0.05)
    frame_30ms = b"\x01\x00" * 480

    # Active speaker turn blocks mic even when ring_buffer momentarily has 0 bytes
    guard.begin_speaker_turn()
    assert guard.is_playback_active(0) is True
    assert guard.evaluate(frame_30ms, buffered_output_bytes=0).allow_forward is False

    # Ending speaker turn keeps mic gated through the decay tail, then triggers flush once
    guard.end_speaker_turn(holdoff=0.03)
    assert guard.is_playback_active(0) is True
    import time

    time.sleep(0.06)
    assert guard.is_playback_active(0) is False
    assert guard.consume_just_finished() is True
    assert guard.consume_just_finished() is False
