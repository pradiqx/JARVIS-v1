"""Async soak & system hardening tests verifying zero task leaks and clean SQLite release."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tests.integration.test_offline_failover import _StubOfflineEngine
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
from jarvis.core import AssistantState, EventBus
from jarvis.mcp_client import MCPClientManager, MCPServerConfig


async def test_soak_lifecycle_transitions_tools_memory_plugins_mcp_and_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.plugins.plugins_dir = str((PROJECT_ROOT / "plugins").resolve())

    @asynccontextmanager
    async def _fake_mcp_factory(_cfg: MCPServerConfig, _settings: Any):
        class _Sess:
            async def initialize(self) -> None:
                return None

            async def list_tools(self, *, params: Any = None) -> Any:
                return SimpleNamespace(
                    tools=[
                        SimpleNamespace(
                            name="ping",
                            description="Soak ping",
                            input_schema={"type": "object", "properties": {}},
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
                return SimpleNamespace(
                    is_error=False,
                    structured_content=None,
                    content=[SimpleNamespace(text="pong")],
                )

        yield _Sess()

    baseline_tasks = {t for t in asyncio.all_tasks() if not t.done()}
    bus = EventBus()
    cloud = _LifecycleEngine()
    offline = _StubOfflineEngine()
    capture = _ControllableCapture()
    playback = _FakePlayback()

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=cloud,
        offline_engine=offline,
        capture=capture,  # type: ignore[arg-type]
        playback=playback,  # type: ignore[arg-type]
        vad=_StubVAD(tmp_path),
        wake_detector=_StubWake(tmp_path),
        watchdog_interval_s=0.05,
    )
    mgr._mcp_manager = MCPClientManager(
        settings=settings,
        registry=mgr.tool_registry,
        event_bus=bus,
        session_factory=_fake_mcp_factory,  # type: ignore[arg-type]
        on_tools_changed=mgr.refresh_tools,
    )

    await mgr.start(start_sleeping=False)
    try:
        # Exercise plugin & MCP hot-reload + Tier-1 tool execution
        await mgr.plugin_manager.enable_plugin("example_hello")
        await mgr.plugin_manager.set_tier_override("example_hello", "safe")
        await mgr.mcp_manager.add_or_update_server(
            MCPServerConfig(
                id="soak",
                transport="stdio",
                command="python",
                risk_tier="safe",
                enabled=True,
            )
        )
        assert mgr.tool_registry.get("hello_plugin_greet") is not None
        assert mgr.tool_registry.get("mcp_soak_ping") is not None

        # 50+ rapid lifecycle transitions across LISTENING / WARM_STANDBY / OFFLINE / SLEEPING
        for cycle in range(14):
            await mgr.enter_warm_standby(reason=f"soak_standby_{cycle}")
            assert mgr.state == AssistantState.WARM_STANDBY

            await mgr.resume_from_standby(replay_preroll=False)
            assert mgr.state == AssistantState.LISTENING

            await mgr.enter_offline_mode(reason=f"soak_offline_{cycle}", pinned=True)
            assert mgr.state == AssistantState.OFFLINE_MODE

            await mgr.switch_to_online_mode(reason=f"soak_online_{cycle}")
            assert mgr.state == AssistantState.LISTENING

            await mgr.go_to_sleep(reason=f"soak_sleep_{cycle}")
            assert mgr.state == AssistantState.SLEEPING

            mgr._offline_pinned = False
            await mgr.wake_up(reason=f"soak_wake_{cycle}", chime=False)
            assert mgr.state == AssistantState.LISTENING

            if cycle % 4 == 0:
                await capture.queue.put(b"\x01\x02" * 320)
                await mgr.stop_speaking()
                res = await mgr.tool_executor.execute_batch(
                    [
                        ToolCallPayload(call_id=f"c_{cycle}", name="get_current_time", args={}),
                        ToolCallPayload(call_id=f"m_{cycle}", name="mcp_soak_ping", args={}),
                    ]
                )
                assert all(item.response["success"] is True for item in res)
                await mgr.memory_manager.remember_fact(
                    key=f"soak_key_{cycle}", value="ok", category="general"
                )
    finally:
        await capture.queue.put(b"__STOP__")
        await mgr.stop()

    await asyncio.sleep(0.05)
    remaining_tasks = {t for t in asyncio.all_tasks() if not t.done()} - baseline_tasks
    assert remaining_tasks == set(), f"Leaked background tasks: {remaining_tasks}"

    # Verify Windows SQLite handles are cleanly closed so DB file can be removed
    await asyncio.to_thread(_verify_sqlite_files_unlinked, settings.db_path)


def _verify_sqlite_files_unlinked(db_path: Path) -> None:
    """Confirm SQLite handles are closed on Windows by unlinking DB and sidecars."""
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{db_path}{suffix}")
        if candidate.exists():
            candidate.unlink()
    assert not db_path.exists()
