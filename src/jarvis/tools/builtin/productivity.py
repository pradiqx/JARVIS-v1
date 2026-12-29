"""SQLite-backed timers, alarms, reminders, notes, and tasks tools."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult

AlertKind = Literal["timer", "alarm", "reminder"]

_CLOCK_RE = re.compile(
    r"^\s*(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(am|pm)?\s*$",
    re.IGNORECASE,
)


def _to_utc_iso(dt: datetime) -> str:
    """Format an aware datetime in canonical fixed-width UTC ISO string for SQLite."""
    utc_dt = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _local_display(utc_iso: str) -> str:
    dt = datetime.fromisoformat(utc_iso.replace("Z", "+00:00")).astimezone()
    return dt.strftime("%Y-%m-%d %I:%M:%S %p").replace(" 0", " ")


def parse_alarm_time(time_str: str, now_local: datetime | None = None) -> datetime:
    """Parse clock time ('7:30 AM', '19:45') or ISO datetime into an aware local datetime."""
    now = now_local or datetime.now().astimezone()
    text = time_str.strip()
    if not text:
        raise ValueError("Alarm time cannot be empty.")

    match = _CLOCK_RE.match(text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        second = int(match.group(3) or 0)
        ampm = (match.group(4) or "").lower()

        if ampm:
            if not 1 <= hour <= 12:
                raise ValueError(f"Invalid 12-hour clock hour '{hour}'.")
            if ampm == "am":
                hour = 0 if hour == 12 else hour
            elif hour != 12:
                hour += 12
        elif not 0 <= hour <= 23:
            raise ValueError(f"Invalid 24-hour clock hour '{hour}'.")

        if not (0 <= minute <= 59 and 0 <= second <= 59):
            raise ValueError(f"Invalid clock time '{time_str}'.")

        candidate = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"Could not parse alarm time '{time_str}'. Use '07:30', '7:30 AM', or ISO format."
        ) from exc

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=now.tzinfo)
    return parsed.astimezone(now.tzinfo)


@dataclass(frozen=True)
class AlertRecord:
    """Stored timer, alarm, or reminder row."""

    id: int
    kind: AlertKind
    title: str
    trigger_at_utc: str
    duration_seconds: int | None
    status: str
    created_at_utc: str
    fired_at_utc: str | None

    def to_dict(self) -> dict[str, Any]:
        """Serialize alert for tool responses and CLI output."""
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "trigger_at_local": _local_display(self.trigger_at_utc),
            "trigger_at_utc": self.trigger_at_utc,
            "duration_seconds": self.duration_seconds,
            "status": self.status,
        }


@dataclass(frozen=True)
class NoteTaskRecord:
    """Stored note or task row."""

    id: int
    kind: Literal["note", "task"]
    content: str
    completed: bool
    created_at_utc: str
    updated_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize note/task for tool responses and CLI output."""
        return {
            "id": self.id,
            "kind": self.kind,
            "content": self.content,
            "completed": self.completed,
            "created_at_local": _local_display(self.created_at_utc),
        }


class ProductivityStore:
    """SQLite WAL store for persistent timers, alarms, reminders, notes, and tasks."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _open_raw(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = self._open_raw()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    trigger_at_utc TEXT NOT NULL,
                    duration_seconds INTEGER,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at_utc TEXT NOT NULL,
                    fired_at_utc TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_reminders_pending_due
                ON reminders(status, trigger_at_utc)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                )
                """
            )

    def create_alert(
        self,
        *,
        kind: AlertKind,
        title: str,
        trigger_at: datetime,
        duration_seconds: int | None = None,
        now: datetime | None = None,
    ) -> AlertRecord:
        """Persist a new pending timer, alarm, or reminder."""
        now_iso = _to_utc_iso(now or datetime.now(UTC))
        trig_iso = _to_utc_iso(trigger_at)
        clean_title = title.strip() or kind.capitalize()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO reminders (
                    kind, title, trigger_at_utc, duration_seconds, status, created_at_utc
                ) VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (kind, clean_title, trig_iso, duration_seconds, now_iso),
            )
            alert_id = int(cur.lastrowid or 0)
        return AlertRecord(
            id=alert_id,
            kind=kind,
            title=clean_title,
            trigger_at_utc=trig_iso,
            duration_seconds=duration_seconds,
            status="pending",
            created_at_utc=now_iso,
            fired_at_utc=None,
        )

    def list_alerts(
        self,
        *,
        kind: Literal["all", "timer", "alarm", "reminder"] = "all",
        statuses: tuple[str, ...] = ("pending", "fired"),
    ) -> list[AlertRecord]:
        """List timers, alarms, or reminders filtered by status and optional kind."""
        placeholders = ",".join("?" for _ in statuses)
        params: list[Any] = list(statuses)
        where = f"status IN ({placeholders})"
        if kind != "all":
            where = f"{where} AND kind = ?"
            params.append(kind)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, kind, title, trigger_at_utc, duration_seconds,
                       status, created_at_utc, fired_at_utc
                FROM reminders
                WHERE {where}
                ORDER BY trigger_at_utc ASC
                """,  # noqa: S608 - only '?' placeholders and static filter clauses
                params,
            ).fetchall()
        return [AlertRecord(*row) for row in rows]

    def update_alert_status(
        self,
        *,
        new_status: Literal["cancelled", "dismissed"],
        alert_id: int | None = None,
        kind: Literal["all", "timer", "alarm", "reminder"] = "all",
    ) -> int:
        """Cancel pending alerts or dismiss fired alerts; returns number of updated rows."""
        target_status = "pending" if new_status == "cancelled" else "fired"
        params: list[Any] = [new_status, target_status]
        clauses = ["status = ?"]
        if alert_id is not None:
            clauses.append("id = ?")
            params.append(alert_id)
        if kind != "all":
            clauses.append("kind = ?")
            params.append(kind)
        where_sql = " AND ".join(clauses)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE reminders SET status = ? WHERE {where_sql}",  # noqa: S608 - static clauses
                params,
            )
            return int(cur.rowcount)

    def poll_due_alerts(self, now: datetime | None = None) -> list[AlertRecord]:
        """Atomically claim and mark due pending alerts as fired (fires exactly once)."""
        now_dt = now or datetime.now(UTC)
        now_iso = _to_utc_iso(now_dt)
        conn = self._open_raw()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            rows = conn.execute(
                """
                SELECT id, kind, title, trigger_at_utc, duration_seconds,
                       status, created_at_utc, fired_at_utc
                FROM reminders
                WHERE status = 'pending' AND trigger_at_utc <= ?
                ORDER BY trigger_at_utc ASC
                """,
                (now_iso,),
            ).fetchall()
            if not rows:
                conn.execute("COMMIT;")
                return []
            ids = [int(r[0]) for r in rows]
            placeholders = ",".join("?" for _ in ids)
            claim_sql = (
                "UPDATE reminders SET status = 'fired', fired_at_utc = ? "  # noqa: S608 - '?' only
                f"WHERE id IN ({placeholders})"
            )
            conn.execute(claim_sql, [now_iso, *ids])
            conn.execute("COMMIT;")
            return [
                AlertRecord(
                    id=int(r[0]),
                    kind=r[1],
                    title=r[2],
                    trigger_at_utc=r[3],
                    duration_seconds=r[4],
                    status="fired",
                    created_at_utc=r[6],
                    fired_at_utc=now_iso,
                )
                for r in rows
            ]
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def add_note_task(self, *, kind: Literal["note", "task"], content: str) -> NoteTaskRecord:
        """Persist a new note or to-do task."""
        now_iso = _to_utc_iso(datetime.now(UTC))
        clean = content.strip()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO notes_tasks (kind, content, completed, created_at_utc, updated_at_utc)
                VALUES (?, ?, 0, ?, ?)
                """,
                (kind, clean, now_iso, now_iso),
            )
            row_id = int(cur.lastrowid or 0)
        return NoteTaskRecord(
            id=row_id,
            kind=kind,
            content=clean,
            completed=False,
            created_at_utc=now_iso,
            updated_at_utc=now_iso,
        )

    def list_notes_tasks(
        self,
        *,
        kind: Literal["all", "note", "task"] = "all",
        include_completed: bool = False,
    ) -> list[NoteTaskRecord]:
        """List stored notes and/or tasks."""
        with self._connect() as conn:
            if kind != "all" and not include_completed:
                rows = conn.execute(
                    """
                    SELECT id, kind, content, completed, created_at_utc, updated_at_utc
                    FROM notes_tasks
                    WHERE kind = ? AND completed = 0
                    ORDER BY id DESC
                    """,
                    (kind,),
                ).fetchall()
            elif kind != "all":
                rows = conn.execute(
                    """
                    SELECT id, kind, content, completed, created_at_utc, updated_at_utc
                    FROM notes_tasks
                    WHERE kind = ?
                    ORDER BY id DESC
                    """,
                    (kind,),
                ).fetchall()
            elif not include_completed:
                rows = conn.execute(
                    """
                    SELECT id, kind, content, completed, created_at_utc, updated_at_utc
                    FROM notes_tasks
                    WHERE completed = 0
                    ORDER BY id DESC
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, kind, content, completed, created_at_utc, updated_at_utc
                    FROM notes_tasks
                    ORDER BY id DESC
                    """
                ).fetchall()
        return [
            NoteTaskRecord(
                id=int(r[0]),
                kind=r[1],
                content=r[2],
                completed=bool(r[3]),
                created_at_utc=r[4],
                updated_at_utc=r[5],
            )
            for r in rows
        ]

    def complete_task(self, item_id: int) -> bool:
        """Mark a note or task as completed; returns True if found."""
        now_iso = _to_utc_iso(datetime.now(UTC))
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE notes_tasks SET completed = 1, updated_at_utc = ? WHERE id = ?",
                (now_iso, item_id),
            )
            return cur.rowcount > 0

    def delete_note_task(self, item_id: int) -> bool:
        """Delete a note or task by ID; returns True if deleted."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM notes_tasks WHERE id = ?", (item_id,))
            return cur.rowcount > 0


class SetTimerArgs(BaseModel):
    """Arguments accepted by set_timer."""

    seconds: int = Field(ge=1, le=86400, description="Countdown duration in seconds (1-86400).")
    label: str = Field(default="Timer", description="Short descriptive timer label.")


class SetTimerTool(BaseTool):
    """Creates a persistent countdown timer."""

    name = "set_timer"
    description = "Start a countdown timer for a given number of seconds with an optional label."
    risk_tier = RiskTier.SAFE
    args_schema = SetTimerArgs

    def __init__(self, store: ProductivityStore) -> None:
        self._store = store

    async def execute(self, args: SetTimerArgs) -> ToolResult:
        now = datetime.now(UTC)
        trigger_at = now + timedelta(seconds=args.seconds)
        record = self._store.create_alert(
            kind="timer",
            title=args.label,
            trigger_at=trigger_at,
            duration_seconds=args.seconds,
            now=now,
        )
        return ToolResult(success=True, data={"alert": record.to_dict()})


class SetAlarmArgs(BaseModel):
    """Arguments accepted by set_alarm."""

    time_str: str = Field(
        min_length=1,
        description="Target clock time such as '07:30', '7:30 AM', '19:45', or ISO datetime.",
    )
    label: str = Field(default="Alarm", description="Optional alarm label.")


class SetAlarmTool(BaseTool):
    """Schedules an alarm at a specific clock time."""

    name = "set_alarm"
    description = "Set an alarm for a specific clock time (e.g. '7:30 AM', '21:00')."
    risk_tier = RiskTier.SAFE
    args_schema = SetAlarmArgs

    def __init__(self, store: ProductivityStore) -> None:
        self._store = store

    async def execute(self, args: SetAlarmArgs) -> ToolResult:
        try:
            target_local = parse_alarm_time(args.time_str)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))

        record = self._store.create_alert(
            kind="alarm",
            title=args.label,
            trigger_at=target_local,
        )
        return ToolResult(success=True, data={"alert": record.to_dict()})


class AddReminderArgs(BaseModel):
    """Arguments accepted by add_reminder."""

    message: str = Field(min_length=1, description="Reminder message to announce when due.")
    remind_at: str | None = Field(
        default=None,
        description="Optional clock time ('5:00 PM') or ISO datetime.",
    )
    in_minutes: float | None = Field(
        default=None,
        gt=0,
        le=10080,
        description="Optional delay in minutes from now (e.g. 15 or 0.5).",
    )


class AddReminderTool(BaseTool):
    """Schedules a persistent reminder for a relative delay or specific time."""

    name = "add_reminder"
    description = (
        "Add a reminder by specifying either `in_minutes` from now or `remind_at` clock/ISO time."
    )
    risk_tier = RiskTier.SAFE
    args_schema = AddReminderArgs

    def __init__(self, store: ProductivityStore) -> None:
        self._store = store

    async def execute(self, args: AddReminderArgs) -> ToolResult:
        if args.in_minutes is not None:
            trigger_at = datetime.now(UTC) + timedelta(minutes=args.in_minutes)
        elif args.remind_at:
            try:
                trigger_at = parse_alarm_time(args.remind_at)
            except ValueError as exc:
                return ToolResult(success=False, error=str(exc))
        else:
            return ToolResult(
                success=False,
                error="Specify either 'in_minutes' or 'remind_at' for the reminder.",
            )

        record = self._store.create_alert(
            kind="reminder",
            title=args.message,
            trigger_at=trigger_at,
        )
        return ToolResult(success=True, data={"alert": record.to_dict()})


class ManageAlertsArgs(BaseModel):
    """Arguments accepted by manage_alerts."""

    action: Literal["list", "cancel", "dismiss"] = Field(
        description="Operation: 'list' active/fired, 'cancel' pending, or 'dismiss' fired alerts."
    )
    alert_id: int | None = Field(
        default=None,
        description="Optional specific alert ID to cancel or dismiss; omit to affect matching all.",
    )
    kind: Literal["all", "timer", "alarm", "reminder"] = Field(
        default="all",
        description="Filter by alert type: 'all', 'timer', 'alarm', or 'reminder'.",
    )


class ManageAlertsTool(BaseTool):
    """Lists, cancels, or dismisses timers, alarms, and reminders."""

    name = "manage_alerts"
    description = "List, cancel pending, or dismiss fired timers, alarms, and reminders."
    risk_tier = RiskTier.SAFE
    args_schema = ManageAlertsArgs

    def __init__(self, store: ProductivityStore) -> None:
        self._store = store

    async def execute(self, args: ManageAlertsArgs) -> ToolResult:
        if args.action == "list":
            items = self._store.list_alerts(kind=args.kind)
            return ToolResult(
                success=True,
                data={"count": len(items), "alerts": [item.to_dict() for item in items]},
            )
        new_status: Literal["cancelled", "dismissed"] = (
            "cancelled" if args.action == "cancel" else "dismissed"
        )
        updated = self._store.update_alert_status(
            new_status=new_status,
            alert_id=args.alert_id,
            kind=args.kind,
        )
        return ToolResult(
            success=True,
            data={"action": args.action, "updated_count": updated},
        )


class ManageNotesTasksArgs(BaseModel):
    """Arguments accepted by manage_notes_tasks."""

    action: Literal["add", "list", "complete", "delete"] = Field(
        description="Operation: 'add', 'list', 'complete', or 'delete'."
    )
    kind: Literal["all", "note", "task"] = Field(
        default="task",
        description="Item category: 'note', 'task', or 'all' (when listing).",
    )
    content: str | None = Field(
        default=None,
        description="Text content when action='add'.",
    )
    item_id: int | None = Field(
        default=None,
        description="Numeric item ID when action='complete' or 'delete'.",
    )
    include_completed: bool = Field(
        default=False,
        description="Whether to include completed tasks when action='list'.",
    )


class ManageNotesTasksTool(BaseTool):
    """Creates, lists, completes, or deletes persistent notes and tasks in SQLite."""

    name = "manage_notes_tasks"
    description = (
        "Add, list, complete, or delete personal notes and to-do tasks saved in local SQLite."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ManageNotesTasksArgs

    def __init__(self, store: ProductivityStore) -> None:
        self._store = store

    async def execute(self, args: ManageNotesTasksArgs) -> ToolResult:
        if args.action == "add":
            if not args.content or not args.content.strip():
                return ToolResult(success=False, error="'content' is required when action='add'.")
            target_kind: Literal["note", "task"] = "note" if args.kind == "note" else "task"
            item = self._store.add_note_task(kind=target_kind, content=args.content)
            return ToolResult(success=True, data={"item": item.to_dict()})

        if args.action == "list":
            items = self._store.list_notes_tasks(
                kind=args.kind,
                include_completed=args.include_completed,
            )
            return ToolResult(
                success=True,
                data={"count": len(items), "items": [i.to_dict() for i in items]},
            )

        if args.item_id is None:
            return ToolResult(
                success=False,
                error=f"'item_id' is required when action='{args.action}'.",
            )

        if args.action == "complete":
            ok = self._store.complete_task(args.item_id)
            return ToolResult(
                success=ok,
                data={"completed_id": args.item_id},
                error=None if ok else f"Item #{args.item_id} not found.",
            )

        ok = self._store.delete_note_task(args.item_id)
        return ToolResult(
            success=ok,
            data={"deleted_id": args.item_id},
            error=None if ok else f"Item #{args.item_id} not found.",
        )
