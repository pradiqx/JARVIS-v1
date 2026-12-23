"""Thread/async-safe lifecycle state machine for JARVIS."""

from __future__ import annotations

import asyncio

from jarvis.config.logging_setup import get_logger
from jarvis.core.event_bus import EventBus
from jarvis.core.events import AssistantState, AssistantStateChangedEvent

logger = get_logger("jarvis.core.state_machine")

_ALLOWED_TRANSITIONS: dict[AssistantState, frozenset[AssistantState]] = {
    AssistantState.SLEEPING: frozenset(
        {AssistantState.WAKING, AssistantState.OFFLINE_MODE, AssistantState.ERROR}
    ),
    AssistantState.WAKING: frozenset(
        {
            AssistantState.LISTENING,
            AssistantState.WARM_STANDBY,
            AssistantState.SLEEPING,
            AssistantState.OFFLINE_MODE,
            AssistantState.ERROR,
        }
    ),
    AssistantState.LISTENING: frozenset(
        {
            AssistantState.THINKING_SPEAKING,
            AssistantState.WARM_STANDBY,
            AssistantState.SLEEPING,
            AssistantState.WAKING,
            AssistantState.OFFLINE_MODE,
            AssistantState.ERROR,
        }
    ),
    AssistantState.THINKING_SPEAKING: frozenset(
        {
            AssistantState.LISTENING,
            AssistantState.WARM_STANDBY,
            AssistantState.SLEEPING,
            AssistantState.OFFLINE_MODE,
            AssistantState.ERROR,
        }
    ),
    AssistantState.WARM_STANDBY: frozenset(
        {
            AssistantState.WAKING,
            AssistantState.LISTENING,
            AssistantState.SLEEPING,
            AssistantState.OFFLINE_MODE,
            AssistantState.ERROR,
        }
    ),
    AssistantState.OFFLINE_MODE: frozenset(
        {
            AssistantState.WAKING,
            AssistantState.LISTENING,
            AssistantState.SLEEPING,
            AssistantState.ERROR,
        }
    ),
    AssistantState.ERROR: frozenset({AssistantState.SLEEPING, AssistantState.WAKING}),
}


class InvalidStateTransitionError(ValueError):
    """Raised when an illegal AssistantState transition is attempted."""


class AssistantStateMachine:
    """Enforces legal JARVIS lifecycle transitions and emits EventBus updates."""

    def __init__(
        self,
        initial_state: AssistantState = AssistantState.SLEEPING,
        event_bus: EventBus | None = None,
    ) -> None:
        self._state = initial_state
        self._event_bus = event_bus
        self._lock = asyncio.Lock()

    @property
    def state(self) -> AssistantState:
        """Current assistant lifecycle state."""
        return self._state

    @property
    def is_awake(self) -> bool:
        """Return True when assistant is active or in warm standby (not sleeping/error)."""
        return self._state in {
            AssistantState.WAKING,
            AssistantState.LISTENING,
            AssistantState.THINKING_SPEAKING,
            AssistantState.WARM_STANDBY,
        }

    async def transition(self, target: AssistantState, reason: str = "") -> bool:
        """Transition atomically to target state; returns False if already in target."""
        async with self._lock:
            if self._state == target:
                return False
            allowed = _ALLOWED_TRANSITIONS.get(self._state, frozenset())
            if target not in allowed:
                raise InvalidStateTransitionError(
                    f"Cannot transition from {self._state.value} to {target.value}"
                )
            previous = self._state
            self._state = target

        logger.info(
            "assistant_state_changed",
            previous=previous.value,
            current=target.value,
            reason=reason,
        )
        if self._event_bus is not None:
            await self._event_bus.publish(
                AssistantStateChangedEvent(
                    previous=previous,
                    current=target,
                    reason=reason,
                    source="core.state_machine",
                )
            )
        return True
