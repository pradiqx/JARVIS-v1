"""Atomic downloader for OpenWakeWord & Silero VAD ONNX assets into D:\\.cache."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import openwakeword
import requests

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.audio.assets")


@dataclass(frozen=True)
class WakeAssetPaths:
    """Resolved local ONNX file paths for VAD and wake-word detection."""

    silero_vad_onnx: Path
    melspectrogram_onnx: Path
    embedding_onnx: Path
    wakeword_onnx: Path


def _download_atomic(url: str, target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    logger.info("downloading_onnx_asset", url=url, target=str(target_path))
    with requests.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with tmp_path.open("wb") as handle:
            for chunk in resp.iter_content(chunk_size=16384):
                if chunk:
                    handle.write(chunk)
    tmp_path.replace(target_path)


def ensure_silero_vad_asset(cache_dir: Path) -> Path:
    """Ensure silero_vad.onnx exists inside cache_dir and return its path."""
    oww_dir = cache_dir / "openwakeword"
    url = openwakeword.VAD_MODELS["silero_vad"]["download_url"]
    target = oww_dir / Path(url).name
    if not target.exists():
        _download_atomic(url, target)
    return target


def ensure_wakeword_assets(cache_dir: Path, wake_model_name: str = "hey_jarvis") -> WakeAssetPaths:
    """Ensure all required ONNX files for VAD + OpenWakeWord exist inside D:\\.cache."""
    oww_dir = cache_dir / "openwakeword"
    silero_path = ensure_silero_vad_asset(cache_dir)

    melspec_url = openwakeword.FEATURE_MODELS["melspectrogram"]["download_url"].replace(
        ".tflite", ".onnx"
    )
    embed_url = openwakeword.FEATURE_MODELS["embedding"]["download_url"].replace(".tflite", ".onnx")

    if wake_model_name not in openwakeword.MODELS:
        available = ", ".join(sorted(openwakeword.MODELS.keys()))
        raise ValueError(
            f"Unknown wake_word_model '{wake_model_name}'. Available models: {available}"
        )
    wake_url = openwakeword.MODELS[wake_model_name]["download_url"].replace(".tflite", ".onnx")

    melspec_path = oww_dir / Path(melspec_url).name
    embed_path = oww_dir / Path(embed_url).name
    wake_path = oww_dir / Path(wake_url).name

    for url, path in (
        (melspec_url, melspec_path),
        (embed_url, embed_path),
        (wake_url, wake_path),
    ):
        if not path.exists():
            _download_atomic(url, path)

    return WakeAssetPaths(
        silero_vad_onnx=silero_path,
        melspectrogram_onnx=melspec_path,
        embedding_onnx=embed_path,
        wakeword_onnx=wake_path,
    )
