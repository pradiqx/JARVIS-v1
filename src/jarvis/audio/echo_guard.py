"""Adaptive speaker-echo protection for continuous listening and barge-in."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

from jarvis.audio.vad import SileroVADDetector, VADResult

EchoGuardMode = Literal["full_duplex", "adaptive_vad", "half_duplex"]


@dataclass(frozen=True)
class EchoDecision:
    """Decision on whether to forward a 16 kHz mic frame to Gemini Live."""

    allow_forward: bool
    vad_result: VADResult


class EchoGuard:
    """Guards continuous mic streaming against speaker-to-mic self-interruption."""

    def __init__(
        self,
        vad: SileroVADDetector,
        mode: EchoGuardMode = "half_duplex",
        echo_vad_threshold: float = 0.85,
        tail_holdoff_seconds: float = 0.45,
    ) -> None:
        self._vad = vad
        self._mode: EchoGuardMode = mode
        self._echo_vad_threshold = echo_vad_threshold
        self._tail_holdoff_seconds = tail_holdoff_seconds
        self._output_holdoff_until = 0.0
        self._speaker_turn_active = False
        self._was_active = False
        self._just_finished_pending = False

    @property
    def mode(self) -> EchoGuardMode:
        """Current echo protection mode."""
        return self._mode

    @mode.setter
    def mode(self, value: EchoGuardMode) -> None:
        self._mode = value

    def apply_smart_mode(self, *, is_earbuds: bool) -> EchoGuardMode:
        """Select optimal runtime duplex mode for earbuds vs open speakers."""
        self._mode = "full_duplex" if is_earbuds else "adaptive_vad"
        return self._mode

    @property
    def is_speaker_turn_active(self) -> bool:
        """Return True while JARVIS is actively generating/playing a response turn."""
        return self._speaker_turn_active

    def begin_speaker_turn(self, holdoff: float | None = None) -> None:
        """Mark an active speaker turn so mid-turn WebSocket chunk gaps stay gated."""
        self._speaker_turn_active = True
        self._was_active = True
        self._just_finished_pending = False
        span = holdoff if holdoff is not None else self._tail_holdoff_seconds
        self._output_holdoff_until = max(self._output_holdoff_until, time.monotonic() + span)

    def end_speaker_turn(self, holdoff: float | None = None) -> None:
        """Mark end of active speaker turn and start the room-echo decay tail."""
        self._speaker_turn_active = False
        self._was_active = True
        if holdoff is not None:
            self._output_holdoff_until = time.monotonic() + holdoff
        else:
            self._output_holdoff_until = max(
                self._output_holdoff_until, time.monotonic() + self._tail_holdoff_seconds
            )

    def notify_output_audio(self, duration_holdoff: float | None = None) -> None:
        """Extend speaker-active window when fresh 24 kHz output audio arrives."""
        self._was_active = True
        self._just_finished_pending = False
        span = duration_holdoff if duration_holdoff is not None else self._tail_holdoff_seconds
        self._output_holdoff_until = max(self._output_holdoff_until, time.monotonic() + span)

    def notify_output_level(self, rms: float) -> None:
        """Update speaker-active window from playback RMS telemetry."""
        if rms > 0.0:
            self.notify_output_audio(duration_holdoff=self._tail_holdoff_seconds)
        elif not self._speaker_turn_active:
            self._was_active = True
            self._output_holdoff_until = max(
                self._output_holdoff_until,
                time.monotonic() + self._tail_holdoff_seconds,
            )

    def reset_holdoff(self) -> None:
        """Immediately clear speaker holdoff after barge-in or manual /stop."""
        self._speaker_turn_active = False
        self._output_holdoff_until = 0.0
        self._was_active = False
        self._just_finished_pending = False

    def is_playback_active(self, buffered_output_bytes: int) -> bool:
        """Return True while speakers are playing or within post-playback echo decay."""
        active = (
            self._speaker_turn_active
            or buffered_output_bytes > 0
            or time.monotonic() < self._output_holdoff_until
        )
        if active:
            self._was_active = True
            self._just_finished_pending = False
            return True
        if self._was_active:
            self._was_active = False
            self._just_finished_pending = True
        return False

    def consume_just_finished(self) -> bool:
        """Return True once right after speaker decay finishes so callers flush preroll/VAD."""
        if self._just_finished_pending:
            self._just_finished_pending = False
            return True
        return False

    def evaluate(self, pcm_16khz: bytes, buffered_output_bytes: int) -> EchoDecision:
        """Run VAD and return whether this mic frame should stream upstream."""
        playback_active = self.is_playback_active(buffered_output_bytes)

        if not playback_active or self._mode == "full_duplex":
            vad_res = self._vad.process_pcm(pcm_16khz)
            return EchoDecision(allow_forward=True, vad_result=vad_res)

        if self._mode == "half_duplex":
            return EchoDecision(
                allow_forward=False,
                vad_result=VADResult(
                    probability=0.0,
                    is_speech=False,
                    speech_started=False,
                    speech_ended=False,
                ),
            )

        # adaptive_vad: require elevated VAD confidence during speaker playback
        vad_res = self._vad.process_pcm(pcm_16khz, threshold_override=self._echo_vad_threshold)
        return EchoDecision(allow_forward=vad_res.is_speech, vad_result=vad_res)
