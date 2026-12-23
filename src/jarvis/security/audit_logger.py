"""Append-only SQLite WAL audit log for tool executions and security decisions."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.config.logging_setup import redact_text

_SENSITIVE_ARG_KEYS = frozenset(
    {
        "api_key",
        "gemini_api_key",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "password",
        "authorization",
    }
)


def sanitize_arguments(value: Any, key: str | None = None) -> Any:
    """Recursively mask sensitive keys and token/secret patterns inside arguments."""
    if key and key.lower() in _SENSITIVE_ARG_KEYS:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): sanitize_arguments(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize_arguments(v) for v in value]
    return value


_sanitize_args = sanitize_arguments


@dataclass(frozen=True)
class AuditEntry:
    """Single recorded entry from the SQLite audit_log table."""

    id: int
    timestamp: str
    session_id: str
    tool_name: str
    args_json: str
    risk_tier: str
    decision: str
    channel: str
    outcome: str
    duration_ms: float


class AuditLogger:
    """Records redacted tool calls, security blocks, and user approvals in SQLite."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    args_json TEXT NOT NULL,
                    risk_tier TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    duration_ms REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_log_timestamp ON audit_log(timestamp DESC)"
            )

    def record(
        self,
        *,
        session_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        risk_tier: str,
        decision: str,
        channel: str,
        outcome: str,
        duration_ms: float,
    ) -> int:
        """Persist one redacted tool audit entry and return its row ID."""
        sanitized = _sanitize_args(arguments)
        args_json = json.dumps(sanitized, ensure_ascii=False, default=str)
        ts = datetime.now(UTC).isoformat()

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO audit_log (
                    timestamp, session_id, tool_name, args_json,
                    risk_tier, decision, channel, outcome, duration_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    session_id,
                    tool_name,
                    args_json,
                    risk_tier,
                    decision,
                    channel,
                    redact_text(outcome),
                    round(duration_ms, 2),
                ),
            )
            return int(cur.lastrowid or 0)

    def recent(self, limit: int = 20) -> list[AuditEntry]:
        """Return up to `limit` most recent audit entries (newest first)."""
        return self.search(limit=limit)

    def search(
        self,
        *,
        query: str = "",
        risk_tier: str = "",
        decision: str = "",
        limit: int = 100,
    ) -> list[AuditEntry]:
        """Filter audit entries by tool/args/outcome query, risk tier, and decision."""
        clauses: list[str] = []
        params: list[Any] = []

        tier_filter = risk_tier.strip().lower()
        if tier_filter and tier_filter != "all":
            clauses.append("LOWER(risk_tier) = ?")
            params.append(tier_filter)

        dec_filter = decision.strip().lower()
        if dec_filter and dec_filter != "all":
            if dec_filter == "denied":
                clauses.append("LOWER(decision) LIKE 'denied%'")
            else:
                clauses.append("LOWER(decision) = ?")
                params.append(dec_filter)

        text_filter = query.strip().lower()
        if text_filter:
            like = f"%{text_filter}%"
            clauses.append(
                "(LOWER(tool_name) LIKE ? OR LOWER(args_json) LIKE ? "
                "OR LOWER(outcome) LIKE ? OR LOWER(channel) LIKE ?)"
            )
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT id, timestamp, session_id, tool_name, args_json,
                   risk_tier, decision, channel, outcome, duration_ms
            FROM audit_log
            {where_sql}
            ORDER BY id DESC
            LIMIT ?
        """
        params.append(max(1, limit))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [AuditEntry(*row) for row in rows]

    def summary_counts(self) -> dict[str, int]:
        """Return aggregate counts across all recorded audit entries."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*),
                    SUM(CASE WHEN LOWER(decision) = 'allowed' THEN 1 ELSE 0 END),
                    SUM(CASE WHEN LOWER(decision) LIKE 'denied%' THEN 1 ELSE 0 END)
                FROM audit_log
                """
            ).fetchone()
        total = int(row[0] or 0) if row else 0
        allowed = int(row[1] or 0) if row else 0
        denied = int(row[2] or 0) if row else 0
        return {
            "total": total,
            "allowed": allowed,
            "denied": denied,
            "other": max(0, total - allowed - denied),
        }
