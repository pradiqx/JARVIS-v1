"""Integration tests for multi-session restart memory recall, consolidation, and incognito."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
    _StubVAD,
    _StubWake,
)
from tests.unit.test_memory import _BilingualFakeEmbedder

from jarvis.brain.base import ToolCallPayload
from jarvis.brain.consolidation import ConsolidationPayload, ExtractedFact
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import AssistantState, EventBus, TranscriptEvent
from jarvis.memory import MemoryManager


class _StubConsolidator:
    def __init__(self, payload: ConsolidationPayload | None) -> None:
        self.payload = payload
        self.calls: list[str] = []

    async def extract(self, transcript: str) -> tuple[ConsolidationPayload | None, str]:
        self.calls.append(transcript)
        return self.payload, "stub"


async def test_multi_session_restart_consolidation_and_incognito_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    embedder = _BilingualFakeEmbedder()

    # --- Session 1: conversation + remember_fact tool + sleep consolidation ---
    bus1 = EventBus()
    consolidator1 = _StubConsolidator(
        ConsolidationPayload(
            episode_summary="User shared they live in Chennai and code in Python.",
            topics=["chennai", "python"],
            facts=[
                ExtractedFact(
                    category="personal",
                    key="home_city",
                    value="Chennai",
                    confidence=0.92,
                ),
                ExtractedFact(
                    category="general",
                    key="low_conf_guess",
                    value="Ignore me",
                    confidence=0.3,
                ),
            ],
        )
    )
    mem1 = MemoryManager(
        settings,
        event_bus=bus1,
        embedder=embedder,
        consolidator=consolidator1,  # type: ignore[arg-type]
    )
    engine1 = _LifecycleEngine()
    mgr1 = SessionManager(
        settings=settings,
        event_bus=bus1,
        engine=engine1,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        memory_manager=mem1,
        text_only=True,
    )
    await mgr1.start(start_sleeping=False)

    # Explicit remember_fact tool call
    assert engine1.tool_cb is not None
    await engine1.tool_cb(
        [
            ToolCallPayload(
                call_id="m1",
                name="remember_fact",
                args={"key": "favorite_drink", "value": "Filter Coffee", "category": "preference"},
            )
        ]
    )
    assert engine1.sent_tool_responses_list[-1][0].response["success"] is True

    # Simulate live turns then sleep -> triggers consolidation
    await bus1.publish(TranscriptEvent(speaker="user", text="Vanakkam, I stay in Chennai."))
    await bus1.publish(TranscriptEvent(speaker="jarvis", text="Vanakkam Sir, noted!"))
    await mgr1.go_to_sleep(reason="user_sleep")
    assert mgr1.state == AssistantState.SLEEPING
    assert len(consolidator1.calls) == 1
    await mgr1.stop()

    # --- Session 2 (Fresh restart on same DB): context auto-injected + recall_memory ---
    bus2 = EventBus()
    consolidator2 = _StubConsolidator(None)
    mem2 = MemoryManager(
        settings,
        event_bus=bus2,
        embedder=embedder,
        consolidator=consolidator2,  # type: ignore[arg-type]
    )
    engine2 = _LifecycleEngine()
    mgr2 = SessionManager(
        settings=settings,
        event_bus=bus2,
        engine=engine2,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        memory_manager=mem2,
        text_only=True,
    )
    await mgr2.start(start_sleeping=False)

    injected_instruction = engine2.connect_calls[0]["system_instruction"]
    assert "Chennai" in injected_instruction
    assert "Filter Coffee" in injected_instruction
    assert "low_conf_guess" not in injected_instruction

    # Cross-lingual Tamil recall query ("காபி") recalls Filter Coffee!
    assert engine2.tool_cb is not None
    await engine2.tool_cb(
        [ToolCallPayload(call_id="m2", name="recall_memory", args={"query": "காபி"})]
    )
    recall_resp = engine2.sent_tool_responses_list[-1][0].response
    assert recall_resp["success"] is True
    assert any("Filter Coffee" in m["text"] for m in recall_resp["matches"])

    # Enable Incognito -> subsequent turns & facts are NOT saved on sleep
    await engine2.tool_cb(
        [ToolCallPayload(call_id="m3", name="set_incognito_mode", args={"enabled": True})]
    )
    assert mem2.incognito is True
    await bus2.publish(TranscriptEvent(speaker="user", text="Incognito turn alpha"))
    await bus2.publish(TranscriptEvent(speaker="jarvis", text="Incognito reply beta"))
    await mgr2.go_to_sleep(reason="incog_sleep")
    await mgr2.stop()

    assert len(consolidator2.calls) == 0
    assert await mem2.recall("Incognito turn alpha", limit=5) == []
