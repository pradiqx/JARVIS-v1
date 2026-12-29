"""PathGuard-enforced Local RAG Document Workspace coordinator."""

from __future__ import annotations

import asyncio
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import RagUpdatedEvent
from jarvis.memory.db import MemoryDatabase
from jarvis.memory.embeddings import TextEmbedder
from jarvis.rag.extractors import (
    ExtractionError,
    chunk_sections,
    extract_document_sections,
    is_supported_doc,
)
from jarvis.rag.store import RagChunkMatch, RagDocumentRecord, RagStore
from jarvis.tools.base import frame_untrusted_external_text

logger = get_logger("jarvis.rag.workspace")


@dataclass(frozen=True)
class IndexSummary:
    """Result breakdown of an indexing or re-indexing pass."""

    indexed_count: int = 0
    unchanged_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    total_chunks: int = 0
    errors: tuple[str, ...] = field(default_factory=tuple)


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class RagWorkspaceManager:
    """Coordinates PathGuard validation, extraction, SHA-256 skip, and hybrid search."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        db: MemoryDatabase,
        embedder: TextEmbedder | None = None,
        event_bus: EventBus | None = None,
        path_guard: Any | None = None,
    ) -> None:
        from jarvis.security.path_guard import PathGuard

        self._settings = settings
        self._bus = event_bus
        self._embedder = embedder
        self._path_guard = path_guard or PathGuard(settings.security)
        self._store = RagStore(db, embedder=embedder)
        self._lock = asyncio.Lock()

    @property
    def store(self) -> RagStore:
        """Expose underlying RagStore."""
        return self._store

    def stats(self) -> dict[str, int]:
        """Return current indexed document and chunk counts."""
        docs, chunks = self._store.stats()
        return {"doc_count": docs, "chunk_count": chunks}

    def list_documents(self, limit: int = 500) -> list[RagDocumentRecord]:
        """Return all tracked workspace documents ordered newest-first."""
        return self._store.list_documents(limit=limit)

    async def _emit(
        self,
        operation: str,
        *,
        path: str | None = None,
        error: str | None = None,
    ) -> None:
        if self._bus is None:
            return
        doc_count, chunk_count = self._store.stats()
        await self._bus.publish(
            RagUpdatedEvent(
                operation=operation,  # type: ignore[arg-type]
                doc_count=doc_count,
                chunk_count=chunk_count,
                path=path,
                error=error,
                source="rag.workspace",
            )
        )

    def _discover_candidate_files(
        self, root_path: Path, *, recursive: bool
    ) -> tuple[list[Path], int]:
        max_files = int(self._settings.rag.max_files_per_batch)
        if root_path.is_file():
            check = self._path_guard.check_path(root_path)
            if not check.allowed or check.resolved is None:
                return ([], 1)
            return ([check.resolved], 0) if is_supported_doc(check.resolved) else ([], 1)

        candidates: list[Path] = []
        skipped = 0
        walker = (
            os.walk(root_path, followlinks=False)
            if recursive
            else [(str(root_path), [], os.listdir(root_path))]
        )
        for dirpath, dirnames, filenames in walker:
            if recursive:
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if not d.startswith(".")
                    and d not in {".venv", "__pycache__", "node_modules"}
                    and self._path_guard.check_path(Path(dirpath) / d).allowed
                )
            for fname in sorted(filenames):
                if fname.startswith("."):
                    skipped += 1
                    continue
                fpath = Path(dirpath) / fname
                if not fpath.is_file() or fpath.is_symlink():
                    skipped += 1
                    continue
                if not is_supported_doc(fpath):
                    skipped += 1
                    continue
                check = self._path_guard.check_path(fpath)
                if not check.allowed or check.resolved is None:
                    skipped += 1
                    continue
                candidates.append(check.resolved)
                if len(candidates) >= max_files:
                    return (candidates, skipped)
        return (candidates, skipped)

    def _index_single_file_sync(
        self, file_path: Path, *, force: bool
    ) -> tuple[str, int, str | None]:
        """Extract, chunk, embed, and persist one file synchronously (runs inside worker thread)."""
        max_bytes = int(self._settings.rag.max_file_size_mb) * 1024 * 1024
        canonical = str(file_path.resolve(strict=False))
        st = file_path.stat()
        sha = _compute_sha256(file_path)

        existing = self._store.get_document_by_path(canonical)
        if (
            not force
            and existing is not None
            and existing.status == "indexed"
            and existing.sha256 == sha
        ):
            return ("unchanged", 0, None)

        try:
            sections = extract_document_sections(file_path, max_file_size_bytes=max_bytes)
            drafts = chunk_sections(
                sections,
                chunk_chars=int(self._settings.rag.chunk_chars),
                overlap_chars=int(self._settings.rag.chunk_overlap_chars),
            )
        except ExtractionError as exc:
            self._store.record_error_document(
                path_str=canonical,
                filename=file_path.name,
                ext=file_path.suffix.lower(),
                sha256=sha,
                size_bytes=int(st.st_size),
                mtime_ns=int(st.st_mtime_ns),
                error_message=str(exc),
            )
            return ("failed", 0, f"{file_path.name}: {exc}")

        if not drafts:
            self._store.upsert_document_chunks(
                path_str=canonical,
                filename=file_path.name,
                ext=file_path.suffix.lower(),
                sha256=sha,
                size_bytes=int(st.st_size),
                mtime_ns=int(st.st_mtime_ns),
                chunks=[],
                embeddings=[],
            )
            return ("indexed", 0, None)

        vectors = (
            [self._embedder.embed_passage(draft.text) for draft in drafts]
            if self._embedder is not None
            else []
        )

        rec = self._store.upsert_document_chunks(
            path_str=canonical,
            filename=file_path.name,
            ext=file_path.suffix.lower(),
            sha256=sha,
            size_bytes=int(st.st_size),
            mtime_ns=int(st.st_mtime_ns),
            chunks=drafts,
            embeddings=vectors,
        )
        return ("indexed", rec.chunk_count, None)

    async def index_path(
        self,
        raw_path: str | Path,
        *,
        recursive: bool = True,
        force: bool = False,
    ) -> IndexSummary:
        """Validate path with PathGuard and index file or folder into local RAG."""
        if not self._settings.rag.enabled:
            raise RuntimeError("Local RAG indexing is disabled in config.")

        check = self._path_guard.check_path(raw_path)
        if not check.allowed or check.resolved is None:
            await self._emit("error", path=str(raw_path), error=check.reason)
            raise PermissionError(check.reason)

        target = check.resolved
        if not target.exists():
            msg = f"Path does not exist: {target}"
            await self._emit("error", path=str(target), error=msg)
            raise FileNotFoundError(msg)

        async with self._lock:
            files, skipped = await asyncio.to_thread(
                self._discover_candidate_files, target, recursive=recursive
            )
            indexed = 0
            unchanged = 0
            failed = 0
            chunks_added = 0
            errors: list[str] = []

            for fpath in files:
                try:
                    status, count, err = await asyncio.to_thread(
                        self._index_single_file_sync, fpath, force=force
                    )
                except Exception as exc:
                    failed += 1
                    errors.append(f"{fpath.name}: {exc}")
                    logger.warning("rag_file_index_failed", path=str(fpath), error=str(exc))
                    continue
                if status == "indexed":
                    indexed += 1
                    chunks_added += count
                elif status == "unchanged":
                    unchanged += 1
                else:
                    failed += 1
                    if err:
                        errors.append(err)

            await self._emit(
                "index",
                path=str(target),
                error=errors[0] if errors and indexed == 0 else None,
            )
            return IndexSummary(
                indexed_count=indexed,
                unchanged_count=unchanged,
                skipped_count=skipped,
                failed_count=failed,
                total_chunks=chunks_added,
                errors=tuple(errors[:10]),
            )

    async def reindex_all(self, *, force: bool = False) -> IndexSummary:
        """Incrementally re-index tracked documents whose files still exist cleanly."""
        async with self._lock:
            docs = self._store.list_documents(limit=500)
            indexed = 0
            unchanged = 0
            skipped = 0
            failed = 0
            chunks_added = 0
            errors: list[str] = []

            for doc in docs:
                fpath = Path(doc.path)
                check = self._path_guard.check_path(fpath)
                if not check.allowed or check.resolved is None or not check.resolved.is_file():
                    skipped += 1
                    continue
                try:
                    status, count, err = await asyncio.to_thread(
                        self._index_single_file_sync, check.resolved, force=force
                    )
                except Exception as exc:
                    failed += 1
                    errors.append(f"{doc.filename}: {exc}")
                    continue
                if status == "indexed":
                    indexed += 1
                    chunks_added += count
                elif status == "unchanged":
                    unchanged += 1
                else:
                    failed += 1
                    if err:
                        errors.append(err)

            await self._emit("reindex")
            return IndexSummary(
                indexed_count=indexed,
                unchanged_count=unchanged,
                skipped_count=skipped,
                failed_count=failed,
                total_chunks=chunks_added,
                errors=tuple(errors[:10]),
            )

    async def remove_document(self, target: int | str) -> dict[str, Any]:
        """Remove an indexed document by doc ID, filename, or exact path."""
        async with self._lock:
            doc: RagDocumentRecord | None = None
            if isinstance(target, int) or (isinstance(target, str) and target.strip().isdigit()):
                doc = self._store.get_document(int(target))
            if doc is None and isinstance(target, str):
                clean = target.strip()
                doc = self._store.get_document_by_path(clean)
                if doc is None and clean:
                    for item in self._store.list_documents(limit=500):
                        if item.filename.lower() == clean.lower():
                            doc = item
                            break
            if doc is None:
                return {"removed": False, "error": f"Document '{target}' not found in RAG index."}
            removed = await asyncio.to_thread(self._store.delete_document, doc.id)
            if removed:
                await self._emit("remove", path=doc.path)
            return {
                "removed": removed,
                "doc_id": doc.id,
                "filename": doc.filename,
                "path": doc.path,
            }

    async def search(
        self,
        query: str,
        *,
        limit: int | None = None,
        doc_filter: str | None = None,
    ) -> list[RagChunkMatch]:
        """Search indexed RAG chunks asynchronously using FTS5 + ONNX cosine RRF."""
        if not self._settings.rag.enabled:
            return []
        top_k = limit if limit is not None else int(self._settings.rag.default_top_k)
        return await asyncio.to_thread(
            self._store.hybrid_search,
            query,
            limit=max(1, top_k),
            doc_filter=doc_filter,
        )

    async def format_auto_context(self, query: str, *, limit: int | None = None) -> str:
        """Return untrusted-framed cited snippets for optional live turn injection."""
        if not self._settings.rag.auto_inject_context or not self._settings.rag.enabled:
            return ""
        top_k = limit if limit is not None else int(self._settings.rag.auto_inject_max_chunks)
        matches = await self.search(query, limit=top_k)
        if not matches:
            return ""
        parts: list[str] = []
        for match in matches:
            framed = frame_untrusted_external_text(
                match.text[:700],
                source=f"doc:{match.filename}:{match.section_label}",
            )
            parts.append(f"[{match.citation}]\n{framed}")
        return "Reference excerpts from user's local workspace documents:\n" + "\n\n".join(parts)


__all__ = ["IndexSummary", "RagWorkspaceManager"]
