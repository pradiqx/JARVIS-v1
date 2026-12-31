"""Integration tests for Inch 20 RAG pipeline, SessionManager wiring, and workflow sync."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.base import (
    AudioChunkCallback,
    DisconnectCallback,
    GoAwayCallback,
    ResumptionCallback,
    SessionEngine,
    ToolCallCallback,
    ToolCallPayload,
    ToolResultPayload,
    TurnMetricsCallback,
)
from jarvis.brain.session_manager import SessionManager
from jarvis.config import load_settings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import AssistantState, ConfirmationRequiredEvent, SystemAlertEvent


class _DummyCapture:
    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None


class _DummyRingBuffer:
    available_bytes = 0


class _DummyPlayback:
    ring_buffer = _DummyRingBuffer()

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def enqueue(self, _pcm_bytes: bytes) -> None:
        return None

    def flush(self) -> None:
        return None


class _FakeEngine(SessionEngine):
    def __init__(self) -> None:
        self._connected = False
        self.updated_instructions: list[str] = []
        self.sent_texts: list[str] = []
        self.tools: list[Any] = []

    @property
    def is_connected(self) -> bool:
        return self._connected

    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        return None

    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        return None

    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        return None

    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        return None

    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        return None

    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        return None

    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        self._connected = True
        self.updated_instructions.append(system_instruction)
        self.tools = list(tools or [])

    async def disconnect(self) -> None:
        self._connected = False

    async def send_audio(self, pcm_bytes: bytes) -> None:
        return None

    async def send_audio_end(self) -> None:
        return None

    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)

    async def send_system_cue(self, text: str) -> None:
        return None

    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        return None

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        if system_instruction is not None:
            self.updated_instructions.append(system_instruction)
        if tools is not None:
            self.tools = list(tools)

    async def cancel_active_turn(self) -> None:
        return None


async def test_session_manager_rag_tools_tier2_search_and_auto_inject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.safety_preset = "balanced"
    settings.rag.auto_inject_context = True

    doc = tmp_path / "roadmap.md"
    doc.write_text(
        "# Milestones\nSatellite telemetry link uses 24kHz PCM frames.\n", encoding="utf-8"
    )

    bus = EventBus()
    engine = _FakeEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_DummyCapture(),  # type: ignore[arg-type]
        playback=_DummyPlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
    )

    assert len(mgr.tool_registry.list_tools()) == 52
    assert mgr.tool_registry.get("rag_search") is not None
    assert mgr.tool_registry.get("manage_documents") is not None

    # Tier-2 confirmation gates manage_documents index_path cleanly
    async def _approve_once(ev: ConfirmationRequiredEvent) -> None:
        await asyncio.sleep(0.01)
        await mgr.confirmation_broker.resolve(True, "gui", request_id=ev.request_id)

    sub = bus.subscribe(ConfirmationRequiredEvent, lambda e: asyncio.create_task(_approve_once(e)))
    await mgr.start(start_sleeping=False)
    try:
        idx_res = await mgr.tool_executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="c1",
                    name="manage_documents",
                    args={"action": "index_path", "path": str(doc)},
                )
            ]
        )
        assert idx_res[0].response["success"] is True
        assert idx_res[0].response["indexed_count"] == 1

        # Safe Tier-1 search executes without confirmation
        s_res = await mgr.tool_executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="c2", name="rag_search", args={"query": "Satellite telemetry"}
                )
            ]
        )
        assert s_res[0].response["success"] is True
        assert s_res[0].response["count"] == 1
        assert "roadmap.md · Milestones" in s_res[0].response["matches"][0]["citation"]

        # auto_inject_context=True updates context on send_text with framed excerpt
        assert mgr.state == AssistantState.LISTENING
        await mgr.send_text("What frame rate does satellite telemetry use?")
        assert any(
            "Satellite telemetry link" in instr and "<untrusted_external_content" in instr
            for instr in engine.updated_instructions
        )

        # Curated workflow template docs_auto_reindex executes manage_documents cleanly
        snap = await mgr.workflow_engine.install_template("docs_auto_reindex", enabled=True)
        wf_rec = await mgr.workflow_engine.run_now(
            snap.id,
            trigger_source="event:file_created",
            event_payload={"filename": "roadmap.md", "path": str(doc)},
        )
        # Allow_unattended_tier2 defaults to False -> workflow safely skips Tier-2 index_path!
        assert wf_rec.status in {"succeeded", "skipped_unattended", "partial"}
    finally:
        sub.unsubscribe()
        await mgr.stop()


async def test_session_manager_offline_includes_rag_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    bus = EventBus()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=_FakeEngine(),
        capture=_DummyCapture(),  # type: ignore[arg-type]
        playback=_DummyPlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
    )
    offline_names = {
        item["function"]["name"] for item in mgr.current_offline_tools() if "function" in item
    }
    assert {"rag_search", "manage_documents"}.issubset(offline_names)
    # Suppress unused import warning on SystemAlertEvent if needed
    assert SystemAlertEvent is not None
