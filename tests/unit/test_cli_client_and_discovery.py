"""Unit tests for runtime session discovery, PathGuard, formatters, prompts, and ControlClient."""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from PIL import Image
from tests.integration.test_state_machine_and_session import (
    _ControllableCapture,
    _FakePlayback,
    _LifecycleEngine,
)

from jarvis.audio import SileroVADDetector, WakeWordDetector
from jarvis.brain.session_manager import SessionManager
from jarvis.cli import (
    ControlClient,
    ControlClientError,
    clear_runtime_session,
    discover_runtime_session,
    read_runtime_session,
    runtime_session_path,
    write_runtime_session,
)
from jarvis.cli.formatters import render_kv, render_table, single_line_cell, strip_ansi
from jarvis.cli.prompts import (
    parse_key_value_pairs,
    parse_schema_field_value,
    prompt_confirmation,
    prompt_secret,
    prompt_tool_args,
)
from jarvis.config import load_settings
from jarvis.core import EventBus
from jarvis.security.path_guard import PathGuard
from jarvis.web import WebControlServer


def _make_manager(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SessionManager:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.memory.enable_embeddings = False
    settings.web.port = 18880
    bus = EventBus()
    return SessionManager(
        settings=settings,
        event_bus=bus,
        engine=_LifecycleEngine(),
        capture=_ControllableCapture(),  # type: ignore[arg-type]
        playback=_FakePlayback(),  # type: ignore[arg-type]
        vad=SileroVADDetector(cache_dir=settings.cache_path),
        wake_detector=WakeWordDetector(cache_dir=settings.cache_path),
        text_only=True,
        enable_web_panel=False,
    )


def test_path_guard_blocks_runtime_session_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    guard = PathGuard(settings.security)
    target = tmp_path / "data" / "runtime_session.json"
    res = guard.check_path(target)
    assert res.allowed is False
    assert "runtime_session.json" in res.reason


def test_runtime_session_write_read_clear_ownership(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    p = write_runtime_session(
        data_dir,
        base_url="http://127.0.0.1:8765",
        launch_token="tok-123",
        pid=99999,
    )
    assert p == runtime_session_path(data_dir)
    info = read_runtime_session(data_dir)
    assert info is not None
    assert info.pid == 99999
    assert info.base_url == "http://127.0.0.1:8765"
    assert info.ws_url == "ws://127.0.0.1:8765/ws?token=tok-123"

    assert clear_runtime_session(data_dir, expected_token="wrong", pid=99999) is False
    assert p.exists()
    assert clear_runtime_session(data_dir, expected_token="tok-123", pid=11111) is False
    assert p.exists()
    assert clear_runtime_session(data_dir, expected_token="tok-123", pid=99999) is True
    assert not p.exists()


async def test_discover_runtime_session_missing_and_stale_pid(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    with pytest.raises(RuntimeError, match="No active JARVIS --gui session"):
        await discover_runtime_session(data_dir)

    await asyncio.to_thread(
        write_runtime_session,
        data_dir,
        base_url="http://127.0.0.1:19999",
        launch_token="tok-stale",
        pid=999_999_991,
    )
    with pytest.raises(RuntimeError, match="stale JARVIS runtime session"):
        await discover_runtime_session(data_dir)
    assert not await asyncio.to_thread(runtime_session_path(data_dir).exists)

    with pytest.raises(RuntimeError, match="Missing launch token"):
        await discover_runtime_session(data_dir, attach_url="http://127.0.0.1:8765")


def test_plain_ascii_formatters_and_schema_prompt_helpers() -> None:
    kv = render_kv([("State", "listening"), ("Notes", "\x1b[31mred\x1b[0m\nline2")], title="STATUS")
    assert "\x1b[" not in kv
    assert "State : listening" in kv
    assert "red line2" in kv

    tbl = render_table(
        ["ID", "Subject"],
        [[1, "A" * 80], [2, "\x1b[32mGreen\x1b[0m"]],
        title="MAIL",
        max_col_width=24,
    )
    assert "\x1b[" not in tbl
    assert "ID | Subject" in tbl
    assert "..." in tbl
    assert single_line_cell("a\nb\t  c") == "a b c"
    assert strip_ansi("\x1b[1;36mhello\x1b[0m") == "hello"

    assert parse_schema_field_value("true", {"type": "boolean"}) is True
    assert parse_schema_field_value("false", {"type": "boolean"}) is False
    with pytest.raises(ValueError):
        parse_schema_field_value("maybe", {"type": "boolean"})
    assert parse_schema_field_value("42", {"type": "integer"}) == 42
    assert parse_schema_field_value("3.5", {"type": "number"}) == 3.5
    assert parse_schema_field_value("a, b, c", {"type": "array"}) == ["a", "b", "c"]
    assert parse_schema_field_value('{"k": 1}', {"type": "object"}) == {"k": 1}

    kv_args = parse_key_value_pairs(
        ["count=3", "flag=false", "tags=x,y"],
        properties={
            "count": {"type": "integer"},
            "flag": {"type": "boolean"},
            "tags": {"type": "array"},
        },
    )
    assert kv_args == {"count": 3, "flag": False, "tags": ["x", "y"]}

    # Guided tool prompting validates required fields & choices cleanly
    tool_spec = {
        "name": "sample_tool",
        "schema": {
            "properties": {
                "city": {"type": "string", "description": "Target city"},
                "units": {"type": "string", "enum": ["c", "f"], "default": "c"},
                "limit": {"type": "integer"},
            },
            "required": ["city"],
        },
    }
    answers = iter(["", "Chennai", "x", "f", "5"])
    lines: list[str] = []
    collected = prompt_tool_args(tool_spec, input_fn=lambda _p: next(answers), printer=lines.append)
    assert collected == {"city": "Chennai", "units": "f", "limit": 5}
    assert any("required" in ln for ln in lines)

    # Secret reader and Tier-2/Tier-3 prompt strictness
    assert prompt_secret("API Key", input_fn=lambda _p: "  secret-123  ") == "secret-123"

    t2_req = {
        "request_id": "r1",
        "tool_name": "clipboard",
        "risk_tier": "confirm",
        "step": 1,
        "total_steps": 1,
    }
    assert prompt_confirmation(t2_req, input_fn=lambda _p: "", printer=lambda _s: None) is False
    assert prompt_confirmation(t2_req, input_fn=lambda _p: "y", printer=lambda _s: None) is True

    t3_step2 = {
        "request_id": "r2",
        "tool_name": "delete_file",
        "risk_tier": "restricted",
        "step": 2,
        "total_steps": 2,
    }
    assert prompt_confirmation(t3_step2, input_fn=lambda _p: "y", printer=lambda _s: None) is False
    assert (
        prompt_confirmation(t3_step2, input_fn=lambda _p: "CONFIRM", printer=lambda _s: None)
        is True
    )

    buf = BytesIO()
    Image.new("RGB", (4, 4), color=(10, 20, 30)).save(buf, format="JPEG")
    assert len(buf.getvalue()) > 0


async def test_control_client_standalone_asgi_zero_ports_and_apis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    srv = WebControlServer(mgr, record_runtime_file=False)
    client = ControlClient(mode="standalone", web_server=srv, serve_web=False)

    await mgr.start(start_sleeping=True)
    await client.open()
    try:
        assert client.target_url == "in-process://asgi"
        assert await asyncio.to_thread(runtime_session_path(mgr.settings.data_path).exists) is False

        snap = await client.get_state()
        assert snap["tools_count"] >= 40
        assert snap["state"] == "sleeping"

        tools = await client.get_tools(q="get_current_time")
        assert any(t["name"] == "get_current_time" for t in tools["tools"])

        exec_res = await client.execute_tool("get_current_time", {})
        assert exec_res["response"]["success"] is True

        await client.patch_settings({"brain": {"language_mode": "tamil"}, "save_defaults": True})
        assert mgr.settings.brain.language_mode == "tamil"

        # Memory + History + Revert cycle
        await client.upsert_memory_fact("city", "Chennai", category="profile")
        await client.upsert_memory_fact("city", "Madurai", category="profile")
        mem = await client.get_memory(q="Madurai")
        assert any("Madurai" in str(item["content"]) for item in mem["items"])
        assert len(mem["history"]) >= 1

        # PathGuard error surfaced as ControlClientError
        with pytest.raises(ControlClientError) as exc_info:
            await client.read_file(str(mgr.settings.data_path / "jarvis_memory.db"))
        assert exc_info.value.status_code == 403
    finally:
        await client.close()
        await mgr.stop()


async def test_control_client_gmail_mock_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = _make_manager(tmp_path, monkeypatch)
    srv = WebControlServer(mgr, record_runtime_file=False)
    client = ControlClient(mode="standalone", web_server=srv, serve_web=False)

    async def _fake_access_token() -> str:
        return "tok"

    monkeypatch.setattr(mgr.connector_manager.oauth_manager, "is_connected", lambda: True)
    monkeypatch.setattr(
        mgr.connector_manager.oauth_manager,
        "get_valid_access_token",
        _fake_access_token,
    )

    orig_request = httpx.AsyncClient.request

    async def _mock_request(
        self: httpx.AsyncClient, method: str, url: str | httpx.URL, **kwargs: object
    ) -> httpx.Response:
        surl = str(url)
        if "gmail.googleapis.com" not in surl:
            return await orig_request(self, method, url, **kwargs)  # type: ignore[arg-type]
        req = httpx.Request(method, surl)
        if surl.endswith("/messages"):
            return httpx.Response(200, request=req, json={"messages": [{"id": "m1"}]})
        if "/messages/m1" in surl:
            return httpx.Response(
                200,
                request=req,
                json={
                    "id": "m1",
                    "threadId": "t1",
                    "snippet": "Hello from Gmail",
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "alice@example.com"},
                            {"name": "Subject", "value": "CLI Panel Verification"},
                            {"name": "Date", "value": "Sun, 27 Dec 2026 12:00:00 +0530"},
                        ]
                    },
                },
            )
        return httpx.Response(404, request=req, json={"error": "unexpected"})

    monkeypatch.setattr(httpx.AsyncClient, "request", _mock_request, raising=True)

    await mgr.start(start_sleeping=True)
    await client.open()
    try:
        await client.gallery_action("google_workspace", "toggle", enabled=True)
        inbox = await client.gmail_list(q="", label="INBOX", max_results=5)
        assert inbox["count"] == 1
        assert inbox["messages"][0]["subject"] == "CLI Panel Verification"
    finally:
        await client.close()
        await mgr.stop()
