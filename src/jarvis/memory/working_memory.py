"""Layer 1 working memory: rolling conversational turn buffer and incognito state."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from jarvis.memory.db import utc_now_iso


@dataclass(frozen=True)
class WorkingTurn:
    """Single finalized turn captured in short-term working memory."""

    speaker: Literal["user", "jarvis"]
    text: str
    language: str | None
    timestamp_utc: str


class WorkingMemory:
    """Holds current session turns in RAM and enforces Incognito write-skipping."""

    def __init__(self, *, max_turns: int = 40, incognito: bool = False) -> None:
        self._max_turns = max(5, max_turns)
        self._incognito = incognito
        self._session_id = uuid4().hex[:12]
        self._started_at_utc = utc_now_iso()
        self._recent: deque[WorkingTurn] = deque(maxlen=self._max_turns)
        self._session_turns: list[WorkingTurn] = []
        self._rollover_queue: list[WorkingTurn] = []

    @property
    def session_id(self) -> str:
        """Active conversation session identifier."""
        return self._session_id

    @property
    def started_at_utc(self) -> str:
        """UTC timestamp when the current working session started."""
        return self._started_at_utc

    @property
    def incognito(self) -> bool:
        """Return True when read-only Incognito privacy mode is active."""
        return self._incognito

    @incognito.setter
    def incognito(self, enabled: bool) -> None:
        self._incognito = bool(enabled)

    @property
    def turn_count(self) -> int:
        """Number of turns recorded in the current session."""
        return len(self._session_turns)

    def add_turn(
        self,
        *,
        speaker: Literal["user", "jarvis"],
        text: str,
        language: str | None = None,
    ) -> tuple[WorkingTurn | None, bool]:
        """Record a turn in RAM; returns (WorkingTurn, should_persist_to_db)."""
        clean = text.strip()
        if not clean:
            return None, False
        turn = WorkingTurn(
            speaker=speaker,
            text=clean,
            language=language,
            timestamp_utc=utc_now_iso(),
        )
        if not self._incognito and len(self._recent) == self._max_turns:
            self._rollover_queue.append(self._recent[0])
        self._recent.append(turn)
        if len(self._session_turns) < 200:
            self._session_turns.append(turn)
        return turn, (not self._incognito)

    def consume_rollover_batch(self, min_turns: int = 8) -> list[WorkingTurn]:
        """Pop accumulated evicted turns once batch threshold is reached for micro-consolidation."""
        if self._incognito or len(self._rollover_queue) < max(2, int(min_turns)):
            return []
        batch = list(self._rollover_queue)
        self._rollover_queue.clear()
        return batch

    @staticmethod
    def format_turns(turns: list[WorkingTurn]) -> str:
        """Format an explicit slice of WorkingTurn records into a consolidation transcript."""
        lines: list[str] = []
        for turn in turns:
            label = "User" if turn.speaker == "user" else "JARVIS"
            lines.append(f"{label}: {turn.text}")
        return "\n".join(lines)

    def recent_turns(self, limit: int | None = None) -> list[WorkingTurn]:
        """Return recent working turns in chronological order."""
        items = list(self._recent)
        if limit is not None and limit >= 0:
            return items[-limit:] if limit > 0 else []
        return items

    def format_transcript(self, max_turns: int = 60) -> str:
        """Format session turns cleanly for LLM consolidation prompts."""
        subset = self._session_turns[-max_turns:] if max_turns > 0 else []
        lines: list[str] = []
        for turn in subset:
            label = "User" if turn.speaker == "user" else "JARVIS"
            lines.append(f"{label}: {turn.text}")
        return "\n".join(lines)

    def reset_session(self) -> str:
        """Clear in-memory turn buffers and start a fresh session_id."""
        self._recent.clear()
        self._session_turns.clear()
        self._rollover_queue.clear()
        self._session_id = uuid4().hex[:12]
        self._started_at_utc = utc_now_iso()
        return self._session_id
