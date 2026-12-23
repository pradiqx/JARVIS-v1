"""Unit tests for 3-layer memory (SQLite FTS5, ONNX embeddings, Working/Profile/Semantic)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from jarvis.config.settings import load_settings
from jarvis.core import EventBus, MemoryUpdatedEvent
from jarvis.memory import (
    MemoryDatabase,
    MemoryManager,
    OnnxMultilingualEmbedder,
    ProfileStore,
    SemanticMemoryStore,
    WorkingMemory,
    build_safe_fts_query,
)
from jarvis.security import AuditLogger
from jarvis.tools.builtin import ForgetMemoryTool
from jarvis.tools.builtin.assistant_meta import ForgetMemoryArgs
from jarvis.tools.builtin.productivity import ProductivityStore


class _BilingualFakeEmbedder:
    """Deterministic multilingual semantic embedder mapping concepts across English & Tamil."""

    def _encode(self, text: str) -> np.ndarray:
        low = text.lower()
        # Dim 0: coffee/drink, Dim 1: python/coding, Dim 2: chennai/city
        vec = np.zeros(4, dtype=np.float32)
        if any(k in low for k in ("coffee", "kaapi", "காபி", "drink", "filter")):
            vec[0] = 1.0
        if any(k in low for k in ("python", "jarvis", "code", "coding", "நிரல்")):
            vec[1] = 1.0
        if any(k in low for k in ("chennai", "சென்னை", "city", "weather")):
            vec[2] = 1.0
        if float(np.linalg.norm(vec)) == 0.0:
            vec[3] = 1.0
        return (vec / np.linalg.norm(vec)).astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray | None:
        return self._encode(text)

    def embed_passage(self, text: str) -> np.ndarray | None:
        return self._encode(text)


def test_memory_db_coexists_with_audit_and_productivity_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "jarvis_memory.db"
    AuditLogger(db_path)
    ProductivityStore(db_path)
    mem_db = MemoryDatabase(db_path)

    with mem_db.connect() as conn:
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    for expected in (
        "audit_log",
        "reminders",
        "notes_tasks",
        "user_profile",
        "episodes",
        "turns",
        "schema_migrations",
    ):
        assert expected in tables


def test_safe_fts_query_preserves_tamil_and_strips_syntax_chars() -> None:
    q1 = build_safe_fts_query("தமிழ் மற்றும் Python: test-query (foo)?")
    assert '"தமிழ்"' in q1
    assert '"Python"' in q1
    assert '"test"' in q1
    assert build_safe_fts_query("AND OR NOT ???") == ""


def test_onnx_embedder_mean_pooling_with_mocked_session(tmp_path: Path) -> None:
    class _FakeEncoded:
        ids = [101, 2001, 102]
        attention_mask = [1, 1, 0]

    class _FakeTokenizer:
        def encode(self, text: str) -> _FakeEncoded:
            assert text.startswith("query: ") or text.startswith("passage: ")
            return _FakeEncoded()

    class _FakeInp:
        def __init__(self, name: str) -> None:
            self.name = name

    class _FakeSession:
        def get_inputs(self):
            return [_FakeInp("input_ids"), _FakeInp("attention_mask"), _FakeInp("token_type_ids")]

        def run(self, _outputs, feed):
            assert "token_type_ids" in feed
            return [np.array([[[1.0, 0.0], [3.0, 0.0], [100.0, 100.0]]], dtype=np.float32)]

    embedder = OnnxMultilingualEmbedder(
        model_name="intfloat/multilingual-e5-small",
        cache_dir=tmp_path,
        session_loader=lambda _m, _c: (_FakeSession(), _FakeTokenizer()),
    )
    vec = embedder.embed_query("Vanakkam")
    assert vec is not None
    # Mean of [1,0] and [3,0] (third masked out) normalized -> [1.0, 0.0]
    assert np.allclose(vec, np.array([1.0, 0.0], dtype=np.float32))
    assert embedder.is_ready is True


def test_working_memory_rolling_and_incognito() -> None:
    wm = WorkingMemory(max_turns=5, incognito=False)
    for i in range(7):
        _, should_persist = wm.add_turn(speaker="user", text=f"Turn {i}")
        assert should_persist is True
    assert len(wm.recent_turns()) == 5
    assert wm.turn_count == 7

    wm.incognito = True
    _, persist_incog = wm.add_turn(speaker="jarvis", text="Secret chat")
    assert persist_incog is False
    assert "JARVIS: Secret chat" in wm.format_transcript()


def test_hybrid_fts5_and_vector_rrf_recall_english_tamil_tanglish(tmp_path: Path) -> None:
    db = MemoryDatabase(tmp_path / "jarvis_memory.db")
    embedder = _BilingualFakeEmbedder()
    profile = ProfileStore(db, embedder=embedder)
    semantic = SemanticMemoryStore(db, embedder=embedder)

    profile.upsert_fact(
        key="favorite_drink",
        value="Enakku filter kaapi romba pidikkum",
        category="preference",
    )
    profile.upsert_fact(
        key="home_city",
        value="Chennai",
        category="personal",
    )
    semantic.add_episode(
        session_id="s1",
        summary="Discussed building JARVIS voice assistant in Python.",
        topics=["python", "jarvis"],
        turn_count=4,
    )
    semantic.add_turn(session_id="s1", speaker="user", text="தமிழ் பாடம் நன்றாக இருந்தது")

    # Cross-lingual Tamil query ("காபி") matches Tanglish profile fact via semantic vector!
    coffee_hits = semantic.hybrid_search("காபி preference", limit=5)
    assert any(h.source_type == "profile" and "kaapi" in h.text for h in coffee_hits)

    # Exact Tanglish keyword ("kaapi") matches via FTS5 BM25
    tanglish_hits = semantic.hybrid_search("kaapi", limit=5)
    assert tanglish_hits[0].bm25_rank == 1

    # Exact Tamil FTS5 match
    tamil_hits = semantic.hybrid_search("தமிழ்", limit=5)
    assert any(h.source_type == "turn" and "தமிழ்" in h.text for h in tamil_hits)


async def test_memory_manager_incognito_and_targeted_forget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()
    events: list[MemoryUpdatedEvent] = []
    bus.subscribe(MemoryUpdatedEvent, lambda e: events.append(e))

    mgr = MemoryManager(settings, event_bus=bus, embedder=_BilingualFakeEmbedder())
    await mgr.remember_fact(key="editor", value="VS Code", category="work")
    await mgr.remember_fact(key="favorite_drink", value="Filter coffee", category="preference")

    # Turn ON Incognito -> read works, writes are blocked/skipped
    await mgr.set_incognito(True)
    assert await mgr.record_turn(speaker="user", text="Private incognito secret") is False
    assert await mgr.remember_fact(key="secret_pin", value="1234") is None
    assert "VS Code" in mgr.build_session_context()
    assert await mgr.recall("VS Code", limit=3)

    # Nothing from incognito was persisted in turns or profile
    assert mgr.profile.get_fact("secret_pin") is None
    assert await mgr.recall("incognito secret", limit=3) == []

    # Targeted forget works; bulk wipe rejected by ForgetMemoryTool
    forget_tool = ForgetMemoryTool(mgr)
    assert forget_tool.validate_safety(ForgetMemoryArgs(query="*")) is not None
    assert forget_tool.validate_safety(ForgetMemoryArgs(query="all memories")) is not None
    res = await forget_tool.execute(ForgetMemoryArgs(query="favorite_drink"))
    assert res.success is True
    assert res.data["deleted_count"] == 1
    assert mgr.profile.get_fact("favorite_drink") is None
    assert mgr.profile.get_fact("editor") is not None
