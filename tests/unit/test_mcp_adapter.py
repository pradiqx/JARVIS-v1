"""Unit tests for MCP schema sanitization, naming, result normalization, and errors."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from jarvis.mcp_client.adapter import (
    MCPToolAdapter,
    MCPToolDescriptor,
    _sanitize_gemini_schema,
    make_mcp_tool_name,
    normalize_mcp_call_result,
)
from jarvis.mcp_client.client_manager import _format_mcp_connection_error
from jarvis.security.tiers import RiskTier


def test_make_mcp_tool_name_sanitizes_bounds_length_and_avoids_collisions() -> None:
    used = {"git_status"}
    assert make_mcp_tool_name("git", "git-status") == "git_git_status"
    assert make_mcp_tool_name("123", "999") == "t_123_t_999"

    long_name = make_mcp_tool_name(
        "very_long_server_prefix_identifier",
        "extremely_long_remote_tool_name",
    )
    assert len(long_name) <= 64
    # Deterministic across repeated calls without collisions
    assert long_name == make_mcp_tool_name(
        "very_long_server_prefix_identifier", "extremely_long_remote_tool_name"
    )
    assert len(make_mcp_tool_name("git", "status", existing_names=used)) <= 64
    assert make_mcp_tool_name("git", "status", existing_names=used) != "git_status"


def test_sanitize_gemini_schema_resolves_refs_and_strips_unsupported_keys() -> None:
    raw = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "example-schema",
        "$comment": "strip me",
        "$defs": {
            "Filter": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "field": {"type": ["string", "null"]},
                    "tags": {"type": "array"},
                },
            },
            "Recursive": {
                "type": "object",
                "properties": {
                    "child": {"$ref": "#/$defs/Recursive"},
                },
            },
        },
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "filter": {"$ref": "#/$defs/Filter"},
            "limit": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
            "metadata": {"type": "object"},
            "loop": {"$ref": "#/$defs/Recursive"},
        },
    }
    cleaned = _sanitize_gemini_schema(raw)

    def _collect_keys(node: Any) -> set[str]:
        if isinstance(node, dict):
            keys = set(node.keys())
            for v in node.values():
                keys |= _collect_keys(v)
            return keys
        if isinstance(node, list):
            keys: set[str] = set()
            for item in node:
                keys |= _collect_keys(item)
            return keys
        return set()

    all_keys = _collect_keys(cleaned)
    for forbidden in ("$schema", "$id", "$defs", "definitions", "additionalProperties", "$comment"):
        assert forbidden not in all_keys

    props = cleaned["properties"]
    assert props["filter"]["type"] == "object"
    assert props["filter"]["properties"]["field"]["type"] == "string"
    assert props["filter"]["properties"]["tags"]["items"] == {"type": "string"}
    assert props["limit"]["type"] == "integer"
    assert "anyOf" not in props["limit"]
    assert props["metadata"]["properties"] == {}
    # Circular $ref stops cleanly without InfiniteRecursion
    assert "properties" in props["loop"]


def test_normalize_mcp_call_result_and_adapter_execution() -> None:
    @dataclass
    class _TextBlock:
        text: str

    @dataclass
    class _BinBlock:
        type: str
        mime_type: str
        data: str

    @dataclass
    class _CallResult:
        is_error: bool
        content: list[Any]
        structured_content: dict[str, Any] | None = None

    ok_json = normalize_mcp_call_result(_CallResult(False, [_TextBlock('{"count": 3}')]))
    assert ok_json.success is True
    assert ok_json.data == {"count": 3}

    ok_multi = normalize_mcp_call_result(
        _CallResult(
            False,
            [_TextBlock("line1"), _TextBlock("line2"), _BinBlock("image", "image/png", "abcd")],
            structured_content={"status": "ok"},
        )
    )
    assert ok_multi.success is True
    assert ok_multi.data["status"] == "ok"
    assert "line1\nline2" in ok_multi.data["text"]
    assert ok_multi.data["blocks"][0]["bytes_encoded"] == 4

    err_res = normalize_mcp_call_result(_CallResult(True, [_TextBlock("permission denied")]))
    assert err_res.success is False
    assert "permission denied" in (err_res.error or "")


@pytest.mark.asyncio
async def test_mcp_tool_adapter_execute_declaration_and_wdac_error() -> None:
    seen: list[tuple[str, str, dict[str, Any]]] = []

    async def _invoke(server_id: str, remote_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        seen.append((server_id, remote_name, payload))
        return {"isError": False, "content": [{"text": "hello mcp"}]}

    adapter = MCPToolAdapter(
        server_id="demo",
        tool_name="demo_ping",
        descriptor=MCPToolDescriptor(
            name="ping",
            description="Ping service",
            input_schema={
                "$schema": "http://json-schema.org/draft-07/schema#",
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "host": {"type": "string"},
                    "api_key": {"type": "string"},
                },
                "required": ["host"],
            },
        ),
        invoker=_invoke,
        risk_tier=RiskTier.SAFE,
    )

    decl = adapter.to_gemini_declaration()
    assert decl.name == "demo_ping"
    assert "additionalProperties" not in (decl.parameters_json_schema or {})

    args = adapter.args_schema(host="example.com", api_key="topsecret123")
    summary = adapter.summarize_call(args)
    assert "topsecret123" not in summary

    res = await adapter.execute(args)
    assert res.success is True
    assert seen == [("demo", "ping", {"host": "example.com", "api_key": "topsecret123"})]

    wdac_msg = _format_mcp_connection_error(
        "git",
        OSError(4551, "An Application Control policy has blocked this file."),
    )
    assert "WinError 4551" in wdac_msg
    assert "Disable 'git'" in wdac_msg
