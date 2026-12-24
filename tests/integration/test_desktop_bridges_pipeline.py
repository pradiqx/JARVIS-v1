"""Integration tests for Inch 17 Desktop Bridges through ToolExecutor & custom rankings."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from tests.unit.test_desktop_bridges import (
    _StubExplorerBackend,
    _StubMediaBackend,
    _StubOfficeBackend,
)
from tests.unit.test_semantic_uia import _StubSemanticUIABackend

from jarvis.brain.base import ToolCallPayload
from jarvis.config.settings import load_settings
from jarvis.core import ConfirmationRequiredEvent, EventBus
from jarvis.security import AuditLogger, ConfirmationBroker, SecurityPolicyEngine
from jarvis.tools import ToolExecutor, ToolRegistry
from jarvis.tools.builtin import register_default_tools


async def test_desktop_bridges_tool_executor_custom_tiers_and_offline_schemas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()
    confirms: list[ConfirmationRequiredEvent] = []
    bus.subscribe(ConfirmationRequiredEvent, lambda e: confirms.append(e))

    registry = ToolRegistry()
    register_default_tools(
        registry,
        settings,
        on_sleep_requested=lambda _r: None,
        semantic_uia_backend=_StubSemanticUIABackend(),
        explorer_backend=_StubExplorerBackend(),
        media_backend=_StubMediaBackend(),
        office_backend=_StubOfficeBackend(),
    )

    # All 5 new Inch 17 tools present in Gemini and Offline Ollama schemas
    for name in (
        "inspect_ui_controls",
        "control_ui_element",
        "explorer_context",
        "media_control",
        "office_bridge",
    ):
        assert registry.get(name) is not None
    ollama_names = {
        t["function"]["name"]
        for t in registry.build_ollama_tools(
            allowed_names=set(settings.offline.local_tool_allowlist)
        )
    }
    assert {
        "inspect_ui_controls",
        "control_ui_element",
        "explorer_context",
        "media_control",
        "office_bridge",
    }.issubset(ollama_names)

    policy = SecurityPolicyEngine(settings.security)
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=3)
    audit = AuditLogger(settings.db_path)
    executor = ToolExecutor(
        registry=registry,
        policy_engine=policy,
        confirmation_broker=broker,
        audit_logger=audit,
        event_bus=bus,
        session_id="inch17-pipeline",
    )

    # 1. Read-only bridges run automatically (Tier 1 SAFE) with untrusted-source tagging
    r_insp = await executor.execute_batch(
        [ToolCallPayload(call_id="i1", name="inspect_ui_controls", args={})]
    )
    assert r_insp[0].response["success"] is True
    assert r_insp[0].response["_untrusted_external_source"] == "external:inspect_ui_controls"

    r_read = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="i2",
                name="office_bridge",
                args={"action": "read", "app": "excel", "cell_range": "A1:B2"},
            )
        ]
    )
    assert r_read[0].response["success"] is True
    assert confirms == []

    # 2. PathGuard blocks explorer_context(open_folder) on protected .env before prompting
    r_env = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="i3",
                name="explorer_context",
                args={"action": "open_folder", "path": str(tmp_path / ".env")},
            )
        ]
    )
    assert r_env[0].response.get("blocked_by_policy") is True
    assert broker.has_pending is False

    # 3. ControlUIElement click requires 1x Tier-2 confirmation by default
    t_click = asyncio.create_task(
        executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="i4",
                    name="control_ui_element",
                    args={"action": "click", "name": "Save", "window_query": "notepad"},
                )
            ]
        )
    )
    await asyncio.sleep(0.02)
    assert broker.has_pending is True
    await broker.resolve(approved=True, channel="gui")
    assert (await t_click)[0].response["success"] is True

    # 4. Inch 16 custom re-ranking: promote media_control -> restricted (asks 2x + warning)
    policy.set_tool_tier_override("media_control", "restricted")
    t_media = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="i5", name="media_control", args={"action": "play_pause"})]
        )
    )
    await asyncio.sleep(0.02)
    assert confirms[-1].step == 1 and confirms[-1].total_steps == 2
    await broker.resolve(approved=True, channel="gui")
    await asyncio.sleep(0.02)
    assert confirms[-1].step == 2 and confirms[-1].total_steps == 2
    await broker.resolve(approved=True, channel="gui")
    assert (await t_media)[0].response["success"] is True

    # 5. Re-ranking office_bridge -> safe skips confirmation for set_cell
    policy.set_tool_tier_override("office_bridge", "safe")
    r_xl = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="i6",
                name="office_bridge",
                args={"action": "set_cell", "app": "excel", "cell": "C3", "cell_value": 99},
            )
        ]
    )
    assert r_xl[0].response["success"] is True
