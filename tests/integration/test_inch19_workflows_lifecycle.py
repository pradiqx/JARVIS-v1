"""Integration tests for Inch 19 SessionManager, WorkflowEngine, manage_workflows & voice cues."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import EventBus, WorkflowTriggeredEvent


@pytest.mark.asyncio
async def test_session_manager_workflows_tool_offline_catalog_and_announcements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.workflows.quiet_hours_start = "00:00"
    settings.workflows.quiet_hours_end = "00:00"

    bus = EventBus()
    engine = _LifecycleEngine()
    vad = SileroVADDetector(cache_dir=settings.cache_path)
    wake = WakeWordDetector(cache_dir=settings.cache_path)
    wf_events: list[WorkflowTriggeredEvent] = []
    bus.subscribe(WorkflowTriggeredEvent, lambda e: wf_events.append(e))

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=vad,
        wake_detector=wake,
        watchdog_interval_s=0.05,
        text_only=True,
    )

    await mgr.start(start_sleeping=False)
    try:
        # 1. `manage_workflows` registered as built-in core tool #49 & included in offline catalog
        wf_tool = mgr.tool_registry.get("manage_workflows")
        assert wf_tool is not None
        offline_names = [t["function"]["name"] for t in mgr.current_offline_tools()]
        assert "manage_workflows" in offline_names

        # 2. List templates via built-in tool (Tier 1 SAFE)
        tpl_res = await wf_tool.execute(wf_tool.args_schema(action="templates"))
        assert tpl_res.success is True and tpl_res.data["count"] == 11

        # 3. Create an interval/cron routine via `manage_workflows` & run immediately
        create_res = await wf_tool.execute(
            wf_tool.args_schema(
                action="create_cron",
                name="Check PC Health",
                cron_expr="0 9 * * 1-5",
                tool_name="get_system_status",
                notify_message="CPU is {steps.action.cpu_percent}%",
            )
        )
        assert create_res.success is True
        wid = create_res.data["workflow_id"]

        run_res = await wf_tool.execute(wf_tool.args_schema(action="run_now", workflow_id=wid))
        assert run_res.success is True and run_res.data["status"] == "succeeded"

        # 4. Run history persists in SQLite WAL `workflow_runs`
        hist_res = await wf_tool.execute(wf_tool.args_schema(action="history", workflow_id=wid))
        assert hist_res.success is True and hist_res.data["count"] >= 1

        # 5. Queued voice announcement flushes cleanly via watchdog when awake & idle
        # (Wait briefly for 50ms watchdog tick to invoke send_system_cue)
        import asyncio

        for _ in range(30):
            if any("Automated workflow update" in c for c in engine.sent_system_cues):
                break
            await asyncio.sleep(0.04)
        assert any("Automated workflow update" in c for c in engine.sent_system_cues)
        assert any(ev.workflow_id == wid for ev in wf_events)

        # 6. Voice-activated workflow fires via SessionManager._on_transcript,
        # while pending confirmation responses still take priority!
        from jarvis.core import TranscriptEvent

        v_res = await wf_tool.execute(
            wf_tool.args_schema(
                action="create_voice",
                name="Quick Status Voice",
                voice_phrases=["system check", "vela check"],
                tool_name="get_system_status",
                notify_message="OK",
            )
        )
        assert v_res.success is True
        vwid = v_res.data["workflow_id"]
        await bus.publish(
            TranscriptEvent(speaker="user", text="Please run system check", is_final=True)
        )
        for _ in range(30):
            if any(ev.workflow_id == vwid for ev in wf_events):
                break
            await asyncio.sleep(0.04)
        assert any(ev.workflow_id == vwid for ev in wf_events)
    finally:
        await mgr.stop()
