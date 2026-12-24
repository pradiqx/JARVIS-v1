"""SQLite WAL v3 + FTS5 + L2-normalized ONNX vector hybrid RAG chunk store."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import TextEmbedder, pack_embedding, unpack_embedding
from jarvis.memory.semantic_store import build_safe_fts_query
from jarvis.rag.extractors import DocumentChunkDraft


@dataclass(frozen=True)
class RagDocumentRecord:
    """Indexed document row returned by RagStore."""

    id: int
    path: str
    filename: str
    ext: str
    sha256: str
    size_bytes: int
    mtime_ns: int
    chunk_count: int
    status: str
    error_message: str
    indexed_at_utc: str


@dataclass(frozen=True)
class RagChunkMatch:
    """Cited hybrid FTS5 + vector match returned by RagStore.hybrid_search."""

    chunk_id: int
    doc_id: int
    filename: str
    path: str
    section_label: str
    page_number: int | None
    text: str
    score: float

    @property
    def citation(self) -> str:
        """Compact source citation string (e.g. 'spec.pdf · Page 3 · #14')."""
        return f"{self.filename} · {self.section_label} · #{self.chunk_id}"


def _row_to_document(row: Any) -> RagDocumentRecord:
    return RagDocumentRecord(
        id=int(row["id"]),
        path=str(row["path"]),
        filename=str(row["filename"]),
        ext=str(row["ext"]),
        sha256=str(row["sha256"]),
        size_bytes=int(row["size_bytes"]),
        mtime_ns=int(row["mtime_ns"]),
        chunk_count=int(row["chunk_count"]),
        status=str(row["status"]),
        error_message=str(row["error_message"] or ""),
        indexed_at_utc=str(row["indexed_at_utc"]),
    )


class RagStore:
    """Manages indexed documents, chunk embeddings, FTS5 full-text search, and RRF merging."""

    def __init__(self, db: MemoryDatabase, embedder: TextEmbedder | None = None) -> None:
        self._db = db
        self._embedder = embedder
        self._cache_lock = threading.Lock()
        self._vec_cache: dict[
            int,
            tuple[
                list[tuple[int, int, str, str, str, int | None, str]],
                np.ndarray,
            ],
        ] = {}

    def invalidate_vector_cache(self) -> None:
        """Drop in-memory float32 embedding cache after document writes or deletions."""
        with self._cache_lock:
            self._vec_cache.clear()

    def get_document(self, doc_id: int) -> RagDocumentRecord | None:
        """Fetch document metadata by ID."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT id, path, filename, ext, sha256, size_bytes, mtime_ns,
                       chunk_count, status, error_message, indexed_at_utc
                FROM rag_documents
                WHERE id = ?
                """,
                (doc_id,),
            ).fetchone()
        return _row_to_document(row) if row else None

    def get_document_by_path(self, path_str: str) -> RagDocumentRecord | None:
        """Fetch document metadata by canonical case-folded path."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT id, path, filename, ext, sha256, size_bytes, mtime_ns,
                       chunk_count, status, error_message, indexed_at_utc
                FROM rag_documents
                WHERE path = ? COLLATE NOCASE
                """,
                (path_str,),
            ).fetchone()
        return _row_to_document(row) if row else None

    def list_documents(self, limit: int = 500) -> list[RagDocumentRecord]:
        """List indexed documents newest-first."""
        if limit <= 0:
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, path, filename, ext, sha256, size_bytes, mtime_ns,
                       chunk_count, status, error_message, indexed_at_utc
                FROM rag_documents
                ORDER BY indexed_at_utc DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_row_to_document(r) for r in rows]

    def stats(self) -> tuple[int, int]:
        """Return (indexed_document_count, total_chunk_count)."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS doc_count,
                    COALESCE(SUM(chunk_count), 0) AS chunk_count
                FROM rag_documents
                WHERE status = 'indexed'
                """
            ).fetchone()
        if not row:
            return (0, 0)
        return (int(row["doc_count"] or 0), int(row["chunk_count"] or 0))

    def upsert_document_chunks(
        self,
        *,
        path_str: str,
        filename: str,
        ext: str,
        sha256: str,
        size_bytes: int,
        mtime_ns: int,
        chunks: Sequence[DocumentChunkDraft],
        embeddings: Sequence[np.ndarray | None] | None = None,
    ) -> RagDocumentRecord:
        """Replace all chunks and FTS5 entries for a document inside one WAL transaction."""
        now_iso = utc_now_iso()
        chunk_count = len(chunks)
        with self._db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM rag_documents WHERE path = ? COLLATE NOCASE",
                (path_str,),
            ).fetchone()

            if existing is not None:
                doc_id = int(existing["id"])
                conn.execute("DELETE FROM rag_chunks_fts WHERE doc_id = ?", (doc_id,))
                conn.execute("DELETE FROM rag_chunks WHERE doc_id = ?", (doc_id,))
                conn.execute(
                    """
                    UPDATE rag_documents
                    SET path = ?, filename = ?, ext = ?, sha256 = ?, size_bytes = ?,
                        mtime_ns = ?, chunk_count = ?, status = 'indexed',
                        error_message = '', indexed_at_utc = ?
                    WHERE id = ?
                    """,
                    (
                        path_str,
                        filename,
                        ext,
                        sha256,
                        size_bytes,
                        mtime_ns,
                        chunk_count,
                        now_iso,
                        doc_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO rag_documents (
                        path, filename, ext, sha256, size_bytes, mtime_ns,
                        chunk_count, status, error_message, indexed_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'indexed', '', ?)
                    """,
                    (
                        path_str,
                        filename,
                        ext,
                        sha256,
                        size_bytes,
                        mtime_ns,
                        chunk_count,
                        now_iso,
                    ),
                )
                doc_id = int(cur.lastrowid or 0)

            for idx, draft in enumerate(chunks):
                vec = embeddings[idx] if embeddings is not None and idx < len(embeddings) else None
                blob, dim = pack_embedding(vec)
                c_cur = conn.execute(
                    """
                    INSERT INTO rag_chunks (
                        doc_id, chunk_index, section_label, page_number,
                        text, char_count, embedding, embedding_dim
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_id,
                        draft.chunk_index,
                        draft.section_label,
                        draft.page_number,
                        draft.text,
                        len(draft.text),
                        blob,
                        dim,
                    ),
                )
                chunk_id = int(c_cur.lastrowid or 0)
                conn.execute(
                    """
                    INSERT INTO rag_chunks_fts (
                        chunk_id, doc_id, filename, section_label, text
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (chunk_id, doc_id, filename, draft.section_label, draft.text),
                )

        self.invalidate_vector_cache()
        return RagDocumentRecord(
            id=doc_id,
            path=path_str,
            filename=filename,
            ext=ext,
            sha256=sha256,
            size_bytes=size_bytes,
            mtime_ns=mtime_ns,
            chunk_count=chunk_count,
            status="indexed",
            error_message="",
            indexed_at_utc=now_iso,
        )

    def record_error_document(
        self,
        *,
        path_str: str,
        filename: str,
        ext: str,
        sha256: str,
        size_bytes: int,
        mtime_ns: int,
        error_message: str,
    ) -> RagDocumentRecord:
        """Persist extraction error status so HUD/list accurately reflects failed documents."""
        now_iso = utc_now_iso()
        clean_err = error_message.strip()[:400]
        with self._db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM rag_documents WHERE path = ? COLLATE NOCASE",
                (path_str,),
            ).fetchone()
            if existing is not None:
                doc_id = int(existing["id"])
                conn.execute("DELETE FROM rag_chunks_fts WHERE doc_id = ?", (doc_id,))
                conn.execute("DELETE FROM rag_chunks WHERE doc_id = ?", (doc_id,))
                conn.execute(
                    """
                    UPDATE rag_documents
                    SET path = ?, filename = ?, ext = ?, sha256 = ?, size_bytes = ?,
                        mtime_ns = ?, chunk_count = 0, status = 'error',
                        error_message = ?, indexed_at_utc = ?
                    WHERE id = ?
                    """,
                    (
                        path_str,
                        filename,
                        ext,
                        sha256,
                        size_bytes,
                        mtime_ns,
                        clean_err,
                        now_iso,
                        doc_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO rag_documents (
                        path, filename, ext, sha256, size_bytes, mtime_ns,
                        chunk_count, status, error_message, indexed_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 'error', ?, ?)
                    """,
                    (path_str, filename, ext, sha256, size_bytes, mtime_ns, clean_err, now_iso),
                )
                doc_id = int(cur.lastrowid or 0)

        self.invalidate_vector_cache()
        return RagDocumentRecord(
            id=doc_id,
            path=path_str,
            filename=filename,
            ext=ext,
            sha256=sha256,
            size_bytes=size_bytes,
            mtime_ns=mtime_ns,
            chunk_count=0,
            status="error",
            error_message=clean_err,
            indexed_at_utc=now_iso,
        )

    def delete_document(self, doc_id: int) -> bool:
        """Delete a document, its chunks, and its FTS5 rows cleanly."""
        with self._db.connect() as conn:
            conn.execute("DELETE FROM rag_chunks_fts WHERE doc_id = ?", (doc_id,))
            cur = conn.execute("DELETE FROM rag_documents WHERE id = ?", (doc_id,))
            removed = int(cur.rowcount or 0) > 0
        if removed:
            self.invalidate_vector_cache()
        return removed

    def hybrid_search(
        self,
        query: str,
        *,
        limit: int = 5,
        doc_filter: str | None = None,
        min_similarity: float | None = None,
    ) -> list[RagChunkMatch]:
        """Search indexed RAG chunks via FTS5 BM25 + L2 cosine Reciprocal Rank Fusion."""
        clean_query = query.strip()
        if not clean_query or limit <= 0:
            return []

        needle = (doc_filter or "").strip().lower()
        fts_hits = self._fts_candidates(clean_query, limit=limit * 3, doc_filter=needle)
        vec_hits = self._vector_candidates(
            clean_query,
            limit=limit * 3,
            doc_filter=needle,
            min_similarity=min_similarity,
        )

        rrf_k = 60.0
        scores: dict[int, float] = {}
        payloads: dict[int, tuple[int, int, str, str, str, int | None, str]] = {}

        for rank, item in enumerate(fts_hits, start=1):
            cid = item[0]
            payloads[cid] = item
            scores[cid] = scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))

        for rank, item in enumerate(vec_hits, start=1):
            cid = item[0]
            payloads.setdefault(cid, item)
            scores[cid] = scores.get(cid, 0.0) + (1.0 / (rrf_k + rank))

        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        matches: list[RagChunkMatch] = []
        for cid, rrf_score in ranked[:limit]:
            chunk_id, doc_id, filename, path_str, sec_label, page_no, txt = payloads[cid]
            matches.append(
                RagChunkMatch(
                    chunk_id=chunk_id,
                    doc_id=doc_id,
                    filename=filename,
                    path=path_str,
                    section_label=sec_label,
                    page_number=page_no,
                    text=txt,
                    score=round(float(rrf_score), 6),
                )
            )
        return matches

    def _fts_candidates(
        self, query: str, *, limit: int, doc_filter: str
    ) -> list[tuple[int, int, str, str, str, int | None, str]]:
        fts_query = build_safe_fts_query(query)
        if not fts_query:
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id AS chunk_id, c.doc_id, d.filename, d.path,
                       c.section_label, c.page_number, c.text,
                       bm25(rag_chunks_fts) AS rank_score
                FROM rag_chunks_fts
                JOIN rag_chunks c ON c.id = rag_chunks_fts.chunk_id
                JOIN rag_documents d ON d.id = c.doc_id
                WHERE rag_chunks_fts MATCH ?
                ORDER BY rank_score ASC
                LIMIT ?
                """,
                (fts_query, max(limit * 2, 12)),
            ).fetchall()

        hits: list[tuple[int, int, str, str, str, int | None, str]] = []
        for r in rows:
            fname = str(r["filename"])
            fpath = str(r["path"])
            if doc_filter and doc_filter not in fname.lower() and doc_filter not in fpath.lower():
                continue
            hits.append(
                (
                    int(r["chunk_id"]),
                    int(r["doc_id"]),
                    fname,
                    fpath,
                    str(r["section_label"]),
                    int(r["page_number"]) if r["page_number"] is not None else None,
                    str(r["text"]),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    def _vector_candidates(
        self,
        query: str,
        *,
        limit: int,
        doc_filter: str,
        min_similarity: float | None = None,
    ) -> list[tuple[int, int, str, str, str, int | None, str]]:
        if self._embedder is None:
            return []
        threshold = (
            min_similarity
            if min_similarity is not None
            else float(getattr(self._embedder, "recommended_min_similarity", 0.25))
        )
        q_vec = self._embedder.embed_query(query)
        if q_vec is None:
            return []
        q_dim = int(q_vec.shape[0])

        with self._cache_lock:
            cached = self._vec_cache.get(q_dim)

        if cached is not None:
            records, matrix = cached
        else:
            records = []
            vectors: list[np.ndarray] = []
            with self._db.connect() as conn:
                rows = conn.execute(
                    """
                    SELECT c.id AS chunk_id, c.doc_id, d.filename, d.path,
                           c.section_label, c.page_number, c.text,
                           c.embedding, c.embedding_dim
                    FROM rag_chunks c
                    JOIN rag_documents d ON d.id = c.doc_id
                    WHERE c.embedding IS NOT NULL AND c.embedding_dim = ?
                    """,
                    (q_dim,),
                ).fetchall()
                for r in rows:
                    vec = unpack_embedding(r["embedding"], int(r["embedding_dim"]))
                    if vec is None:
                        continue
                    vectors.append(vec)
                    records.append(
                        (
                            int(r["chunk_id"]),
                            int(r["doc_id"]),
                            str(r["filename"]),
                            str(r["path"]),
                            str(r["section_label"]),
                            int(r["page_number"]) if r["page_number"] is not None else None,
                            str(r["text"]),
                        )
                    )
            if not vectors:
                return []
            matrix = np.vstack(vectors)
            with self._cache_lock:
                self._vec_cache[q_dim] = (records, matrix)

        sims = matrix @ q_vec
        ranked_indices = np.argsort(-sims)
        hits: list[tuple[int, int, str, str, str, int | None, str]] = []
        top_scan = max(limit * 3, 20)
        for idx in ranked_indices[:top_scan]:
            if float(sims[idx]) < threshold:
                break
            rec = records[int(idx)]
            if doc_filter:
                fname, fpath = rec[2].lower(), rec[3].lower()
                if doc_filter not in fname and doc_filter not in fpath:
                    continue
            hits.append(rec)
            if len(hits) >= limit:
                break
        return hits


__all__ = ["RagChunkMatch", "RagDocumentRecord", "RagStore"]
