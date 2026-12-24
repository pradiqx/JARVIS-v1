"""Layer 2 & 3 hybrid BM25 (FTS5) + vectorized NumPy cosine RRF memory store."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import TextEmbedder, pack_embedding, unpack_embedding

_TOKEN_SPLIT_RE = re.compile(r"[\s.,!?;:\"'()\[\]{}<>/\\|`~@#$%^&*+=_-]+")
_FTS_RESERVED = frozenset({"and", "or", "not", "near"})


@dataclass(frozen=True)
class EpisodeRecord:
    """Consolidated episodic summary of one conversation session."""

    id: int
    session_id: str
    summary: str
    topics: list[str]
    turn_count: int
    started_at_utc: str
    ended_at_utc: str
    created_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize episode for tool output and UI inspection."""
        return {
            "id": self.id,
            "session_id": self.session_id,
            "summary": self.summary,
            "topics": self.topics,
            "turn_count": self.turn_count,
            "created_at_utc": self.created_at_utc,
        }


@dataclass(frozen=True)
class MemoryMatch:
    """Single hybrid-recalled memory item ranked via Reciprocal Rank Fusion."""

    source_type: Literal["profile", "episode", "turn"]
    record_id: int
    text: str
    score: float
    timestamp_utc: str
    bm25_rank: int | None = None
    vector_rank: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize recalled match for Gemini tool responses."""
        return {
            "source_type": self.source_type,
            "record_id": self.record_id,
            "text": self.text,
            "score": round(self.score, 5),
            "timestamp_utc": self.timestamp_utc,
            "bm25_rank": self.bm25_rank,
            "vector_rank": self.vector_rank,
            "metadata": self.metadata,
        }


def build_safe_fts_query(raw_query: str) -> str:
    """Convert raw English/Tamil/Tanglish text into a safe FTS5 OR query."""
    parts = [p.strip() for p in _TOKEN_SPLIT_RE.split(raw_query.strip()) if p.strip()]
    tokens: list[str] = []
    seen: set[str] = set()
    for part in parts:
        cleaned = part.replace('"', "").strip()
        if not cleaned or cleaned.lower() in _FTS_RESERVED:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            tokens.append(f'"{cleaned}"')
        if len(tokens) >= 16:
            break
    return " OR ".join(tokens)


def _row_to_episode(row: Any) -> EpisodeRecord:
    try:
        topics = json.loads(str(row["topics_json"] or "[]"))
        if not isinstance(topics, list):
            topics = []
    except json.JSONDecodeError:
        topics = []
    return EpisodeRecord(
        id=int(row["id"]),
        session_id=str(row["session_id"]),
        summary=str(row["summary"]),
        topics=[str(t) for t in topics],
        turn_count=int(row["turn_count"]),
        started_at_utc=str(row["started_at_utc"]),
        ended_at_utc=str(row["ended_at_utc"]),
        created_at_utc=str(row["created_at_utc"]),
    )


class SemanticMemoryStore:
    """Stores turns and episodes and performs hybrid BM25 + vector RRF search."""

    def __init__(self, db: MemoryDatabase, embedder: TextEmbedder | None = None) -> None:
        self._db = db
        self._embedder = embedder
        self._cache_lock = threading.Lock()
        self._vec_cache: dict[
            int,
            tuple[
                list[tuple[Literal["profile", "episode"], int, str, str, dict[str, Any]]],
                np.ndarray,
            ],
        ] = {}

    def invalidate_vector_cache(self) -> None:
        """Clear cached in-memory NumPy cosine matrices after memory writes/deletes."""
        with self._cache_lock:
            self._vec_cache.clear()

    def add_turn(
        self,
        *,
        session_id: str,
        speaker: str,
        text: str,
        language: str | None = None,
        created_at_utc: str | None = None,
    ) -> int:
        """Persist one conversational turn into turns + turns_fts."""
        clean = text.strip()
        if not clean:
            return 0
        ts = created_at_utc or utc_now_iso()
        with self._db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO turns (session_id, speaker, text, language, created_at_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, speaker, clean, language, ts),
            )
            turn_id = int(cur.lastrowid or 0)
            conn.execute(
                "INSERT INTO turns_fts (turn_id, speaker, text) VALUES (?, ?, ?)",
                (turn_id, speaker, clean),
            )
            return turn_id

    def add_episode(
        self,
        *,
        session_id: str,
        summary: str,
        topics: Sequence[str] = (),
        turn_count: int = 0,
        started_at_utc: str | None = None,
        ended_at_utc: str | None = None,
    ) -> EpisodeRecord:
        """Persist an episodic summary with FTS5 index and optional passage embedding."""
        clean_summary = " ".join(summary.split()).strip()
        if not clean_summary:
            raise ValueError("Episode summary cannot be empty.")
        clean_topics = [str(t).strip() for t in topics if str(t).strip()]
        topics_json = json.dumps(clean_topics, ensure_ascii=False)
        topics_text = ", ".join(clean_topics)
        now_iso = utc_now_iso()
        start_ts = started_at_utc or now_iso
        end_ts = ended_at_utc or now_iso

        passage = f"{clean_summary} Topics: {topics_text}" if topics_text else clean_summary
        vec = self._embedder.embed_passage(passage) if self._embedder is not None else None
        blob, dim = pack_embedding(vec)

        with self._db.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO episodes (
                    session_id, summary, topics_json, turn_count,
                    started_at_utc, ended_at_utc, created_at_utc, embedding, embedding_dim
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    clean_summary,
                    topics_json,
                    turn_count,
                    start_ts,
                    end_ts,
                    now_iso,
                    blob,
                    dim,
                ),
            )
            ep_id = int(cur.lastrowid or 0)
            conn.execute(
                "INSERT INTO episodes_fts (episode_id, summary, topics_text) VALUES (?, ?, ?)",
                (ep_id, clean_summary, topics_text),
            )

        self.invalidate_vector_cache()
        return EpisodeRecord(
            id=ep_id,
            session_id=session_id,
            summary=clean_summary,
            topics=clean_topics,
            turn_count=turn_count,
            started_at_utc=start_ts,
            ended_at_utc=end_ts,
            created_at_utc=now_iso,
        )

    def list_recent_episodes(self, limit: int = 5) -> list[EpisodeRecord]:
        """Return newest consolidated episodes."""
        if limit <= 0:
            return []
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, summary, topics_json, turn_count,
                       started_at_utc, ended_at_utc, created_at_utc
                FROM episodes
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_row_to_episode(row) for row in rows]

    def format_episodes_summary(self, limit: int = 5) -> str:
        """Format recent episodic summaries for pre-session context injection."""
        episodes = self.list_recent_episodes(limit=limit)
        if not episodes:
            return ""
        lines: list[str] = []
        for ep in episodes:
            topic_tag = f" ({', '.join(ep.topics)})" if ep.topics else ""
            lines.append(f"- {ep.summary}{topic_tag}")
        return "\n".join(lines)

    def delete_episode(self, episode_id: int) -> bool:
        """Delete an episodic memory by ID; returns True if deleted."""
        with self._db.connect() as conn:
            conn.execute("DELETE FROM episodes_fts WHERE episode_id = ?", (episode_id,))
            cur = conn.execute("DELETE FROM episodes WHERE id = ?", (episode_id,))
            deleted = cur.rowcount > 0
        if deleted:
            self.invalidate_vector_cache()
        return deleted

    def delete_turn(self, turn_id: int) -> bool:
        """Delete a raw turn row by ID; returns True if deleted."""
        with self._db.connect() as conn:
            conn.execute("DELETE FROM turns_fts WHERE turn_id = ?", (turn_id,))
            cur = conn.execute("DELETE FROM turns WHERE id = ?", (turn_id,))
            return cur.rowcount > 0

    def _bm25_candidates(
        self,
        fts_query: str,
        *,
        limit: int,
        include_turns: bool,
    ) -> list[tuple[Literal["profile", "episode", "turn"], int, str, str, dict[str, Any]]]:
        if not fts_query:
            return []
        candidates: list[
            tuple[Literal["profile", "episode", "turn"], int, str, str, dict[str, Any], float]
        ] = []
        per_table = max(limit * 2, 10)
        with self._db.connect() as conn:
            p_rows = conn.execute(
                """
                SELECT p.id, p.category, p.fact_key, p.fact_value, p.updated_at_utc,
                       bm25(user_profile_fts) AS rank_score
                FROM user_profile_fts
                JOIN user_profile p ON p.id = user_profile_fts.fact_id
                WHERE user_profile_fts MATCH ?
                ORDER BY rank_score ASC
                LIMIT ?
                """,
                (fts_query, per_table),
            ).fetchall()
            for r in p_rows:
                candidates.append(
                    (
                        "profile",
                        int(r["id"]),
                        f"[{r['category']}] {r['fact_key']}: {r['fact_value']}",
                        str(r["updated_at_utc"]),
                        {"category": r["category"], "key": r["fact_key"]},
                        float(r["rank_score"]),
                    )
                )

            e_rows = conn.execute(
                """
                SELECT e.id, e.summary, e.topics_json, e.created_at_utc,
                       bm25(episodes_fts) AS rank_score
                FROM episodes_fts
                JOIN episodes e ON e.id = episodes_fts.episode_id
                WHERE episodes_fts MATCH ?
                ORDER BY rank_score ASC
                LIMIT ?
                """,
                (fts_query, per_table),
            ).fetchall()
            for r in e_rows:
                candidates.append(
                    (
                        "episode",
                        int(r["id"]),
                        str(r["summary"]),
                        str(r["created_at_utc"]),
                        {"topics": json.loads(str(r["topics_json"] or "[]"))},
                        float(r["rank_score"]),
                    )
                )

            if include_turns:
                t_rows = conn.execute(
                    """
                    SELECT t.id, t.speaker, t.text, t.session_id, t.created_at_utc,
                           bm25(turns_fts) AS rank_score
                    FROM turns_fts
                    JOIN turns t ON t.id = turns_fts.turn_id
                    WHERE turns_fts MATCH ?
                    ORDER BY rank_score ASC
                    LIMIT ?
                    """,
                    (fts_query, per_table),
                ).fetchall()
                for r in t_rows:
                    candidates.append(
                        (
                            "turn",
                            int(r["id"]),
                            f"{r['speaker']}: {r['text']}",
                            str(r["created_at_utc"]),
                            {"speaker": r["speaker"], "session_id": r["session_id"]},
                            float(r["rank_score"]),
                        )
                    )

        # Lower SQLite bm25() values are better matches
        candidates.sort(key=lambda item: item[5])
        return [(s, rid, txt, ts, meta) for s, rid, txt, ts, meta, _score in candidates[:per_table]]

    def _vector_candidates(
        self,
        query: str,
        *,
        limit: int,
        min_similarity: float | None = None,
    ) -> list[tuple[Literal["profile", "episode"], int, str, str, dict[str, Any]]]:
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
                p_rows = conn.execute(
                    """
                    SELECT id, category, fact_key, fact_value, updated_at_utc,
                           embedding, embedding_dim
                    FROM user_profile
                    WHERE embedding IS NOT NULL AND embedding_dim = ?
                    """,
                    (q_dim,),
                ).fetchall()
                for r in p_rows:
                    vec = unpack_embedding(r["embedding"], int(r["embedding_dim"]))
                    if vec is None:
                        continue
                    vectors.append(vec)
                    records.append(
                        (
                            "profile",
                            int(r["id"]),
                            f"[{r['category']}] {r['fact_key']}: {r['fact_value']}",
                            str(r["updated_at_utc"]),
                            {"category": r["category"], "key": r["fact_key"]},
                        )
                    )

                e_rows = conn.execute(
                    """
                    SELECT id, summary, topics_json, created_at_utc, embedding, embedding_dim
                    FROM episodes
                    WHERE embedding IS NOT NULL AND embedding_dim = ?
                    """,
                    (q_dim,),
                ).fetchall()
                for r in e_rows:
                    vec = unpack_embedding(r["embedding"], int(r["embedding_dim"]))
                    if vec is None:
                        continue
                    vectors.append(vec)
                    records.append(
                        (
                            "episode",
                            int(r["id"]),
                            str(r["summary"]),
                            str(r["created_at_utc"]),
                            {"topics": json.loads(str(r["topics_json"] or "[]"))},
                        )
                    )

            if not vectors:
                return []

            matrix = np.vstack(vectors)
            with self._cache_lock:
                self._vec_cache[q_dim] = (records, matrix)

        sims = matrix @ q_vec
        ranked_indices = np.argsort(-sims)
        top_k = max(limit * 2, 10)
        hits: list[tuple[Literal["profile", "episode"], int, str, str, dict[str, Any]]] = []
        for idx in ranked_indices[:top_k]:
            if float(sims[idx]) < threshold:
                break
            hits.append(records[int(idx)])
        return hits

    def hybrid_search(
        self,
        query: str,
        *,
        limit: int = 8,
        include_turns: bool = True,
        rrf_k: int = 60,
    ) -> list[MemoryMatch]:
        """Run hybrid FTS5 BM25 + NumPy cosine vector search fused via RRF."""
        clean_query = query.strip()
        if not clean_query:
            return []

        fts_query = build_safe_fts_query(clean_query)
        bm25_hits = self._bm25_candidates(fts_query, limit=limit, include_turns=include_turns)
        vec_hits = self._vector_candidates(clean_query, limit=limit)

        merged: dict[tuple[str, int], dict[str, Any]] = {}
        for rank, (stype, rid, text, ts, meta) in enumerate(bm25_hits, start=1):
            key = (stype, rid)
            entry = merged.setdefault(
                key,
                {
                    "source_type": stype,
                    "record_id": rid,
                    "text": text,
                    "timestamp_utc": ts,
                    "metadata": meta,
                    "score": 0.0,
                    "bm25_rank": None,
                    "vector_rank": None,
                },
            )
            entry["bm25_rank"] = rank
            entry["score"] += 1.0 / (rrf_k + rank)

        for rank, (stype, rid, text, ts, meta) in enumerate(vec_hits, start=1):
            key = (stype, rid)
            entry = merged.setdefault(
                key,
                {
                    "source_type": stype,
                    "record_id": rid,
                    "text": text,
                    "timestamp_utc": ts,
                    "metadata": meta,
                    "score": 0.0,
                    "bm25_rank": None,
                    "vector_rank": None,
                },
            )
            entry["vector_rank"] = rank
            entry["score"] += 1.0 / (rrf_k + rank)

        ordered = sorted(merged.values(), key=lambda item: (-item["score"], item["record_id"]))
        return [
            MemoryMatch(
                source_type=item["source_type"],
                record_id=item["record_id"],
                text=item["text"],
                score=float(item["score"]),
                timestamp_utc=item["timestamp_utc"],
                bm25_rank=item["bm25_rank"],
                vector_rank=item["vector_rank"],
                metadata=item["metadata"],
            )
            for item in ordered[: max(1, limit)]
        ]
