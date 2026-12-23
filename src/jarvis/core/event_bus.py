"""Thread-safe async publish-subscribe EventBus with per-handler error isolation."""

from __future__ import annotations

import asyncio
import inspect
import threading
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from jarvis.config.logging_setup import get_logger
from jarvis.core.events import BaseEvent

E = TypeVar("E", bound=BaseEvent)
EventHandler = Callable[[Any], Awaitable[None] | None]

logger = get_logger("jarvis.core.event_bus")


class Subscription:
    """Handle returned when subscribing to an EventBus; call unsubscribe() to detach."""

    def __init__(self, unsubscribe_fn: Callable[[], None]) -> None:
        self._unsubscribe_fn = unsubscribe_fn
        self._active = True

    @property
    def active(self) -> bool:
        """Return True while this subscription remains registered."""
        return self._active

    def unsubscribe(self) -> None:
        """Idempotently remove this handler from the EventBus."""
        if self._active:
            self._active = False
            self._unsubscribe_fn()


class EventBus:
    """Async pub-sub hub decoupling audio, brain, memory, tools, and GUI."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[type[BaseEvent], list[EventHandler]] = defaultdict(list)
        self._wildcard_subscribers: list[EventHandler] = []
        self._pending_tasks: set[asyncio.Task[None]] = set()

    def subscribe(
        self, event_type: type[E], handler: Callable[[E], Awaitable[None] | None]
    ) -> Subscription:
        """Register a sync or async handler for a specific event class."""
        with self._lock:
            self._subscribers[event_type].append(handler)

        def _remove() -> None:
            with self._lock:
                handlers = self._subscribers.get(event_type)
                if handlers and handler in handlers:
                    handlers.remove(handler)

        return Subscription(_remove)

    def subscribe_all(self, handler: EventHandler) -> Subscription:
        """Register a wildcard handler invoked for every published event."""
        with self._lock:
            self._wildcard_subscribers.append(handler)

        def _remove() -> None:
            with self._lock:
                if handler in self._wildcard_subscribers:
                    self._wildcard_subscribers.remove(handler)

        return Subscription(_remove)

    def handler_count(self, event_type: type[BaseEvent] | None = None) -> int:
        """Return count of registered handlers (for a specific type or wildcard if None)."""
        with self._lock:
            if event_type is None:
                return len(self._wildcard_subscribers)
            return len(self._subscribers.get(event_type, ()))

    async def publish(self, event: BaseEvent) -> None:
        """Dispatch an event to matching subscribers in registration order."""
        with self._lock:
            typed_handlers = list(self._subscribers.get(type(event), ()))
            wildcard_handlers = list(self._wildcard_subscribers)

        for handler in (*typed_handlers, *wildcard_handlers):
            try:
                outcome = handler(event)
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception:
                logger.exception(
                    "event_handler_failed",
                    event_type=type(event).__name__,
                    event_id=event.event_id,
                    handler=getattr(handler, "__qualname__", repr(handler)),
                )

    def publish_threadsafe(
        self,
        event: BaseEvent,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        """Schedule event publication onto a target asyncio loop from another thread."""
        if loop.is_closed():
            logger.warning("event_dropped_loop_closed", event_type=type(event).__name__)
            return

        def _schedule() -> None:
            task = loop.create_task(self.publish(event))
            self._pending_tasks.add(task)
            task.add_done_callback(self._pending_tasks.discard)

        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None

        if running is loop:
            _schedule()
        else:
            loop.call_soon_threadsafe(_schedule)

    async def drain(self) -> None:
        """Await any background tasks scheduled via publish_threadsafe."""
        while self._pending_tasks:
            tasks = list(self._pending_tasks)
            await asyncio.gather(*tasks, return_exceptions=True)

    def clear(self) -> None:
        """Remove all registered handlers (useful in tests and shutdown)."""
        with self._lock:
            self._subscribers.clear()
            self._wildcard_subscribers.clear()
