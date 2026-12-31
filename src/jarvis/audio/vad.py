"""Local Silero VAD detector running over signed ONNX Runtime (no PyTorch)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openwakeword.vad import VAD as OwwSileroVAD

from jarvis.audio._assets import ensure_silero_vad_asset
from jarvis.audio.pcm import bytes_to_int16

_VAD_FRAME_SAMPLES = 480  # 30 ms @ 16 kHz
_VAD_FRAME_BYTES = _VAD_FRAME_SAMPLES * 2
_VAD_FRAME_MS = 30.0


@dataclass(frozen=True)
class VADResult:
    """Result returned for each processed 16 kHz PCM chunk."""

    probability: float
    is_speech: bool
    speech_started: bool
    speech_ended: bool


class SileroVADDetector:
    """Stateful local Silero VAD detector with speech onset/offset hysteresis."""

    def __init__(
        self,
        cache_dir: Path,
        threshold: float = 0.5,
        silence_ms: int = 650,
        model_factory: Callable[[Path], Any] | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._threshold = threshold
        self._silence_limit_ms = float(silence_ms)
        self._model_factory = model_factory

        self._model: Any = None
        self._buffer = bytearray()
        self._buf_offset = 0
        self._in_speech = False
        self._silence_elapsed_ms = 0.0
        self._last_prob = 0.0

    @property
    def is_speech_active(self) -> bool:
        """Return True while currently inside an active speech segment."""
        return self._in_speech

    def ensure_loaded(self) -> None:
        """Lazily load silero_vad.onnx into ONNX Runtime."""
        if self._model is not None:
            return
        if self._model_factory is not None:
            self._model = self._model_factory(self._cache_dir)
            return
        onnx_path = ensure_silero_vad_asset(self._cache_dir)
        self._model = OwwSileroVAD(model_path=str(onnx_path), n_threads=1)

    def reset(self) -> None:
        """Clear residual PCM frame buffers and internal LSTM/speech state."""
        self._buffer.clear()
        self._buf_offset = 0
        self._in_speech = False
        self._silence_elapsed_ms = 0.0
        self._last_prob = 0.0
        if self._model is not None and hasattr(self._model, "reset_states"):
            self._model.reset_states()

    def process_pcm(
        self,
        pcm_16khz: bytes,
        threshold_override: float | None = None,
    ) -> VADResult:
        """Feed 16 kHz mono 16-bit LE PCM bytes and evaluate speech boundaries."""
        if not pcm_16khz:
            return VADResult(
                probability=self._last_prob,
                is_speech=self._in_speech,
                speech_started=False,
                speech_ended=False,
            )

        self.ensure_loaded()
        self._buffer.extend(pcm_16khz)

        active_threshold = threshold_override if threshold_override is not None else self._threshold
        speech_started = False
        speech_ended = False
        buf_len = len(self._buffer)

        while buf_len - self._buf_offset >= _VAD_FRAME_BYTES:
            start = self._buf_offset
            end = start + _VAD_FRAME_BYTES
            self._buf_offset = end
            chunk = bytes(self._buffer[start:end])

            samples = bytes_to_int16(chunk)
            prob = float(self._model.predict(samples, frame_size=_VAD_FRAME_SAMPLES))
            self._last_prob = prob

            if prob >= active_threshold:
                self._silence_elapsed_ms = 0.0
                if not self._in_speech:
                    self._in_speech = True
                    speech_started = True
            elif self._in_speech:
                self._silence_elapsed_ms += _VAD_FRAME_MS
                if self._silence_elapsed_ms >= self._silence_limit_ms:
                    self._in_speech = False
                    self._silence_elapsed_ms = 0.0
                    speech_ended = True

        if self._buf_offset == buf_len:
            self._buffer.clear()
            self._buf_offset = 0
        elif self._buf_offset >= _VAD_FRAME_BYTES * 4:
            del self._buffer[: self._buf_offset]
            self._buf_offset = 0

        return VADResult(
            probability=self._last_prob,
            is_speech=self._in_speech,
            speech_started=speech_started,
            speech_ended=speech_ended,
        )
