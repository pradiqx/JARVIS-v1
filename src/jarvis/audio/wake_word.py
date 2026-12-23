"""Local zero-cloud OpenWakeWord listener using ONNX Runtime."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openwakeword.model import Model as OwwModel

from jarvis.audio._assets import ensure_wakeword_assets
from jarvis.audio.pcm import bytes_to_int16
from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.audio.wake_word")

_WAKE_CHUNK_SAMPLES = 1280  # 80 ms @ 16 kHz (optimal OpenWakeWord step)
_WAKE_CHUNK_BYTES = _WAKE_CHUNK_SAMPLES * 2


@dataclass(frozen=True)
class WakeWordHit:
    """Returned when a local wake phrase exceeds the configured confidence threshold."""

    phrase: str
    confidence: float


class WakeWordDetector:
    """Processes 16 kHz PCM frames in sleep mode with zero cloud API calls."""

    def __init__(
        self,
        cache_dir: Path,
        model_name: str = "hey_jarvis",
        threshold: float = 0.5,
        cooldown_seconds: float = 2.0,
        model_factory: Callable[[Path, str], Any] | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._model_name = model_name
        self._threshold = threshold
        self._cooldown_seconds = cooldown_seconds
        self._model_factory = model_factory

        self._model: Any = None
        self._buffer = bytearray()
        self._last_hit_ts = 0.0

    def ensure_loaded(self) -> None:
        """Download missing ONNX wake assets to D:\\.cache and initialize ONNX model."""
        if self._model is not None:
            return
        if self._model_factory is not None:
            self._model = self._model_factory(self._cache_dir, self._model_name)
            return

        assets = ensure_wakeword_assets(self._cache_dir, wake_model_name=self._model_name)
        self._model = OwwModel(
            wakeword_models=[str(assets.wakeword_onnx)],
            inference_framework="onnx",
            melspec_model_path=str(assets.melspectrogram_onnx),
            embedding_model_path=str(assets.embedding_onnx),
        )
        logger.info(
            "wake_word_model_loaded",
            model=self._model_name,
            cache_dir=str(self._cache_dir),
        )

    def reset(self) -> None:
        """Reset buffered PCM and OpenWakeWord feature history."""
        self._buffer.clear()
        if self._model is not None and hasattr(self._model, "reset"):
            self._model.reset()

    def process_pcm(self, pcm_16khz: bytes) -> WakeWordHit | None:
        """Feed 16 kHz mono 16-bit LE PCM bytes; returns WakeWordHit on wake match."""
        if not pcm_16khz:
            return None
        self.ensure_loaded()
        self._buffer.extend(pcm_16khz)

        while len(self._buffer) >= _WAKE_CHUNK_BYTES:
            chunk = bytes(self._buffer[:_WAKE_CHUNK_BYTES])
            del self._buffer[:_WAKE_CHUNK_BYTES]

            samples = bytes_to_int16(chunk)
            scores = self._model.predict(samples)
            if not isinstance(scores, dict) or not scores:
                continue

            best_phrase, best_score = max(scores.items(), key=lambda kv: float(kv[1]))
            confidence = float(best_score)
            if confidence >= self._threshold:
                now = time.monotonic()
                if (now - self._last_hit_ts) >= self._cooldown_seconds:
                    self._last_hit_ts = now
                    self.reset()
                    return WakeWordHit(phrase=str(best_phrase), confidence=confidence)
        return None
