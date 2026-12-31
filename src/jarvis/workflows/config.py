"""Pydantic schemas and atomic JSON/SQLite WAL persistence for Workflows."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from jarvis.config.logging_setup import get_logger
from jarvis.core.tanglish import tamil_to_tanglish
from jarvis.workflows.cron import validate_cron_expression

logger = get_logger("jarvis.workflows.config")

_WORKFLOW_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_VOICE_CLEAN_RE = re.compile(r"[^a-z0-9\s]+")


def normalize_voice_phrase(raw: str) -> str:
    """Normalize Tamil/Tanglish/English speech or phrase into lowercase ASCII words."""
    transliterated = tamil_to_tanglish(raw or "").lower()
    cleaned = _VOICE_CLEAN_RE.sub(" ", transliterated)
    return " ".join(cleaned.split())

WorkflowEventKind = Literal[
    "battery_below",
    "battery_plugged_in",
    "cpu_above",
    "ram_above",
    "clipboard_changed",
    "window_focused",
    "file_created",
    "file_modified",
    "state_changed",
    "reminder_triggered",
]


def slugify_workflow_id(raw: str) -> str:
    """Normalize a workflow name into a safe lowercase identifier."""
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned:
        raise ValueError(f"Workflow identifier '{raw}' must contain letters or digits.")
    if not cleaned[0].isalnum():
        cleaned = f"w_{cleaned}"
    return cleaned[:48]


class WorkflowTriggerSpec(BaseModel):
    """Trigger definition supporting cron, interval, one-shot, event, and voice phrases."""

    type: Literal["cron", "interval", "one_shot", "event", "voice_phrase"]
    cron_expr: str | None = None
    interval_seconds: int | None = Field(default=None, ge=5, le=31_536_000)
    run_at_iso: str | None = None
    catch_up_window_seconds: int = Field(default=0, ge=0, le=86400)

    event_kind: WorkflowEventKind | None = None
    threshold: float | None = Field(default=None, ge=0.0, le=100.0)
    watch_path: str | None = None
    filename_glob: str | None = None
    window_pattern: str | None = None
    state_target: str | None = None

    voice_phrases: list[str] = Field(default_factory=list, max_length=20)
    match_mode: Literal["contains", "exact", "starts_with"] = "contains"

    @model_validator(mode="after")
    def _validate_trigger_fields(self) -> WorkflowTriggerSpec:
        if self.type == "cron":
            if not (self.cron_expr and self.cron_expr.strip()):
                raise ValueError("Cron trigger requires 'cron_expr'.")
            self.cron_expr = validate_cron_expression(self.cron_expr)
        elif self.type == "interval":
            if self.interval_seconds is None:
                raise ValueError("Interval trigger requires 'interval_seconds' (>= 5).")
        elif self.type == "one_shot":
            if not (self.run_at_iso and self.run_at_iso.strip()):
                raise ValueError("One-shot trigger requires 'run_at_iso'.")
            datetime.fromisoformat(self.run_at_iso.strip().replace("Z", "+00:00"))
        elif self.type == "event" and self.event_kind is None:
            raise ValueError("Event trigger requires 'event_kind'.")
        elif self.type == "voice_phrase":
            normalized: list[str] = []
            seen: set[str] = set()
            for phrase in self.voice_phrases:
                norm = normalize_voice_phrase(phrase)
                if norm and norm not in seen:
                    seen.add(norm)
                    normalized.append(norm)
            if not normalized:
                raise ValueError("Voice trigger requires at least one non-empty phrase.")
            self.voice_phrases = normalized
        return self

    def summary(self) -> str:
        if self.type == "cron":
            return f"cron: {self.cron_expr}"
        if self.type == "interval":
            return f"every {self.interval_seconds}s"
        if self.type == "one_shot":
            return f"once: {self.run_at_iso}"
        if self.type == "voice_phrase":
            shown = ", ".join(f'"{p}"' for p in self.voice_phrases[:2])
            extra = len(self.voice_phrases) - 2
            return f"voice: {shown}" + (f" (+{extra})" if extra > 0 else "")
        detail = ""
        if self.threshold is not None:
            detail = f" ({self.threshold:g}%)"
        elif self.watch_path:
            detail = f" ({self.watch_path})"
        elif self.window_pattern:
            detail = f" ({self.window_pattern})"
        elif self.state_target:
            detail = f" ({self.state_target})"
        return f"event: {self.event_kind}{detail}"


class WorkflowStepSpec(BaseModel):
    """Single deterministic tool, AI summarization, or alert/announcement step."""

    id: str = ""
    kind: Literal["tool", "ai_summarize", "notify"]
    tool_name: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    prompt: str | None = Field(default=None, max_length=2000)
    ai_provider: Literal["auto", "ollama", "gemini"] = "auto"
    message: str | None = Field(default=None, max_length=2000)
    title: str = "JARVIS Workflow"
    announce_voice: bool = True
    save_as: str | None = None
    continue_on_error: bool = False
    max_retries: int = Field(default=2, ge=0, le=5)
    retry_backoff_seconds: float = Field(default=0.5, ge=0.0, le=10.0)

    @model_validator(mode="after")
    def _validate_step(self) -> WorkflowStepSpec:
        if self.kind == "tool" and not (self.tool_name and self.tool_name.strip()):
            raise ValueError("Workflow 'tool' step requires non-empty 'tool_name'.")
        if self.kind == "ai_summarize" and not (self.prompt and self.prompt.strip()):
            raise ValueError("Workflow 'ai_summarize' step requires 'prompt'.")
        if self.kind == "notify" and not (self.message and self.message.strip()):
            raise ValueError("Workflow 'notify' step requires 'message'.")
        if self.save_as:
            self.save_as = slugify_workflow_id(self.save_as)
        return self


class WorkflowDefinition(BaseModel):
    """Complete declarative routine / proactive event workflow stored in data/workflows.json."""

    id: str
    name: str
    description: str = ""
    enabled: bool = True
    allow_unattended_tier2: bool = False
    cooldown_seconds: int = Field(default=60, ge=0, le=86400)
    quiet_hours_bypass: bool = False
    trigger: WorkflowTriggerSpec
    steps: list[WorkflowStepSpec] = Field(min_length=1, max_length=20)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, v: str) -> str:
        clean = v.strip().lower()
        if not _WORKFLOW_ID_RE.match(clean):
            raise ValueError(f"Workflow id '{v}' must match ^[a-z0-9][a-z0-9_-]{{0,47}}$.")
        return clean

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("Workflow name must not be empty.")
        return clean

    @model_validator(mode="after")
    def _assign_step_ids(self) -> WorkflowDefinition:
        for idx, step in enumerate(self.steps):
            if not step.id.strip():
                step.id = f"step_{idx + 1}"
        return self


class WorkflowConfigStore:
    """Atomic JSON persistence for user/template workflow definitions (`data/workflows.json`)."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> dict[str, WorkflowDefinition]:
        if not self._path.exists():
            return {}
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("workflows_config_load_failed", path=str(self._path), error=str(exc))
            return {}

        items = raw.get("workflows") if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return {}

        workflows: dict[str, WorkflowDefinition] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                wf = WorkflowDefinition.model_validate(item)
                workflows[wf.id] = wf
            except Exception as exc:
                logger.warning("workflow_entry_invalid", item=item.get("id"), error=str(exc))
        return workflows

    def save(self, workflows: dict[str, WorkflowDefinition]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "workflows": [workflows[wid].model_dump(mode="json") for wid in sorted(workflows)],
        }
        tmp_path = self._path.with_name(f".{self._path.name}.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp_path.replace(self._path)


@dataclass(frozen=True)
class WorkflowRunRecord:
    """Persisted single workflow execution history entry."""

    id: int
    workflow_id: str
    workflow_name: str
    trigger_source: str
    started_at_utc: str
    finished_at_utc: str
    status: str
    summary: str
    step_outputs_json: str
    error: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "trigger_source": self.trigger_source,
            "started_at_utc": self.started_at_utc,
            "finished_at_utc": self.finished_at_utc,
            "status": self.status,
            "summary": self.summary,
            "error": self.error,
        }


@dataclass(frozen=True)
class WorkflowCursor:
    """Last & next scheduled timestamps per workflow persisted across restarts."""

    workflow_id: str
    last_run_utc: str | None
    next_run_utc: str | None


class WorkflowRunStore:
    """SQLite WAL store recording workflow run history and scheduling cursors."""

    def __init__(self, db_path: Path, *, max_runs_history: int = 200) -> None:
        self._db_path = db_path
        self._max_runs = max(20, int(max_runs_history))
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
                CREATE TABLE IF NOT EXISTS workflow_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL,
                    workflow_name TEXT NOT NULL,
                    trigger_source TEXT NOT NULL,
                    started_at_utc TEXT NOT NULL,
                    finished_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    step_outputs_json TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_workflow_runs_wf_id
                ON workflow_runs(workflow_id, id DESC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_cursors (
                    workflow_id TEXT PRIMARY KEY,
                    last_run_utc TEXT,
                    next_run_utc TEXT
                )
                """
            )

    def get_cursor(self, workflow_id: str) -> WorkflowCursor:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT workflow_id, last_run_utc, next_run_utc "
                "FROM workflow_cursors WHERE workflow_id = ?",
                (workflow_id,),
            ).fetchone()
        if row is None:
            return WorkflowCursor(workflow_id=workflow_id, last_run_utc=None, next_run_utc=None)
        return WorkflowCursor(workflow_id=row[0], last_run_utc=row[1], next_run_utc=row[2])

    def set_cursor(
        self,
        workflow_id: str,
        *,
        last_run_utc: str | None = None,
        next_run_utc: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_cursors (workflow_id, last_run_utc, next_run_utc)
                VALUES (?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    last_run_utc = COALESCE(excluded.last_run_utc, workflow_cursors.last_run_utc),
                    next_run_utc = excluded.next_run_utc
                """,
                (workflow_id, last_run_utc, next_run_utc),
            )

    def delete_cursor(self, workflow_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM workflow_cursors WHERE workflow_id = ?", (workflow_id,))

    def record_run(
        self,
        *,
        workflow_id: str,
        workflow_name: str,
        trigger_source: str,
        started_at_utc: str,
        finished_at_utc: str,
        status: str,
        summary: str,
        step_outputs: dict[str, Any],
        error: str = "",
    ) -> WorkflowRunRecord:
        outputs_json = json.dumps(step_outputs, ensure_ascii=False, default=str)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO workflow_runs (
                    workflow_id, workflow_name, trigger_source, started_at_utc,
                    finished_at_utc, status, summary, step_outputs_json, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workflow_id,
                    workflow_name,
                    trigger_source,
                    started_at_utc,
                    finished_at_utc,
                    status,
                    summary[:1000],
                    outputs_json[:8000],
                    error[:1000],
                ),
            )
            run_id = int(cur.lastrowid or 0)
            conn.execute(
                """
                DELETE FROM workflow_runs
                WHERE id NOT IN (
                    SELECT id FROM workflow_runs ORDER BY id DESC LIMIT ?
                )
                """,
                (self._max_runs,),
            )
        return WorkflowRunRecord(
            id=run_id,
            workflow_id=workflow_id,
            workflow_name=workflow_name,
            trigger_source=trigger_source,
            started_at_utc=started_at_utc,
            finished_at_utc=finished_at_utc,
            status=status,
            summary=summary[:1000],
            step_outputs_json=outputs_json[:8000],
            error=error[:1000],
        )

    def recent_runs(
        self,
        *,
        workflow_id: str | None = None,
        limit: int = 30,
    ) -> list[WorkflowRunRecord]:
        cap = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if workflow_id:
                rows = conn.execute(
                    """
                    SELECT id, workflow_id, workflow_name, trigger_source,
                           started_at_utc, finished_at_utc, status, summary,
                           step_outputs_json, error
                    FROM workflow_runs
                    WHERE workflow_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (workflow_id, cap),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, workflow_id, workflow_name, trigger_source,
                           started_at_utc, finished_at_utc, status, summary,
                           step_outputs_json, error
                    FROM workflow_runs
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (cap,),
                ).fetchall()
        return [WorkflowRunRecord(*row) for row in rows]


__all__ = [
    "WorkflowConfigStore",
    "WorkflowCursor",
    "WorkflowDefinition",
    "WorkflowEventKind",
    "WorkflowRunRecord",
    "WorkflowRunStore",
    "WorkflowStepSpec",
    "WorkflowTriggerSpec",
    "slugify_workflow_id",
]
