"""Append-only SQLite WAL audit log for tool executions and security decisions."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jarvis.config.logging_setup import get_logger, redact_text

logger = get_logger("jarvis.security.audit")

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
        """  # noqa: S608 - clauses are static column filters using '?' parameters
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

    def telemetry_series(self, days: int = 14) -> dict[str, Any]:
        """Compute real 14-day risk-tier series, 24h approval decisions, and top tools."""
        safe_days = max(1, min(30, int(days)))
        now_local = datetime.now().astimezone()
        today_date = now_local.date()
        start_date = today_date - timedelta(days=safe_days - 1)

        day_map: dict[str, dict[str, Any]] = {}
        for offset in range(safe_days):
            d = start_date + timedelta(days=offset)
            iso = d.isoformat()
            day_map[iso] = {
                "date": iso,
                "label": d.strftime("%b %d").upper(),
                "safe": 0,
                "confirm": 0,
                "restricted": 0,
                "denied": 0,
                "total": 0,
            }

        hourly = [{"hour": f"{h:02d}", "allowed": 0, "denied": 0} for h in range(24)]
        cutoff_24h = now_local - timedelta(hours=24)
        tool_stats: dict[str, dict[str, Any]] = {}

        cutoff_iso = (datetime.now(UTC) - timedelta(days=safe_days + 1)).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, tool_name, risk_tier, decision, duration_ms
                FROM audit_log
                WHERE timestamp >= ?
                ORDER BY id DESC
                """,
                (cutoff_iso,),
            ).fetchall()

        for ts_raw, tool_name, risk_tier, decision, duration_ms in rows:
            tier_l = str(risk_tier or "safe").lower()
            dec_l = str(decision or "").lower()
            is_denied = dec_l.startswith("denied")

            # Aggregate per-tool stats cleanly
            rec = tool_stats.setdefault(
                str(tool_name),
                {
                    "tool_name": str(tool_name),
                    "count": 0,
                    "denied_count": 0,
                    "total_ms": 0.0,
                    "risk_tier": tier_l,
                },
            )
            rec["count"] += 1
            if is_denied:
                rec["denied_count"] += 1
            rec["total_ms"] += float(duration_ms or 0.0)

            try:
                parsed = datetime.fromisoformat(str(ts_raw))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=UTC)
                local_dt = parsed.astimezone(now_local.tzinfo)
            except ValueError as exc:
                logger.debug("audit_timestamp_parse_skipped", raw=str(ts_raw), error=repr(exc))
                continue

            day_bucket = day_map.get(local_dt.date().isoformat())
            if day_bucket is not None:
                day_bucket["total"] += 1
                if is_denied:
                    day_bucket["denied"] += 1
                elif tier_l == "restricted":
                    day_bucket["restricted"] += 1
                elif tier_l == "confirm":
                    day_bucket["confirm"] += 1
                else:
                    day_bucket["safe"] += 1

            if local_dt >= cutoff_24h:
                h_slot = hourly[local_dt.hour]
                if is_denied:
                    h_slot["denied"] += 1
                elif dec_l == "allowed":
                    h_slot["allowed"] += 1

        top_tools = sorted(
            (
                {
                    "tool_name": v["tool_name"],
                    "count": v["count"],
                    "denied_count": v["denied_count"],
                    "avg_duration_ms": round(v["total_ms"] / max(1, v["count"]), 1),
                    "risk_tier": v["risk_tier"],
                }
                for v in tool_stats.values()
            ),
            key=lambda x: (-int(x["count"]), str(x["tool_name"])),
        )[:15]

        return {
            "daily_14d": list(day_map.values()),
            "hourly_24h": hourly,
            "top_tools": top_tools,
        }
