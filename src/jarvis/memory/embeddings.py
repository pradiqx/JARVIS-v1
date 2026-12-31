"""Local multilingual ONNX text embedder (cached on D:\\) and vector serialization."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.memory.embeddings")

_ONNX_CANDIDATES = (
    "onnx/model_qint8_avx512_vnni.onnx",
    "onnx/model_quantized.onnx",
    "onnx/model_O4.onnx",
    "onnx/model.onnx",
)
_TOKENIZER_CANDIDATES = ("onnx/tokenizer.json", "tokenizer.json")


class TextEmbedder(Protocol):
    """Protocol for bilingual English/Tamil semantic text embedders."""

    def embed_query(self, text: str) -> np.ndarray | None:
        """Compute normalized float32 embedding for a search query."""

    def embed_passage(self, text: str) -> np.ndarray | None:
        """Compute normalized float32 embedding for a stored memory passage."""


def normalize_l2(vec: np.ndarray) -> np.ndarray:
    """L2-normalize a 1D float32 numpy vector safely."""
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12:
        return arr
    return (arr / norm).astype(np.float32)


def pack_embedding(vec: np.ndarray | None) -> tuple[bytes | None, int]:
    """Serialize a float32 embedding vector for SQLite BLOB storage."""
    if vec is None:
        return None, 0
    arr = normalize_l2(vec)
    return arr.tobytes(), int(arr.shape[0])


def unpack_embedding(blob: bytes | None, dim: int | None) -> np.ndarray | None:
    """Deserialize a float32 vector BLOB back into a normalized 1D numpy array."""
    if not blob or not dim or dim <= 0:
        return None
    arr = np.frombuffer(blob, dtype=np.float32)
    if arr.shape[0] != dim:
        return None
    return normalize_l2(arr)


def _download_first_available(
    repo_id: str,
    candidates: tuple[str, ...],
    cache_dir: Path,
) -> Path:
    from huggingface_hub import hf_hub_download

    # Prefer locally cached files first to avoid unnecessary HF Hub calls on startup.
    for filename in candidates:
        try:
            downloaded = hf_hub_download(
                repo_id=repo_id,
                filename=filename,
                cache_dir=str(cache_dir),
                local_files_only=True,
            )
            return Path(downloaded)
        except Exception as exc:
            logger.debug(
                "onnx_cache_miss",
                repo_id=repo_id,
                filename=filename,
                error=str(exc),
            )

    last_exc: Exception | None = None
    for filename in candidates:
        try:
            downloaded = hf_hub_download(
                repo_id=repo_id,
                filename=filename,
                cache_dir=str(cache_dir),
            )
            return Path(downloaded)
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(
        f"None of {candidates} could be fetched from HuggingFace repo '{repo_id}': {last_exc}"
    )


class OnnxMultilingualEmbedder:
    """CPU ONNX Runtime embedder for intfloat/multilingual-e5-small (WinError-4551 safe)."""

    def __init__(
        self,
        model_name: str = "intfloat/multilingual-e5-small",
        cache_dir: Path | None = None,
        *,
        enabled: bool = True,
        max_length: int = 256,
        session_loader: Callable[[str, Path], tuple[Any, Any]] | None = None,
    ) -> None:
        self._model_name = model_name
        self._cache_dir = cache_dir or (Path.cwd() / ".cache" / "fastembed")
        self._enabled = enabled
        self._max_length = max_length
        self._session_loader = session_loader

        self._lock = threading.Lock()
        self._loaded = False
        self._failed = False
        self._session: Any = None
        self._tokenizer: Any = None
        self._input_names: set[str] = set()

    @property
    def is_ready(self) -> bool:
        """Return True once the ONNX session and tokenizer are loaded."""
        return self._loaded and not self._failed

    @property
    def recommended_min_similarity(self) -> float:
        """Cosine threshold separating signal from baseline noise for E5 models."""
        return 0.81 if "e5" in self._model_name.lower() else 0.25

    def _ensure_loaded(self) -> bool:
        if not self._enabled or self._failed:
            return False
        if self._loaded:
            return True
        with self._lock:
            if self._loaded:
                return True
            if self._failed:
                return False
            try:
                self._cache_dir.mkdir(parents=True, exist_ok=True)
                if self._session_loader is not None:
                    session, tokenizer = self._session_loader(self._model_name, self._cache_dir)
                else:
                    import onnxruntime as ort
                    from tokenizers import Tokenizer

                    model_path = _download_first_available(
                        self._model_name, _ONNX_CANDIDATES, self._cache_dir
                    )
                    tok_path = _download_first_available(
                        self._model_name, _TOKENIZER_CANDIDATES, self._cache_dir
                    )
                    tokenizer = Tokenizer.from_file(str(tok_path))
                    tokenizer.enable_truncation(max_length=self._max_length)
                    tokenizer.enable_padding(length=None)
                    sess_opts = ort.SessionOptions()
                    sess_opts.inter_op_num_threads = 1
                    sess_opts.intra_op_num_threads = 2
                    session = ort.InferenceSession(
                        str(model_path),
                        sess_options=sess_opts,
                        providers=["CPUExecutionProvider"],
                    )
                self._session = session
                self._tokenizer = tokenizer
                self._input_names = {inp.name for inp in session.get_inputs()}
                self._loaded = True
                logger.info(
                    "onnx_embedder_loaded",
                    model=self._model_name,
                    cache_dir=str(self._cache_dir),
                )
                return True
            except Exception as exc:
                self._failed = True
                logger.warning(
                    "onnx_embedder_unavailable_fts_only",
                    model=self._model_name,
                    error=str(exc),
                )
                return False

    def _embed_prefixed(self, text: str, prefix: str) -> np.ndarray | None:
        clean = " ".join(text.split()).strip()
        if not clean or not self._ensure_loaded():
            return None
        formatted = f"{prefix}{clean}" if "e5" in self._model_name.lower() else clean
        with self._lock:
            encoded = self._tokenizer.encode(formatted)
            ids = np.asarray([encoded.ids], dtype=np.int64)
            mask = np.asarray([encoded.attention_mask], dtype=np.int64)
            feed: dict[str, np.ndarray] = {
                "input_ids": ids,
                "attention_mask": mask,
            }
            if "token_type_ids" in self._input_names:
                feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            outputs = self._session.run(None, feed)

        token_embs = np.asarray(outputs[0], dtype=np.float32)  # [1, seq, dim]
        mask_expanded = mask[..., None].astype(np.float32)
        summed = (token_embs * mask_expanded).sum(axis=1)
        denom = np.clip(mask_expanded.sum(axis=1), a_min=1e-9, a_max=None)
        pooled = (summed / denom)[0]
        return normalize_l2(pooled)

    def embed_query(self, text: str) -> np.ndarray | None:
        """Embed a search query with E5 'query: ' prefix."""
        return self._embed_prefixed(text, prefix="query: ")

    def embed_passage(self, text: str) -> np.ndarray | None:
        """Embed a stored memory passage with E5 'passage: ' prefix."""
        return self._embed_prefixed(text, prefix="passage: ")


FastEmbedder = OnnxMultilingualEmbedder
