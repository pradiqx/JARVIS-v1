"""Integration tests for Inch 14 dynamic MCP server hot-reload inside SessionManager."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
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
from jarvis.config.settings import load_settings
from jarvis.core import ConfirmationRequiredEvent, EventBus
from jarvis.mcp_client import MCPClientManager, MCPServerConfig


class _MCPRecordingEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.context_updates: list[dict[str, Any]] = []

    async def update_context(
        self, system_instruction: str | None = None, tools: list[Any] | None = None
    ) -> None:
        self.context_updates.append({"system_instruction": system_instruction, "tools": tools})


def _tool_names_in_bundle(tools_bundle: list[object]) -> set[str]:
    names: set[str] = set()
    for tool_obj in tools_bundle:
        for decl in getattr(tool_obj, "function_declarations", None) or []:
            if getattr(decl, "name", None):
                names.add(str(decl.name))
    return names


class _FakeRemoteMCPSession:
    def __init__(self) -> None:
        self.closed = False
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def initialize(self) -> None:
        return None

    async def list_tools(self, *, params: Any = None) -> Any:
        return SimpleNamespace(
            tools=[
                SimpleNamespace(
                    name="get_note",
                    description="Fetch a note via MCP.",
                    input_schema={
                        "type": "object",
                        "properties": {"slug": {"type": "string"}},
                        "required": ["slug"],
                    },
                )
            ],
            next_cursor=None,
        )

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        read_timeout_seconds: float | None = None,
    ) -> Any:
        self.calls.append((name, dict(arguments or {})))
        return SimpleNamespace(
            is_error=False,
            structured_content=None,
            content=[SimpleNamespace(text=f"MCP note content for {(arguments or {}).get('slug')}")],
        )


async def test_session_manager_hot_reloads_mcp_enforces_tier_and_persists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.safety_preset = "balanced"

    sessions_created: list[_FakeRemoteMCPSession] = []

    @asynccontextmanager
    async def _fake_mcp_factory(_cfg: MCPServerConfig, _settings: Any):
        sess = _FakeRemoteMCPSession()
        sessions_created.append(sess)
        try:
            yield sess
        finally:
            sess.closed = True

    bus = EventBus()
    engine = _MCPRecordingEngine()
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
    # Inject deterministic session_factory into SessionManager's MCPClientManager
    mgr._mcp_manager = MCPClientManager(
        settings=settings,
        registry=mgr.tool_registry,
        event_bus=bus,
        session_factory=_fake_mcp_factory,  # type: ignore[arg-type]
        on_tools_changed=mgr.refresh_tools,
    )

    await mgr.start(start_sleeping=False)
    try:
        assert "mcp_notes_get_note" not in _tool_names_in_bundle(engine.connect_calls[0]["tools"])

        # Add & enable MCP server mid-session -> update_context pushes mcp_notes_get_note live
        await mgr.mcp_manager.add_or_update_server(
            MCPServerConfig(
                id="notes",
                name="Notes MCP",
                transport="stdio",
                command="python",
                args=["notes_server.py"],
                enabled=True,
            )
        )
        assert len(engine.context_updates) == 1
        assert "mcp_notes_get_note" in _tool_names_in_bundle(engine.context_updates[0]["tools"])

        # Default risk_tier is Tier-2 confirm -> prompts for confirmation and logs to audit_log
        prompts: list[ConfirmationRequiredEvent] = []
        bus.subscribe(ConfirmationRequiredEvent, lambda e: prompts.append(e))

        exec_task = asyncio.create_task(
            mgr.tool_executor.execute_batch(
                [ToolCallPayload(call_id="m1", name="mcp_notes_get_note", args={"slug": "tamil"})]
            )
        )
        await asyncio.sleep(0.03)
        assert len(prompts) == 1
        assert prompts[0].risk_tier == "confirm"
        await mgr.confirmation_broker.resolve(approved=True, channel="gui")
        res1 = await exec_task
        assert res1[0].response["success"] is True
        assert "MCP note content for tamil" in res1[0].response["text"]

        # Trust server as 'safe' -> auto-runs without confirmation prompt
        await mgr.mcp_manager.set_server_tier("notes", "safe")
        res2 = await mgr.tool_executor.execute_batch(
            [ToolCallPayload(call_id="m2", name="mcp_notes_get_note", args={"slug": "fast"})]
        )
        assert res2[0].response["success"] is True
        assert len(prompts) == 1
        assert any(
            row.tool_name == "mcp_notes_get_note" and row.decision == "allowed"
            for row in mgr.audit_logger.recent(limit=10)
        )
    finally:
        await mgr.stop()
    assert sessions_created[0].closed is True

    # Session 2: startup_connect() restores enabled MCP server & 'safe' tier automatically
    bus2 = EventBus()
    engine2 = _MCPRecordingEngine()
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
    mgr2._mcp_manager = MCPClientManager(
        settings=settings,
        registry=mgr2.tool_registry,
        event_bus=bus2,
        session_factory=_fake_mcp_factory,  # type: ignore[arg-type]
        on_tools_changed=mgr2.refresh_tools,
    )
    await mgr2.start(start_sleeping=False)
    try:
        assert "mcp_notes_get_note" in _tool_names_in_bundle(engine2.connect_calls[0]["tools"])
        assert mgr2.tool_registry.get("mcp_notes_get_note").risk_tier.value == "safe"  # type: ignore[union-attr]
        await mgr2.mcp_manager.disable_server("notes")
        assert "mcp_notes_get_note" not in _tool_names_in_bundle(
            engine2.context_updates[-1]["tools"]
        )
    finally:
        await mgr2.stop()
    assert sessions_created[1].closed is True
