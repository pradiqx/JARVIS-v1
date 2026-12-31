"""Unit tests for native desktop pure-Python data collectors and serializers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jarvis.config.settings import load_settings
from jarvis.mcp_client.client_manager import MCPServerRecord
from jarvis.mcp_client.config import MCPServerConfig
from jarvis.native_app._collectors import (
    build_action_tier_groups,
    classify_tool_category,
    collect_audio_devices,
    format_bytes,
    format_mcp_rows,
    format_plugin_rows,
    format_tool_rows,
    friendly_state_summary,
    list_folder_entries_sync,
    read_tail_logs_sync,
)
from jarvis.plugins.lifecycle import PluginRecord
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult


class _DummyTool(BaseTool):
    name = "sample_tool"
    description = "Sample utility tool"
    risk_tier = RiskTier.CONFIRM
    args_schema = EmptyArgs

    async def execute(self, args: EmptyArgs) -> ToolResult:
        return ToolResult(success=True, data={})


def test_formatters_handle_dict_tool_metadata_and_redaction(
    tmp_path: Path, monkeypatch: Any
) -> None:
    assert format_bytes(512) == "512 B"
    assert format_bytes(2048) == "2.0 KB"
    assert friendly_state_summary("LISTENING", is_offline=True)[0] == "Listening"
    assert friendly_state_summary("SLEEPING", is_offline=False)[0] == "Asleep"

    p_rows = format_plugin_rows(
        [
            PluginRecord(
                plugin_id="hello",
                name="Hello Plugin",
                version="1.0.0",
                description="Greets user",
                author="JARVIS",
                enabled=True,
                status="loaded",
                requested_tier="safe",
                tier_override="",
                effective_tier="safe",
                permissions=(),
                tools=({"name": "hello_plugin_greet", "tier": "safe"},),
                error=None,
                plugin_dir=str(tmp_path),
            )
        ]
    )
    assert p_rows[0]["toolsSummary"] == "hello_plugin_greet"

    m_rows = format_mcp_rows(
        [
            MCPServerRecord(
                server_id="git",
                name="Git",
                transport="stdio",
                enabled=True,
                status="connected",
                risk_tier="confirm",
                tool_prefix="git",
                endpoint_summary="stdio:git",
                tools=({"name": "mcp_git_status", "remote_name": "status"},),
                tool_count=1,
                error=None,
                last_connected_utc="2026-12-28T00:00:00Z",
                config=MCPServerConfig(id="git", name="Git", transport="stdio", command="uvx"),
            )
        ]
    )
    assert m_rows[0]["toolsSummary"] == "mcp_git_status"

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(anchor_caches=False)
    policy = SecurityPolicyEngine(settings.security)
    policy.set_tool_tier_override("sample_tool", "restricted")
    tool_rows = format_tool_rows([_DummyTool()], policy, query="sample")
    assert len(tool_rows) == 1
    assert tool_rows[0]["effectiveTier"] == "restricted"
    assert tool_rows[0]["isCustom"] is True
    assert tool_rows[0]["category"] == classify_tool_category(_DummyTool())
    assert json.loads(tool_rows[0]["schemaJson"])["type"] == "object"

    class _McpTool(BaseTool):
        name = "mcp_git_status"
        description = "Check git status"
        risk_tier = RiskTier.CONFIRM
        args_schema = EmptyArgs

        async def execute(self, args: EmptyArgs) -> ToolResult:
            return ToolResult(success=True, data={})

    policy.set_preset_tier_overrides({"mcp_git_status": "safe"})
    groups, custom_total, summary = build_action_tier_groups(
        [_DummyTool(), _McpTool()], policy, tier_filter="custom"
    )
    assert custom_total == 1
    assert "1 T1" in summary and "1 T3" in summary and "1 custom" in summary
    assert len(groups) == 1
    assert groups[0]["tools"][0]["name"] == "sample_tool"

    groups_t1, _, _ = build_action_tier_groups(
        [_DummyTool(), _McpTool()], policy, query="git", tier_filter="safe"
    )
    assert len(groups_t1) == 1
    assert groups_t1[0]["category"] == "MCP Servers"
    assert groups_t1[0]["tools"][0]["presetTier"] == "safe"
    assert groups_t1[0]["tools"][0]["isCustom"] is False

    # Log tailing redacts secret tokens
    logs_dir = settings.logs_path
    logs_dir.mkdir(parents=True, exist_ok=True)
    (logs_dir / "jarvis.log").write_text(
        "INFO ok AIzaSySecretKeyValue12345678901234567890\nERROR fail line\n",
        encoding="utf-8",
    )
    log_rows = read_tail_logs_sync(settings, query="INFO")
    assert len(log_rows) == 1
    assert "AIzaSy" not in log_rows[0]["line"]

    # Folder listing sorts dirs first and respects filter
    (tmp_path / "subdir").mkdir()
    (tmp_path / "notes.txt").write_text("hi", encoding="utf-8")
    (tmp_path / "other.log").write_text("x", encoding="utf-8")
    resolved, entries = list_folder_entries_sync(str(tmp_path), filter_text="note")
    assert Path(resolved) == tmp_path.resolve()
    assert [e["name"] for e in entries] == ["notes.txt"]

    # Audio collector survives list_audio_devices failure safely
    monkeypatch.setattr("jarvis.native_app._collectors.list_audio_devices", lambda: [])
    inputs, outputs, in_lbl, out_lbl = collect_audio_devices(settings)
    assert inputs == [] and outputs == []
    assert "System Default" in in_lbl and "System Default" in out_lbl

    # Audio collector filters raw WDM-KS driver endpoints and labels saved broken pins
    from jarvis.audio.devices import AudioDeviceInfo

    settings.audio.input_device = 16
    monkeypatch.setattr(
        "jarvis.native_app._collectors.list_audio_devices",
        lambda: [
            AudioDeviceInfo(
                index=1,
                name="Microphone Array (Intel Smart)",
                hostapi="Windows WASAPI",
                max_input_channels=2,
                max_output_channels=0,
                default_samplerate=48000,
                is_default_input=True,
                is_default_output=False,
            ),
            AudioDeviceInfo(
                index=16,
                name=r"Input (@System32\drivers\btha2dp.sys,#1;(OnePlus Nord Buds 4 Pro))",
                hostapi="Windows WDM-KS",
                max_input_channels=2,
                max_output_channels=0,
                default_samplerate=48000,
                is_default_input=False,
                is_default_output=False,
            ),
        ],
    )
    inputs, outputs, in_lbl, out_lbl = collect_audio_devices(settings)
    assert [d["deviceId"] for d in inputs] == [1]
    assert outputs == []
    assert "saved #16 unavailable" in in_lbl
