"""Integration tests for Inch 13 plugin hot-reload inside SessionManager."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
    _StubVAD,
    _StubWake,
)

from jarvis.brain.base import ToolCallPayload
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import PROJECT_ROOT, load_settings
from jarvis.core import ConfirmationRequiredEvent, EventBus


class _PluginRecordingEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.context_updates: list[dict[str, Any]] = []

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        self.context_updates.append({"system_instruction": system_instruction, "tools": tools})


def _tool_names_in_gemini_bundle(tools_bundle: list[object]) -> set[str]:
    names: set[str] = set()
    for tool_obj in tools_bundle:
        decls = getattr(tool_obj, "function_declarations", None) or []
        for decl in decls:
            if getattr(decl, "name", None):
                names.add(str(decl.name))
    return names


async def test_session_manager_hot_reloads_plugins_enforces_tier_and_persists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.plugins.plugins_dir = str((PROJECT_ROOT / "plugins").resolve())

    bus = EventBus()
    engine = _PluginRecordingEngine()
    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,  # type: ignore[arg-type]
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )
    await mgr.start(start_sleeping=False)
    try:
        # Initially disabled -> absent from live session declarations
        assert "hello_plugin_greet" not in _tool_names_in_gemini_bundle(
            engine.connect_calls[0]["tools"]
        )

        # Enable live while session is connected -> update_context pushes updated declarations
        await mgr.plugin_manager.enable_plugin("example_hello")
        assert len(engine.context_updates) == 1
        updated_tools = engine.context_updates[0]["tools"]
        assert "hello_plugin_greet" in _tool_names_in_gemini_bundle(updated_tools)

        # Calling plugin tool with default Tier-2 ceiling triggers ConfirmationRequiredEvent
        confirm_prompts: list[ConfirmationRequiredEvent] = []
        bus.subscribe(ConfirmationRequiredEvent, lambda e: confirm_prompts.append(e))

        exec_task = asyncio.create_task(
            mgr.tool_executor.execute_batch(
                [
                    ToolCallPayload(
                        call_id="p1",
                        name="hello_plugin_greet",
                        args={"name": "Sir", "style": "tanglish"},
                    )
                ]
            )
        )
        await asyncio.sleep(0.03)
        assert len(confirm_prompts) == 1
        assert confirm_prompts[0].risk_tier == "confirm"
        await mgr.confirmation_broker.resolve(approved=True, channel="gui")
        res1 = await exec_task
        assert res1[0].response["success"] is True
        assert "Vanakkam Sir!" in res1[0].response["greeting"]

        # Grant explicit 'safe' trust override -> runs automatically without confirmation
        await mgr.plugin_manager.set_tier_override("example_hello", "safe")
        res2 = await mgr.tool_executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="p2",
                    name="hello_plugin_greet",
                    args={"name": "Sir", "style": "english"},
                )
            ]
        )
        assert res2[0].response["success"] is True
        assert len(confirm_prompts) == 1  # No new confirmation prompt!
        assert any(
            row.tool_name == "hello_plugin_greet" and row.decision == "allowed"
            for row in mgr.audit_logger.recent(limit=10)
        )
    finally:
        await mgr.stop()

    # Session 2: startup_load() restores enabled plugin & 'safe' trust override automatically
    bus2 = EventBus()
    engine2 = _PluginRecordingEngine()
    mgr2 = SessionManager(
        settings=settings,
        event_bus=bus2,
        engine=engine2,  # type: ignore[arg-type]
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        text_only=True,
    )
    await mgr2.start(start_sleeping=False)
    try:
        assert "hello_plugin_greet" in _tool_names_in_gemini_bundle(
            engine2.connect_calls[0]["tools"]
        )
        assert mgr2.tool_registry.get("hello_plugin_greet").risk_tier.value == "safe"  # type: ignore[union-attr]

        # Test reconnect fallback if update_context fails during disable_plugin
        async def _broken_update(*_a: object, **_kw: object) -> None:
            raise RuntimeError("context_update unsupported")

        engine2.update_context = _broken_update  # type: ignore[method-assign]
        await mgr2.plugin_manager.disable_plugin("example_hello")
        assert len(engine2.connect_calls) == 2
        assert "hello_plugin_greet" not in _tool_names_in_gemini_bundle(
            engine2.connect_calls[1]["tools"]
        )
    finally:
        await mgr2.stop()
