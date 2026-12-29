"""Unit tests for SemanticMemoryStore FTS5 BM25 + vector RRF hybrid recall."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from jarvis.memory.db import MemoryDatabase
from jarvis.memory.embeddings import normalize_l2
from jarvis.memory.profile_store import ProfileStore
from jarvis.memory.semantic_store import SemanticMemoryStore, build_safe_fts_query


class _StubEmbedder:
    recommended_min_similarity = 0.2

    def _encode(self, text: str) -> np.ndarray:
        low = text.lower()
        vec = np.array(
            [
                1.0 if ("coffee" in low or "filter" in low or "காபி" in low) else 0.05,
                1.0 if ("python" in low or "deploy" in low or "code" in low) else 0.05,
                1.0 if ("meeting" in low or "calendar" in low) else 0.05,
            ],
            dtype=np.float32,
        )
        return normalize_l2(vec)

    def embed_passage(self, text: str) -> np.ndarray:
        return self._encode(text)

    def embed_query(self, text: str) -> np.ndarray:
        return self._encode(text)


def test_build_safe_fts_query_sanitizes_reserved_tokens() -> None:
    q = build_safe_fts_query('Hello and "world" OR not near WORLD வணக்கம்!')
    assert q == '"Hello" OR "world" OR "வணக்கம்"'


def test_semantic_store_episodes_turns_and_hybrid_rrf(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "semantic.db")
    embedder = _StubEmbedder()
    sem = SemanticMemoryStore(db, embedder=embedder)
    profile = ProfileStore(db, embedder=embedder, on_change=sem.invalidate_vector_cache)

    profile.upsert_fact(
        key="morning_beverage",
        value="Prefers hot filter coffee with minimal sugar",
        category="preference",
    )
    ep1 = sem.add_episode(
        session_id="sess-1",
        summary="Reviewed Python async architecture and deployment checks",
        topics=["python", "architecture"],
        turn_count=6,
    )
    turn_id = sem.add_turn(
        session_id="sess-1",
        speaker="user",
        text="Remind me about the deployment coffee break tomorrow",
        language="en",
    )
    assert turn_id > 0

    recent = sem.list_recent_episodes(limit=5)
    assert len(recent) == 1
    assert recent[0].id == ep1.id
    assert "python, architecture" in sem.format_episodes_summary()

    # Hybrid query hits BOTH profile fact (vector + bm25) and turn (bm25)
    hits = sem.hybrid_search("coffee", limit=5, include_turns=True)
    assert any(h.source_type == "profile" for h in hits)
    assert any(h.source_type == "turn" for h in hits)
    profile_hit = next(h for h in hits if h.source_type == "profile")
    assert profile_hit.bm25_rank is not None
    assert profile_hit.vector_rank is not None

    # Turn-only exclusion and vector cache invalidation on deletion
    hits_no_turns = sem.hybrid_search("python deploy", limit=5, include_turns=False)
    assert all(h.source_type != "turn" for h in hits_no_turns)
    assert any(h.source_type == "episode" for h in hits_no_turns)

    assert sem.delete_turn(turn_id) is True
    assert sem.delete_episode(ep1.id) is True
    assert sem.list_recent_episodes(limit=5) == []
