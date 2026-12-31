"""Integration tests for Tier-3 Screen Vision opt-in, streaming, and sleep auto-reset."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
    _StubVAD,
    _StubWake,
)
from tests.unit.test_screen_vision import _FakeCaptureBackend

from jarvis.brain.base import ToolCallPayload
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.core import AssistantState, EventBus, ScreenVisionStatusEvent
from jarvis.core.live_cli import LiveVoiceCLI


async def test_screen_vision_opt_in_streaming_and_sleep_auto_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.safety_preset = "balanced"
    settings.vision.max_fps = 2.0  # fast polling in test

    bus = EventBus()
    vision_events: list[ScreenVisionStatusEvent] = []
    bus.subscribe(ScreenVisionStatusEvent, vision_events.append)

    backend = _FakeCaptureBackend()
    engine = _LifecycleEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        screen_capture_backend=backend,
        text_only=True,
    )
    await mgr.start(start_sleeping=False)

    assert mgr.policy_engine.is_opted_in("screen_vision") is False
    assert engine.tool_cb is not None

    # 1. Calling look_at_screen while opted out -> denied by policy!
    await engine.tool_cb([ToolCallPayload(call_id="v1", name="look_at_screen", args={})])
    deny_resp = engine.sent_tool_responses_list[-1][0].response
    assert deny_resp.get("blocked_by_policy") is True
    assert "opt-in required" in deny_resp.get("error", "").lower()
    assert len(engine.sent_video_frames) == 0

    # 2. Requesting set_screen_vision(enabled=True) and denying -> remains OFF
    task_deny = asyncio.create_task(
        engine.tool_cb(
            [
                ToolCallPayload(
                    call_id="v2",
                    name="set_screen_vision",
                    args={"enabled": True, "target": "primary", "streaming": True},
                )
            ]
        )
    )
    await asyncio.sleep(0.05)
    assert mgr.confirmation_broker.has_pending is True
    await mgr.confirmation_broker.resolve(approved=False, channel="cli")
    await task_deny
    assert engine.sent_tool_responses_list[-1][0].response["approved"] is False
    assert mgr.policy_engine.is_opted_in("screen_vision") is False

    # 3. Approving set_screen_vision(enabled=True) -> Tier 3 requires 2x confirmation + warning!
    task_approve = asyncio.create_task(
        engine.tool_cb(
            [
                ToolCallPayload(
                    call_id="v3",
                    name="set_screen_vision",
                    args={"enabled": True, "target": "primary", "streaming": True},
                )
            ]
        )
    )
    await asyncio.sleep(0.05)
    assert mgr.confirmation_broker.has_pending is True
    await mgr.confirmation_broker.resolve(approved=True, channel="cli")
    await asyncio.sleep(0.05)
    assert mgr.confirmation_broker.has_pending is True
    await mgr.confirmation_broker.resolve(approved=True, channel="cli")
    await task_approve
    ok_resp = engine.sent_tool_responses_list[-1][0].response
    assert ok_resp["success"] is True
    assert ok_resp["initial_frame_sent"] is True
    assert mgr.policy_engine.is_opted_in("screen_vision") is True
    assert len(engine.sent_video_frames) == 1

    # Background loop runs while unchanged -> skips static frames (no extra sends)
    await asyncio.sleep(0.65)
    assert len(engine.sent_video_frames) == 1
    assert mgr.vision_controller.stats["frames_skipped_static"] >= 1

    # Change screen content -> background loop picks up new frame automatically!
    backend.color = (240, 120, 60)
    await asyncio.sleep(0.65)
    assert len(engine.sent_video_frames) == 2

    # Explicit look_at_screen now runs immediately without prompt!
    await engine.tool_cb(
        [
            ToolCallPayload(
                call_id="v4",
                name="look_at_screen",
                args={"target": "active_window", "focus_hint": "Check VS Code error"},
            )
        ]
    )
    assert engine.sent_tool_responses_list[-1][0].response["success"] is True
    assert len(engine.sent_video_frames) == 3

    # Going to sleep auto-disables Tier-3 screen vision!
    await mgr.go_to_sleep(reason="user_sleep")
    assert mgr.state == AssistantState.SLEEPING
    assert mgr.policy_engine.is_opted_in("screen_vision") is False
    assert mgr.vision_controller.enabled is False
    assert [e.enabled for e in vision_events] == [True, False]

    await mgr.stop()


async def test_live_cli_vision_snap_and_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False

    bus = EventBus()
    backend = _FakeCaptureBackend()
    engine = _LifecycleEngine()
    capture = _ControllableCapture()
    playback = _FakePlayback()
    printed: list[str] = []

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        screen_capture_backend=backend,
        text_only=True,
    )
    cli = LiveVoiceCLI(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        session_manager=mgr,
        text_only=True,
        enable_vision=False,
        printer=printed.append,
        enable_stdin=False,
    )

    run_task = asyncio.create_task(cli.run())
    await asyncio.sleep(0.05)

    await cli.handle_line("/vision snap primary")
    assert mgr.vision_controller.enabled is True
    assert mgr.vision_controller.streaming_active is False
    assert len(engine.sent_video_frames) == 1
    assert any("Snapshot sent" in line for line in printed)

    await cli.handle_line("/quit")
    await run_task
    assert mgr.vision_controller.enabled is False
