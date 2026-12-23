"""Layer 2 structured user profile store (facts, preferences, routines) with FTS5 + vectors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import TextEmbedder, pack_embedding


@dataclass(frozen=True)
class ProfileFact:
    """Persistent user profile fact stored in SQLite."""

    id: int
    category: str
    key: str
    value: str
    confidence: float
    source: str
    created_at_utc: str
    updated_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize fact for tool output and UI inspection."""
        return {
            "id": self.id,
            "category": self.category,
            "key": self.key,
            "value": self.value,
            "confidence": self.confidence,
            "source": self.source,
            "updated_at_utc": self.updated_at_utc,
        }


def _row_to_fact(row: Any) -> ProfileFact:
    return ProfileFact(
        id=int(row["id"]),
        category=str(row["category"]),
        key=str(row["fact_key"]),
        value=str(row["fact_value"]),
        confidence=float(row["confidence"]),
        source=str(row["source"]),
        created_at_utc=str(row["created_at_utc"]),
        updated_at_utc=str(row["updated_at_utc"]),
    )


class ProfileStore:
    """CRUD store for structured user facts backed by user_profile + user_profile_fts."""

    def __init__(self, db: MemoryDatabase, embedder: TextEmbedder | None = None) -> None:
        self._db = db
        self._embedder = embedder

    def upsert_fact(
        self,
        *,
        key: str,
        value: str,
        category: str = "general",
        confidence: float = 1.0,
        source: str = "explicit",
    ) -> ProfileFact:
        """Insert or update a profile fact by key (case-insensitive) and sync FTS5/vector."""
        clean_key = " ".join(key.split()).strip()
        clean_val = " ".join(value.split()).strip()
        clean_cat = (category or "general").strip().lower() or "general"
        if not clean_key or not clean_val:
            raise ValueError("Both fact key and value must be non-empty.")

        conf = max(0.0, min(1.0, float(confidence)))
        now_iso = utc_now_iso()
        passage = f"{clean_cat}: {clean_key} = {clean_val}"
        vec = self._embedder.embed_passage(passage) if self._embedder is not None else None
        blob, dim = pack_embedding(vec)

        with self._db.connect() as conn:
            existing = conn.execute(
                "SELECT id, created_at_utc FROM user_profile WHERE fact_key = ?",
                (clean_key,),
            ).fetchone()

            if existing is not None:
                fact_id = int(existing["id"])
                created_at = str(existing["created_at_utc"])
                conn.execute(
                    """
                    UPDATE user_profile
                    SET category = ?, fact_value = ?, confidence = ?, source = ?,
                        updated_at_utc = ?, embedding = ?, embedding_dim = ?
                    WHERE id = ?
                    """,
                    (clean_cat, clean_val, conf, source, now_iso, blob, dim, fact_id),
                )
                conn.execute("DELETE FROM user_profile_fts WHERE fact_id = ?", (fact_id,))
            else:
                created_at = now_iso
                cur = conn.execute(
                    """
                    INSERT INTO user_profile (
                        category, fact_key, fact_value, confidence, source,
                        created_at_utc, updated_at_utc, embedding, embedding_dim
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clean_cat,
                        clean_key,
                        clean_val,
                        conf,
                        source,
                        created_at,
                        now_iso,
                        blob,
                        dim,
                    ),
                )
                fact_id = int(cur.lastrowid or 0)

            conn.execute(
                """
                INSERT INTO user_profile_fts (fact_id, category, fact_key, fact_value)
                VALUES (?, ?, ?, ?)
                """,
                (fact_id, clean_cat, clean_key, clean_val),
            )

        return ProfileFact(
            id=fact_id,
            category=clean_cat,
            key=clean_key,
            value=clean_val,
            confidence=conf,
            source=source,
            created_at_utc=created_at,
            updated_at_utc=now_iso,
        )

    def get_fact(self, key: str) -> ProfileFact | None:
        """Fetch a single profile fact by exact key (case-insensitive)."""
        clean_key = " ".join(key.split()).strip()
        if not clean_key:
            return None
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT id, category, fact_key, fact_value, confidence, source,
                       created_at_utc, updated_at_utc
                FROM user_profile
                WHERE fact_key = ?
                """,
                (clean_key,),
            ).fetchone()
        return _row_to_fact(row) if row is not None else None

    def list_facts(self, *, category: str | None = None, limit: int = 50) -> list[ProfileFact]:
        """List stored profile facts ordered newest-updated first."""
        params: list[Any] = []
        where = ""
        if category:
            where = "WHERE category = ?"
            params.append(category.strip().lower())
        params.append(max(1, limit))
        with self._db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, category, fact_key, fact_value, confidence, source,
                       created_at_utc, updated_at_utc
                FROM user_profile
                {where}
                ORDER BY updated_at_utc DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [_row_to_fact(row) for row in rows]

    def delete_by_id(self, fact_id: int) -> bool:
        """Delete a profile fact by numeric ID; returns True if deleted."""
        with self._db.connect() as conn:
            conn.execute("DELETE FROM user_profile_fts WHERE fact_id = ?", (fact_id,))
            cur = conn.execute("DELETE FROM user_profile WHERE id = ?", (fact_id,))
            return cur.rowcount > 0

    def delete_by_key(self, key: str) -> bool:
        """Delete a profile fact by key (case-insensitive); returns True if deleted."""
        fact = self.get_fact(key)
        if fact is None:
            return False
        return self.delete_by_id(fact.id)

    def format_summary(self, limit: int = 25) -> str:
        """Format compact user profile lines for pre-session context injection."""
        if limit <= 0:
            return ""
        facts = self.list_facts(limit=limit)
        if not facts:
            return ""
        return "\n".join(f"- [{f.category}] {f.key}: {f.value}" for f in facts)
