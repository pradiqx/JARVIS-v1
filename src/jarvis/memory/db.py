"""SQLite WAL + FTS5 schema and migrations for JARVIS 3-layer memory."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

CURRENT_MEMORY_SCHEMA_VERSION = 3


def utc_now_iso() -> str:
    """Return canonical fixed-width UTC ISO-8601 timestamp string."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class MemoryDatabase:
    """Manages SQLite WAL connections, FTS5 tables, and schema migrations."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    @property
    def db_path(self) -> Path:
        """Path to the SQLite database file."""
        return self._db_path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a configured SQLite WAL connection and close it cleanly on exit."""
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at_utc TEXT NOT NULL
                )
                """
            )
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            current_version = int(row["v"]) if row and row["v"] is not None else 0

            if current_version < 1:
                self._apply_v1(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                    (1, utc_now_iso()),
                )

            if current_version < 2:
                self._apply_v2(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                    (2, utc_now_iso()),
                )

            if current_version < 3:
                self._apply_v3(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at_utc) VALUES (?, ?)",
                    (3, utc_now_iso()),
                )

    def _apply_v1(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_profile (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL DEFAULT 'general',
                fact_key TEXT NOT NULL COLLATE NOCASE UNIQUE,
                fact_value TEXT NOT NULL,
                confidence REAL NOT NULL DEFAULT 1.0,
                source TEXT NOT NULL DEFAULT 'explicit',
                created_at_utc TEXT NOT NULL,
                updated_at_utc TEXT NOT NULL,
                embedding BLOB,
                embedding_dim INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_user_profile_updated
            ON user_profile(updated_at_utc DESC);

            CREATE VIRTUAL TABLE IF NOT EXISTS user_profile_fts USING fts5(
                fact_id UNINDEXED,
                category,
                fact_key,
                fact_value,
                tokenize='unicode61 remove_diacritics 0'
            );

            CREATE TABLE IF NOT EXISTS episodes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                summary TEXT NOT NULL,
                topics_json TEXT NOT NULL DEFAULT '[]',
                turn_count INTEGER NOT NULL DEFAULT 0,
                started_at_utc TEXT NOT NULL,
                ended_at_utc TEXT NOT NULL,
                created_at_utc TEXT NOT NULL,
                embedding BLOB,
                embedding_dim INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_episodes_created
            ON episodes(created_at_utc DESC);

            CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
                episode_id UNINDEXED,
                summary,
                topics_text,
                tokenize='unicode61 remove_diacritics 0'
            );

            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                speaker TEXT NOT NULL,
                text TEXT NOT NULL,
                language TEXT,
                created_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_turns_session
            ON turns(session_id, id);

            CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
                turn_id UNINDEXED,
                speaker UNINDEXED,
                text,
                tokenize='unicode61 remove_diacritics 0'
            );
            """
        )

    def _apply_v2(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profile_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                fact_key TEXT NOT NULL COLLATE NOCASE,
                old_value TEXT NOT NULL,
                new_value TEXT NOT NULL,
                old_confidence REAL NOT NULL DEFAULT 1.0,
                new_confidence REAL NOT NULL DEFAULT 1.0,
                old_source TEXT NOT NULL DEFAULT 'explicit',
                new_source TEXT NOT NULL DEFAULT 'explicit',
                changed_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_profile_history_changed
            ON profile_history(changed_at_utc DESC, id DESC);
            """
        )

    def _apply_v3(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rag_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL COLLATE NOCASE UNIQUE,
                filename TEXT NOT NULL,
                ext TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                mtime_ns INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'indexed',
                error_message TEXT NOT NULL DEFAULT '',
                indexed_at_utc TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_rag_documents_indexed
            ON rag_documents(indexed_at_utc DESC, id DESC);

            CREATE TABLE IF NOT EXISTS rag_chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id INTEGER NOT NULL REFERENCES rag_documents(id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL,
                section_label TEXT NOT NULL DEFAULT 'Body',
                page_number INTEGER,
                text TEXT NOT NULL,
                char_count INTEGER NOT NULL DEFAULT 0,
                embedding BLOB,
                embedding_dim INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_rag_chunks_doc
            ON rag_chunks(doc_id, chunk_index);

            CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                doc_id UNINDEXED,
                filename,
                section_label,
                text,
                tokenize='unicode61 remove_diacritics 0'
            );
            """
        )
