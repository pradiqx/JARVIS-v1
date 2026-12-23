"""Built-in core assistant tools: sleep transition, local time, and 3-layer memory."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult

if TYPE_CHECKING:
    from jarvis.memory.memory_manager import MemoryManager

_BULK_WIPE_QUERIES = frozenset(
    {"*", "all", "everything", "all memory", "all memories", "wipe", "clear all"}
)


class EnterSleepModeArgs(BaseModel):
    """Arguments accepted by enter_sleep_mode."""

    reason: str = Field(
        default="voice_command",
        description="Short reason why sleep mode was requested.",
    )


class EnterSleepModeTool(BaseTool):
    """Puts JARVIS into low-power local wake-word listening after goodbye playback."""

    name = "enter_sleep_mode"
    description = (
        "Transition JARVIS into low-power local sleep mode after speaking a brief goodbye. "
        "Call this when the user asks you to go to sleep, sleep now, stop listening, or says "
        "thoongu / goodnight Jarvis."
    )
    risk_tier = RiskTier.SAFE
    args_schema = EnterSleepModeArgs

    def __init__(self, on_sleep_requested: Callable[[str], None]) -> None:
        self._on_sleep_requested = on_sleep_requested

    async def execute(self, args: EnterSleepModeArgs) -> ToolResult:
        self._on_sleep_requested(args.reason)
        return ToolResult(
            success=True,
            data={"status": "sleeping_after_goodbye", "reason": args.reason},
        )


class GetCurrentTimeTool(BaseTool):
    """Returns the current local date, time, day of week, and timezone."""

    name = "get_current_time"
    description = (
        "Get the current local date, time, day of week, and timezone on the user's computer."
    )
    risk_tier = RiskTier.SAFE
    args_schema = EmptyArgs

    async def execute(self, _args: EmptyArgs) -> ToolResult:
        now = datetime.now().astimezone()
        return ToolResult(
            success=True,
            data={
                "iso_time": now.isoformat(),
                "readable_time": now.strftime("%I:%M %p").lstrip("0"),
                "date": now.strftime("%A, %B %d, %Y"),
                "timezone": now.tzname() or "local",
            },
        )


class RecallMemoryArgs(BaseModel):
    """Arguments accepted by recall_memory."""

    query: str = Field(
        min_length=1,
        description="Keywords or natural question in English, Tamil, or Tanglish.",
    )
    limit: int = Field(default=6, ge=1, le=15, description="Max memory matches to return.")


class RecallMemoryTool(BaseTool):
    """Searches JARVIS's persistent profile, episodic summaries, and past turns."""

    name = "recall_memory"
    description = (
        "Search long-term memory (user facts, preferences, past session summaries, and quotes) "
        "using hybrid keyword + multilingual semantic recall."
    )
    risk_tier = RiskTier.SAFE
    args_schema = RecallMemoryArgs

    def __init__(self, memory_manager: MemoryManager) -> None:
        self._memory = memory_manager

    async def execute(self, args: RecallMemoryArgs) -> ToolResult:
        matches = await self._memory.recall(args.query, limit=args.limit, include_turns=True)
        return ToolResult(
            success=True,
            data={
                "query": args.query,
                "count": len(matches),
                "matches": [m.to_dict() for m in matches],
                "incognito": self._memory.incognito,
            },
        )


class RememberFactArgs(BaseModel):
    """Arguments accepted by remember_fact."""

    key: str = Field(
        min_length=1,
        max_length=80,
        description="Concise snake_case fact identifier (e.g. 'favorite_coffee', 'home_city').",
    )
    value: str = Field(
        min_length=1,
        max_length=300,
        description="Fact or preference value to remember.",
    )
    category: Literal["personal", "preference", "work", "routine", "general"] = Field(
        default="general",
        description="Fact category.",
    )


class RememberFactTool(BaseTool):
    """Explicitly saves a durable user fact or preference into persistent memory."""

    name = "remember_fact"
    description = (
        "Save or update an important user preference, personal detail, project note, or routine "
        "in long-term memory so JARVIS remembers it across restarts."
    )
    risk_tier = RiskTier.SAFE
    args_schema = RememberFactArgs

    def __init__(self, memory_manager: MemoryManager) -> None:
        self._memory = memory_manager

    async def execute(self, args: RememberFactArgs) -> ToolResult:
        fact = await self._memory.remember_fact(
            key=args.key,
            value=args.value,
            category=args.category,
            confidence=1.0,
            source="explicit_tool",
        )
        if fact is None:
            return ToolResult(
                success=False,
                error="Incognito mode is active; persistent memory writes are paused.",
            )
        return ToolResult(success=True, data={"fact": fact.to_dict()})


class ForgetMemoryArgs(BaseModel):
    """Arguments accepted by forget_memory."""

    query: str | None = Field(
        default=None,
        description="Specific fact key or search phrase identifying the memory to delete.",
    )
    memory_id: int | None = Field(
        default=None,
        ge=1,
        description="Optional numeric record ID (must also specify kind='profile' or 'episode').",
    )
    kind: Literal["auto", "profile", "episode"] = Field(
        default="auto",
        description="Memory store target: 'auto', 'profile', or 'episode'.",
    )


class ForgetMemoryTool(BaseTool):
    """Deletes a targeted profile fact or episodic memory (blocks bulk wipes)."""

    name = "forget_memory"
    description = (
        "Forget/delete one specific memory fact or session summary by key/query or ID. "
        "Bulk wiping all memories is not allowed."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ForgetMemoryArgs

    def __init__(self, memory_manager: MemoryManager) -> None:
        self._memory = memory_manager

    def validate_safety(self, args: ForgetMemoryArgs) -> str | None:
        if args.query:
            norm = " ".join(args.query.lower().split()).strip()
            if norm in _BULK_WIPE_QUERIES or len(norm) < 2:
                return "Bulk memory wipe or overly broad forget query is blocked."
        elif args.memory_id is None:
            return "Provide either a specific query or memory_id to forget."
        return None

    async def execute(self, args: ForgetMemoryArgs) -> ToolResult:
        outcome = await self._memory.forget(
            query=args.query,
            memory_id=args.memory_id,
            kind=args.kind,
        )
        if outcome.get("error"):
            return ToolResult(success=False, error=str(outcome["error"]))
        return ToolResult(success=True, data=outcome)


class SetIncognitoModeArgs(BaseModel):
    """Arguments accepted by set_incognito_mode."""

    enabled: bool = Field(
        description="True to turn ON read-only Incognito mode; False to turn OFF."
    )


class SetIncognitoModeTool(BaseTool):
    """Enables or disables read-only Incognito privacy mode."""

    name = "set_incognito_mode"
    description = (
        "Turn Incognito privacy mode on or off. When ON, JARVIS still remembers existing "
        "context but saves zero new turns, facts, or summaries to disk."
    )
    risk_tier = RiskTier.SAFE
    args_schema = SetIncognitoModeArgs

    def __init__(self, memory_manager: MemoryManager) -> None:
        self._memory = memory_manager

    async def execute(self, args: SetIncognitoModeArgs) -> ToolResult:
        state = await self._memory.set_incognito(args.enabled)
        return ToolResult(success=True, data={"incognito": state})
