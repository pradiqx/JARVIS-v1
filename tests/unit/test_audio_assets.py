"""Unit tests for atomic ONNX wake-word and VAD asset downloader."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jarvis.audio._assets import ensure_silero_vad_asset, ensure_wakeword_assets


class _FakeResp:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 16384) -> list[bytes]:
        return [self._payload]


def test_audio_assets_download_atomically_and_reuse_existing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    downloads: list[str] = []

    monkeypatch.setattr(
        "jarvis.audio._assets.openwakeword.VAD_MODELS",
        {"silero_vad": {"download_url": "https://example.invalid/silero_vad.onnx"}},
    )
    monkeypatch.setattr(
        "jarvis.audio._assets.openwakeword.FEATURE_MODELS",
        {
            "melspectrogram": {"download_url": "https://example.invalid/melspec.tflite"},
            "embedding": {"download_url": "https://example.invalid/embed.tflite"},
        },
    )
    monkeypatch.setattr(
        "jarvis.audio._assets.openwakeword.MODELS",
        {"hey_jarvis": {"download_url": "https://example.invalid/hey_jarvis.tflite"}},
    )

    def _fake_get(url: str, **_kwargs: Any) -> _FakeResp:
        downloads.append(url)
        return _FakeResp(b"onnx-bytes-" + url.encode("ascii"))

    monkeypatch.setattr("jarvis.audio._assets.requests.get", _fake_get)

    paths = ensure_wakeword_assets(tmp_path, wake_model_name="hey_jarvis")
    assert paths.silero_vad_onnx.exists()
    assert paths.melspectrogram_onnx.name == "melspec.onnx"
    assert paths.embedding_onnx.name == "embed.onnx"
    assert paths.wakeword_onnx.name == "hey_jarvis.onnx"
    assert len(downloads) == 4
    assert not list((tmp_path / "openwakeword").glob("*.tmp"))

    # Second invocation reuses existing cached assets without HTTP requests
    downloads.clear()
    vad_only = ensure_silero_vad_asset(tmp_path)
    assert vad_only == paths.silero_vad_onnx
    assert downloads == []

    with pytest.raises(ValueError, match="Unknown wake_word_model"):
        ensure_wakeword_assets(tmp_path, wake_model_name="nonexistent_wake_model")
