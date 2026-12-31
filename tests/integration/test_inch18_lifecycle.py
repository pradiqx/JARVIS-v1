"""Integration tests for Inch 18 SessionManager, Connectors hot-reload, Browser & Policy gating."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.config.settings import load_settings
from jarvis.connectors import CustomConnectorConfig, RestActionSpec, RestParamSpec
from jarvis.core import ConnectorsUpdatedEvent, EventBus


class _TrackingEngine(_LifecycleEngine):
    def __init__(self) -> None:
        super().__init__()
        self.context_updates: list[Any] = []

    async def update_context(
        self,
        *,
        system_instruction: str | None = None,
        tools: list[Any] | None = None,
    ) -> None:
        self.context_updates.append((system_instruction, tools))


class _DummyBrowserBackend:
    async def list_tabs(self) -> list[dict[str, Any]]:
        return [
            {
                "target_id": "t1",
                "title": "Local App",
                "url": "http://127.0.0.1:8000",
                "active": True,
            }
        ]

    async def new_tab(self, url: str = "about:blank") -> dict[str, Any]:
        return {"target_id": "t2", "title": "New", "url": url, "active": True}

    async def switch_tab(self, target_id: str) -> dict[str, Any]:
        return {"target_id": target_id, "active": True}

    async def close_tab(self, target_id: str) -> dict[str, Any]:
        return {"closed_target_id": target_id}

    async def navigate(
        self, url: str, *, target_id: str | None = None, wait_until: str = "load"
    ) -> dict[str, Any]:
        return {
            "target_id": target_id or "t1",
            "url": url,
            "title": "Loaded",
            "ready_state": "complete",
        }

    async def inspect_dom(
        self,
        *,
        target_id: str | None = None,
        max_nodes: int = 50,
        selector: str | None = None,
        include_text: bool = True,
    ) -> dict[str, Any]:
        return {
            "target_id": target_id or "t1",
            "url": "https://example.com",
            "title": "Demo",
            "visible_text": "Ready",
            "controls": [],
            "controls_count": 0,
        }

    async def act(self, **kwargs: Any) -> dict[str, Any]:
        return {"target_id": "t1", **kwargs}

    async def close(self) -> None:
        return None

    def status(self) -> dict[str, Any]:
        return {"enabled": True, "cdp_port": 9222}


@pytest.mark.asyncio
async def test_session_manager_hot_reloads_connectors_and_gates_browser_and_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.safety_preset = "balanced"
    bus = EventBus()
    engine = _TrackingEngine()
    vad = SileroVADDetector(cache_dir=settings.cache_path)
    wake = WakeWordDetector(cache_dir=settings.cache_path)
    updates: list[ConnectorsUpdatedEvent] = []
    bus.subscribe(ConnectorsUpdatedEvent, lambda e: updates.append(e))

    mgr = SessionManager(
        settings=settings,
        event_bus=bus,
        engine=engine,
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=vad,
        wake_detector=wake,
        text_only=True,
    )

    await mgr.start(start_sleeping=False)
    try:
        assert mgr.tool_registry.get("browser_tabs") is not None
        assert mgr.tool_registry.get("browser_navigate") is not None
        assert mgr.tool_registry.get("browser_inspect_dom") is not None
        assert mgr.tool_registry.get("browser_act") is not None

        # Pre-seed a Custom REST API mid-session -> refreshes Gemini context declarations live!
        initial_ctx_updates = len(engine.context_updates)
        cfg = CustomConnectorConfig(
            id="weather_ext",
            name="External REST",
            base_url="http://127.0.0.1:9999",
            allow_local=True,
            actions=[
                RestActionSpec(
                    id="read_metric",
                    method="GET",
                    path="/metrics/{name}",
                    params=[
                        RestParamSpec(
                            name="name", location="path", param_type="string", required=True
                        )
                    ],
                ),
                RestActionSpec(
                    id="push_metric",
                    method="POST",
                    path="/metrics",
                    params=[
                        RestParamSpec(
                            name="value", location="body", param_type="integer", required=True
                        )
                    ],
                ),
            ],
        )
        await mgr.connector_manager.add_or_update_custom_connector(cfg)
        assert mgr.tool_registry.get("conn_weather_ext_read_metric") is not None
        assert mgr.tool_registry.get("conn_weather_ext_push_metric") is not None
        assert len(engine.context_updates) > initial_ctx_updates

        # Offline tool catalog also automatically includes connected `conn_*` tools!
        offline_names = [t["function"]["name"] for t in mgr.current_offline_tools()]
        assert "conn_weather_ext_read_metric" in offline_names
        assert "browser_tabs" in offline_names

        # Inch 16 PC control ranking override works cleanly on conn_* tools!
        await mgr.set_tool_risk_tier("conn_weather_ext_push_metric", "restricted")
        assert (
            mgr.policy_engine.get_tool_tier_override("conn_weather_ext_push_metric") == "restricted"
        )

        # Tier-2 CONFIRM browser navigation is denied cleanly when ConfirmationBroker rejects it
        from jarvis.brain.base import ToolCallPayload

        async def _auto_deny() -> None:
            for _ in range(40):
                if mgr.confirmation_broker.has_pending:
                    await mgr.confirmation_broker.resolve(approved=False, channel="cli")
                    return
                await asyncio.sleep(0.02)

        deny_task = asyncio.create_task(_auto_deny())
        responses = await mgr.tool_executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="c1",
                    name="browser_navigate",
                    args={"url": "https://example.com"},
                )
            ]
        )
        await deny_task
        assert responses[0].response.get("ok") is not True
        assert responses[0].response.get("success") is not True

        # Remove custom connector -> disappears from live registry & offline catalog cleanly
        removed = await mgr.connector_manager.remove_custom_connector("weather_ext")
        assert removed is True
        assert mgr.tool_registry.get("conn_weather_ext_read_metric") is None
        assert any(u.operation == "add" for u in updates)
        assert any(u.operation == "remove" for u in updates)
    finally:
        await mgr.stop()
