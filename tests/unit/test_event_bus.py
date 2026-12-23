"""Unit tests for the async EventBus and typed events."""

from __future__ import annotations

import asyncio
import threading

from jarvis.core import (
    AssistantState,
    AssistantStateChangedEvent,
    EventBus,
    SystemStartedEvent,
    TranscriptEvent,
)


async def test_typed_and_wildcard_subscriptions() -> None:
    bus = EventBus()
    transcripts: list[str] = []
    all_events: list[str] = []

    async def on_transcript(event: TranscriptEvent) -> None:
        transcripts.append(event.text)

    def on_any(event: object) -> None:
        all_events.append(type(event).__name__)

    sub_t = bus.subscribe(TranscriptEvent, on_transcript)
    sub_all = bus.subscribe_all(on_any)

    await bus.publish(TranscriptEvent(speaker="user", text="Vanakkam Jarvis", language="tanglish"))
    await bus.publish(
        AssistantStateChangedEvent(
            previous=AssistantState.SLEEPING,
            current=AssistantState.LISTENING,
            reason="wake_word",
        )
    )

    assert transcripts == ["Vanakkam Jarvis"]
    assert all_events == ["TranscriptEvent", "AssistantStateChangedEvent"]

    sub_t.unsubscribe()
    sub_t.unsubscribe()  # idempotent
    sub_all.unsubscribe()
    assert bus.handler_count(TranscriptEvent) == 0
    assert bus.handler_count(None) == 0


async def test_handler_exception_does_not_block_other_subscribers() -> None:
    bus = EventBus()
    delivered: list[str] = []

    async def failing_handler(_event: SystemStartedEvent) -> None:
        raise RuntimeError("boom")

    async def healthy_handler(event: SystemStartedEvent) -> None:
        delivered.append(event.version)

    bus.subscribe(SystemStartedEvent, failing_handler)
    bus.subscribe(SystemStartedEvent, healthy_handler)

    await bus.publish(SystemStartedEvent(version="0.1.0"))
    assert delivered == ["0.1.0"]


async def test_publish_threadsafe_from_worker_thread() -> None:
    bus = EventBus()
    loop = asyncio.get_running_loop()
    received: list[str] = []

    def on_transcript(event: TranscriptEvent) -> None:
        received.append(event.text)

    bus.subscribe(TranscriptEvent, on_transcript)

    def worker() -> None:
        bus.publish_threadsafe(TranscriptEvent(speaker="user", text="From audio thread"), loop)

    t = threading.Thread(target=worker)
    t.start()
    t.join()

    await asyncio.sleep(0.02)
    await bus.drain()
    assert received == ["From audio thread"]
