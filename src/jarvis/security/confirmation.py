"""Prompt-injection-safe Tier-2 approval broker across CLI, GUI, and user speech."""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass
from typing import Any, Literal
from uuid import uuid4

from jarvis.config.logging_setup import get_logger
from jarvis.core.event_bus import EventBus
from jarvis.core.events import ConfirmationRequiredEvent, ConfirmationResponseEvent
from jarvis.security.tiers import RiskTier

logger = get_logger("jarvis.security.confirmation")

ApprovalChannel = Literal["voice", "gui", "cli", "telegram"]
ResolutionChannel = Literal["voice", "gui", "cli", "telegram", "timeout"]

_AFFIRMATIVE_WORDS = frozenset(
    {"yes", "yeah", "yep", "approve", "approved", "confirm", "aama", "seri"}
)
_AFFIRMATIVE_PHRASES = frozenset({"go ahead", "do it"})
_NEGATIVE_WORDS = frozenset(
    {"no", "nope", "deny", "denied", "cancel", "stop", "abort", "vendam", "venam"}
)
_WORD_RE = re.compile(r"[a-zA-Z]+")


@dataclass
class _PendingConfirmation:
    request_id: str
    tool_name: str
    summary: str
    future: asyncio.Future[tuple[bool, ResolutionChannel]]


class ConfirmationBroker:
    """Manages pending Tier-2 confirmations; never allows LLM tool self-approval."""

    def __init__(self, event_bus: EventBus, timeout_seconds: int = 30) -> None:
        self._bus = event_bus
        self._timeout_seconds = max(1, timeout_seconds)
        self._pending: dict[str, _PendingConfirmation] = {}

    @property
    def has_pending(self) -> bool:
        """Return True while at least one confirmation awaits user decision."""
        return bool(self._pending)

    @property
    def pending_ids(self) -> list[str]:
        """Return ordered pending confirmation request IDs."""
        return list(self._pending.keys())

    async def request_confirmation(
        self,
        tool_name: str,
        summary: str,
        risk_tier: RiskTier = RiskTier.CONFIRM,
        arguments: dict[str, Any] | None = None,
        *,
        step: int = 1,
        total_steps: int = 1,
        warning_message: str = "",
    ) -> tuple[bool, ResolutionChannel]:
        """Emit ConfirmationRequiredEvent and await user decision or timeout auto-deny."""
        loop = asyncio.get_running_loop()
        request_id = uuid4().hex[:12]
        future: asyncio.Future[tuple[bool, ResolutionChannel]] = loop.create_future()
        self._pending[request_id] = _PendingConfirmation(
            request_id=request_id,
            tool_name=tool_name,
            summary=summary,
            future=future,
        )

        await self._bus.publish(
            ConfirmationRequiredEvent(
                request_id=request_id,
                tool_name=tool_name,
                summary=summary,
                risk_tier=risk_tier.value,
                timeout_seconds=self._timeout_seconds,
                arguments=dict(arguments or {}),
                step=max(1, int(step)),
                total_steps=max(1, int(total_steps)),
                warning_message=warning_message,
                source="security.confirmation",
            )
        )

        try:
            async with asyncio.timeout(float(self._timeout_seconds)):
                return await future
        except TimeoutError:
            self._pending.pop(request_id, None)
            logger.warning("confirmation_timed_out", request_id=request_id, tool_name=tool_name)
            await self._bus.publish(
                ConfirmationResponseEvent(
                    request_id=request_id,
                    approved=False,
                    channel="timeout",
                    source="security.confirmation",
                )
            )
            return False, "timeout"
        finally:
            self._pending.pop(request_id, None)

    async def resolve(
        self,
        approved: bool,
        channel: ApprovalChannel,
        request_id: str | None = None,
    ) -> bool:
        """Resolve a pending confirmation by ID (or oldest active request if ID is None)."""
        if not self._pending:
            return False
        target_id = request_id or next(iter(self._pending))
        entry = self._pending.pop(target_id, None)
        if entry is None:
            return False

        if not entry.future.done():
            entry.future.set_result((approved, channel))

        await self._bus.publish(
            ConfirmationResponseEvent(
                request_id=target_id,
                approved=approved,
                channel=channel,
                source="security.confirmation",
            )
        )
        logger.info(
            "confirmation_resolved",
            request_id=target_id,
            tool_name=entry.tool_name,
            approved=approved,
            channel=channel,
        )
        return True

    async def handle_user_transcript(self, text: str) -> bool:
        """Check finalized user speech transcript for explicit yes/no when pending."""
        if not self._pending:
            return False
        words_list = _WORD_RE.findall(text.lower())
        if not words_list:
            return False
        words = set(words_list)
        normalized = " ".join(words_list)

        is_yes = bool(words & _AFFIRMATIVE_WORDS) or any(
            phrase in normalized for phrase in _AFFIRMATIVE_PHRASES
        )
        is_no = bool(words & _NEGATIVE_WORDS)

        # Reject ambiguous utterances containing both affirmative and negative cues.
        if is_yes == is_no:
            return False

        return await self.resolve(approved=is_yes, channel="voice")

    def cancel_all(self) -> None:
        """Deny and clean up all pending confirmations during shutdown."""
        for entry in list(self._pending.values()):
            if not entry.future.done():
                with contextlib.suppress(Exception):
                    entry.future.set_result((False, "timeout"))
        self._pending.clear()
