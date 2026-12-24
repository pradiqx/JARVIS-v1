"""Integration tests for ToolRegistry, ToolExecutor, security gating, and audit trail."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from jarvis.brain.base import ToolCallPayload
from jarvis.config.settings import load_settings
from jarvis.core import EventBus, ToolCallRequestedEvent, ToolResultEvent
from jarvis.security import AuditLogger, ConfirmationBroker, RiskTier, SecurityPolicyEngine
from jarvis.tools import BaseTool, ToolExecutor, ToolRegistry, ToolResult
from jarvis.tools.builtin import GetCurrentTimeTool


class _WriteFileArgs(BaseModel):
    path: str = Field(description="Destination path")
    content: str = Field(description="Text content")


class _MockWriteFileTool(BaseTool):
    name = "mock_write_file"
    description = "Writes text to a file (test tool)."
    risk_tier = RiskTier.CONFIRM
    args_schema = _WriteFileArgs
    path_arg_names = ("path",)

    def __init__(self) -> None:
        self.executed_paths: list[str] = []

    async def execute(self, args: _WriteFileArgs) -> ToolResult:
        self.executed_paths.append(args.path)
        return ToolResult(success=True, data={"written": args.path})


async def test_tool_registry_builds_non_blocking_gemini_declarations() -> None:
    registry = ToolRegistry()
    registry.register(GetCurrentTimeTool())
    registry.register(_MockWriteFileTool())

    gemini_tools = registry.build_gemini_tools(include_google_search=True)
    assert len(gemini_tools) == 2
    decls = gemini_tools[0].function_declarations or []
    assert [d.name for d in decls] == ["get_current_time", "mock_write_file"]
    assert all(str(d.behavior).endswith("NON_BLOCKING") for d in decls)
    assert gemini_tools[1].google_search is not None


async def test_tool_executor_enforces_tier1_tier2_tier3_and_audits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()

    requested: list[ToolCallRequestedEvent] = []
    results: list[ToolResultEvent] = []
    bus.subscribe(ToolCallRequestedEvent, lambda e: requested.append(e))
    bus.subscribe(ToolResultEvent, lambda e: results.append(e))

    registry = ToolRegistry()
    registry.register(GetCurrentTimeTool())
    write_tool = _MockWriteFileTool()
    registry.register(write_tool)

    policy = SecurityPolicyEngine(settings.security)
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=5)
    audit = AuditLogger(settings.db_path)
    executor = ToolExecutor(
        registry=registry,
        policy_engine=policy,
        confirmation_broker=broker,
        audit_logger=audit,
        event_bus=bus,
        session_id="test-sess",
    )

    # 1. Tier-1 SAFE auto-runs
    r_time = await executor.execute_batch(
        [ToolCallPayload(call_id="t1", name="get_current_time", args={})]
    )
    assert r_time[0].response["success"] is True
    assert "readable_time" in r_time[0].response

    # 2. Tier-3 protected path (.env) blocked BEFORE asking user confirmation
    r_env = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="t2",
                name="mock_write_file",
                args={"path": str(tmp_path / ".env"), "content": "hack"},
            )
        ]
    )
    assert r_env[0].response.get("blocked_by_policy") is True
    assert broker.has_pending is False
    assert write_tool.executed_paths == []

    # 3. Tier-2 valid path pauses for user approval -> approve via CLI
    safe_target = str(tmp_path / "hello.txt")
    task_exec = asyncio.create_task(
        executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="t3",
                    name="mock_write_file",
                    args={"path": safe_target, "content": "Vanakkam"},
                )
            ]
        )
    )
    await asyncio.sleep(0.02)
    assert broker.has_pending is True
    await broker.resolve(approved=True, channel="cli")
    r_write = await task_exec
    assert r_write[0].response["success"] is True
    assert write_tool.executed_paths == [safe_target]

    # 4. Tier-2 denied by voice -> does not execute
    task_deny = asyncio.create_task(
        executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="t4",
                    name="mock_write_file",
                    args={"path": safe_target, "content": "skip"},
                )
            ]
        )
    )
    await asyncio.sleep(0.02)
    await broker.handle_user_transcript("No cancel")
    r_denied = await task_deny
    assert r_denied[0].response["approved"] is False
    assert write_tool.executed_paths == [safe_target]

    # 5. Unknown tool rejected & audited cleanly
    r_unknown = await executor.execute_batch(
        [ToolCallPayload(call_id="t5", name="nonexistent_tool", args={})]
    )
    assert "Unknown tool" in r_unknown[0].response["error"]

    entries = audit.recent(limit=10)
    assert [e.decision for e in entries] == [
        "denied_unknown",
        "denied_user",
        "allowed",
        "denied_policy",
        "allowed",
    ]
    assert len(requested) == 4
    assert len(results) == 5


async def test_tool_executor_enforces_dynamic_app_tiers_ssrf_and_power_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()

    from jarvis.config.settings import ToolsConfig
    from jarvis.tools.builtin import (
        FetchWebpageTool,
        OpenAppTool,
        PowerControlTool,
    )

    class _StubAppBackend:
        def __init__(self) -> None:
            self.launched: list[str] = []

        def find_start_menu_shortcut(self, app_name: str) -> str | None:
            return None

        def launch_target(self, target: str) -> None:
            self.launched.append(target)

        def open_url(self, url: str) -> None:
            return None

        def list_running_windows(self) -> list:
            return []

        def focus_window(self, hwnd: int) -> bool:
            return False

        def close_window(self, hwnd: int) -> bool:
            return False

    class _StubPowerBackend:
        def __init__(self) -> None:
            self.actions: list[str] = []

        def get_system_status(self) -> dict:
            return {}

        def get_volume(self) -> tuple[int, bool]:
            return 50, False

        def set_volume(self, level: int) -> tuple[int, bool]:
            return level, False

        def set_mute(self, muted: bool) -> tuple[int, bool]:
            return 50, muted

        def get_brightness(self) -> int:
            return 50

        def set_brightness(self, level: int) -> int:
            return level

        def power_action(self, action: str, delay_seconds: int = 0) -> str:
            self.actions.append(action)
            return f"{action} ok"

    app_backend = _StubAppBackend()
    power_backend = _StubPowerBackend()

    registry = ToolRegistry()
    registry.register(OpenAppTool(tools_config=ToolsConfig(), backend=app_backend))
    registry.register(PowerControlTool(backend=power_backend))
    registry.register(FetchWebpageTool(tools_config=ToolsConfig()))

    policy = SecurityPolicyEngine(settings.security)
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=5)
    audit = AuditLogger(settings.db_path)
    executor = ToolExecutor(
        registry=registry,
        policy_engine=policy,
        confirmation_broker=broker,
        audit_logger=audit,
        event_bus=bus,
        session_id="inch7-test",
    )

    # 1. Known alias auto-runs (Tier 1 SAFE)
    r_alias = await executor.execute_batch(
        [ToolCallPayload(call_id="a1", name="open_app", args={"app_name": "notepad"})]
    )
    assert r_alias[0].response["success"] is True
    assert app_backend.launched == ["notepad.exe"]

    # 2. Shell binary blocked immediately (Tier 3 DENY)
    r_shell = await executor.execute_batch(
        [ToolCallPayload(call_id="a2", name="open_app", args={"app_name": "powershell.exe"})]
    )
    assert r_shell[0].response.get("blocked_by_policy") is True
    assert broker.has_pending is False

    # 3. Unlisted path inside C:\Windows blocked by PathGuard before prompting
    r_win = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="a3",
                name="open_app",
                args={"app_name": r"C:\Windows\System32\calc.exe"},
            )
        ]
    )
    assert r_win[0].response.get("blocked_by_policy") is True
    assert broker.has_pending is False

    # 4. Unlisted path inside allowed_roots escalates to Tier 2 CONFIRM
    allowed_exe = str(tmp_path / "tools" / "demo.exe")
    t_unlisted = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="a4", name="open_app", args={"app_name": allowed_exe})]
        )
    )
    await asyncio.sleep(0.02)
    assert broker.has_pending is True
    await broker.resolve(approved=True, channel="cli")
    r_unlisted = await t_unlisted
    assert r_unlisted[0].response["success"] is True
    assert app_backend.launched[-1] == allowed_exe

    # 5. SSRF URL blocked at PolicyEngine before execution
    r_ssrf = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="w1",
                name="fetch_webpage",
                args={"url": "http://127.0.0.1:8080/internal"},
            )
        ]
    )
    assert r_ssrf[0].response.get("blocked_by_policy") is True

    # 6. PowerControl requires Tier-2 confirmation
    t_power = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="p1", name="power_control", args={"action": "lock"})]
        )
    )
    await asyncio.sleep(0.02)
    assert broker.has_pending is True
    await broker.handle_user_transcript("yes approve")
    r_power = await t_power
    assert r_power[0].response["success"] is True
    assert power_backend.actions == ["lock"]


async def test_tool_executor_inch8_files_shell_and_ui_guardrails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()

    from jarvis.tools.builtin.files_clipboard import (
        ClipboardTool,
        DeleteFileTool,
        ReadTextFileTool,
        WriteTextFileTool,
    )
    from jarvis.tools.builtin.shell_runner import RunPowerShellTool, ShellExecutionOutput
    from jarvis.tools.builtin.ui_automation import PressHotkeyTool, UIInfo

    class _StubClip:
        def __init__(self) -> None:
            self.value = "init"

        def read_text(self) -> str:
            return self.value

        def write_text(self, text: str) -> None:
            self.value = text

    class _StubShell:
        async def run_powershell(self, command: str, *, cwd: Path, timeout_seconds: float):
            return ShellExecutionOutput(returncode=0, stdout=f"RAN:{command}", stderr="")

    class _StubUI:
        def __init__(self) -> None:
            self.hotkeys: list[list[str]] = []

        def get_ui_info(self) -> UIInfo:
            return UIInfo(1920, 1080, 100, 100)

        def mouse_click(self, *, x: int, y: int, button: str, clicks: int) -> None:
            return None

        def type_text(self, text: str, *, press_enter: bool) -> None:
            return None

        def press_hotkey(self, keys: list[str]) -> None:
            self.hotkeys.append(keys)

        def scroll_screen(self, *, clicks: int, x: int | None, y: int | None) -> None:
            return None

    class _StubFileOps:
        def __init__(self) -> None:
            self.recycled: list[Path] = []

        def recycle_path(self, path: Path) -> None:
            self.recycled.append(path)

    file_ops = _StubFileOps()
    ui_stub = _StubUI()

    registry = ToolRegistry()
    registry.register(ReadTextFileTool(settings.tools))
    registry.register(WriteTextFileTool())
    registry.register(DeleteFileTool(settings.security, backend=file_ops))
    registry.register(ClipboardTool(settings.tools, backend=_StubClip()))
    registry.register(RunPowerShellTool(tmp_path, settings.tools, backend=_StubShell()))
    registry.register(PressHotkeyTool(backend=ui_stub))

    policy = SecurityPolicyEngine(settings.security)
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=5)
    audit = AuditLogger(settings.db_path)
    executor = ToolExecutor(
        registry=registry,
        policy_engine=policy,
        confirmation_broker=broker,
        audit_logger=audit,
        event_bus=bus,
        session_id="inch8-test",
    )

    # 1. Protected .env read blocked (Tier 3)
    r_env = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="f1", name="read_text_file", args={"path": str(tmp_path / ".env")}
            )
        ]
    )
    assert r_env[0].response.get("blocked_by_policy") is True

    # 2. Tier-2 file write approved -> Tier-1 file read auto-runs
    note = tmp_path / "notes" / "demo.txt"
    t_write = asyncio.create_task(
        executor.execute_batch(
            [
                ToolCallPayload(
                    call_id="f2",
                    name="write_text_file",
                    args={"path": str(note), "content": "Vanakkam Inch 8", "mode": "create"},
                )
            ]
        )
    )
    await asyncio.sleep(0.02)
    await broker.resolve(approved=True, channel="cli")
    assert (await t_write)[0].response["success"] is True

    r_read = await executor.execute_batch(
        [ToolCallPayload(call_id="f3", name="read_text_file", args={"path": str(note)})]
    )
    assert r_read[0].response["success"] is True
    assert "Vanakkam Inch 8" in r_read[0].response["content"]

    # 3. Tier-2 PowerShell blocked for -enc, allowed for Get-Date after confirmation
    r_ps_bad = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="s1",
                name="run_powershell",
                args={"command": "powershell -enc SQBFAFgA"},
            )
        ]
    )
    assert r_ps_bad[0].response.get("blocked_by_policy") is True
    assert broker.has_pending is False

    t_ps_ok = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="s2", name="run_powershell", args={"command": "Get-Date"})]
        )
    )
    await asyncio.sleep(0.02)
    await broker.handle_user_transcript("aama approve")
    r_ps_ok = await t_ps_ok
    assert r_ps_ok[0].response["success"] is True
    assert r_ps_ok[0].response["stdout"] == "RAN:Get-Date"

    # 4. Dangerous hotkey blocked; safe hotkey confirmed; Recycle Bin delete confirmed
    r_hk_bad = await executor.execute_batch(
        [ToolCallPayload(call_id="u1", name="press_hotkey", args={"keys": ["win", "r"]})]
    )
    assert r_hk_bad[0].response.get("blocked_by_policy") is True

    t_hk_ok = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="u2", name="press_hotkey", args={"keys": ["ctrl", "c"]})]
        )
    )
    await asyncio.sleep(0.02)
    await broker.resolve(approved=True, channel="gui")
    assert (await t_hk_ok)[0].response["success"] is True
    assert ui_stub.hotkeys == [["ctrl", "c"]]

    t_del = asyncio.create_task(
        executor.execute_batch(
            [ToolCallPayload(call_id="f4", name="delete_file", args={"path": str(note)})]
        )
    )
    await asyncio.sleep(0.02)
    await broker.resolve(approved=True, channel="cli")
    assert (await t_del)[0].response["success"] is True
    assert file_ops.recycled == [note.resolve()]

    # Verify all decisions audited cleanly
    decisions = [entry.decision for entry in audit.recent(limit=8)]
    assert decisions == [
        "allowed",
        "allowed",
        "denied_policy",
        "allowed",
        "denied_policy",
        "allowed",
        "allowed",
        "denied_policy",
    ]


async def test_custom_pc_control_ranking_tier3_double_confirm_and_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config import save_user_settings
    from jarvis.core import ConfirmationRequiredEvent

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    bus = EventBus()
    confirms: list[ConfirmationRequiredEvent] = []
    bus.subscribe(ConfirmationRequiredEvent, lambda e: confirms.append(e))

    registry = ToolRegistry()
    registry.register(GetCurrentTimeTool())
    write_tool = _MockWriteFileTool()
    registry.register(write_tool)

    policy = SecurityPolicyEngine(settings.security)
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=3)
    audit = AuditLogger(settings.db_path)
    executor = ToolExecutor(
        registry=registry,
        policy_engine=policy,
        confirmation_broker=broker,
        audit_logger=audit,
        event_bus=bus,
        session_id="rank-sess",
    )

    # 1. Re-rank SAFE tool (get_current_time) to Tier 3 -> requires 2 confirmations + warnings!
    policy.set_tool_tier_override("get_current_time", "restricted")
    safe_target = str(tmp_path / "out.txt")

    t_two_step = asyncio.create_task(
        executor.execute_batch([ToolCallPayload(call_id="r1", name="get_current_time", args={})])
    )
    await asyncio.sleep(0.02)
    assert len(confirms) == 1
    assert confirms[0].step == 1 and confirms[0].total_steps == 2
    assert "WARNING" in confirms[0].warning_message
    await broker.resolve(approved=True, channel="gui")

    await asyncio.sleep(0.02)
    assert len(confirms) == 2
    assert confirms[1].step == 2 and confirms[1].total_steps == 2
    assert "FINAL WARNING" in confirms[1].warning_message
    await broker.resolve(approved=True, channel="gui")

    r_ok = await t_two_step
    assert r_ok[0].response["success"] is True

    # 2. Denying step 2 after approving step 1 aborts cleanly without executing
    t_deny_step2 = asyncio.create_task(
        executor.execute_batch([ToolCallPayload(call_id="r2", name="get_current_time", args={})])
    )
    await asyncio.sleep(0.02)
    await broker.resolve(approved=True, channel="cli")
    await asyncio.sleep(0.02)
    await broker.resolve(approved=False, channel="cli")
    assert (await t_deny_step2)[0].response["approved"] is False

    # 3. Re-rank CONFIRM tool (mock_write_file) to Tier 1 SAFE -> executes without confirmation
    policy.set_tool_tier_override("mock_write_file", "safe")
    r_fast = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="r3",
                name="mock_write_file",
                args={"path": safe_target, "content": "ok"},
            )
        ]
    )
    assert r_fast[0].response["success"] is True
    assert write_tool.executed_paths == [safe_target]

    # 4. Protected .env still blocked even when ranked Tier 1 SAFE!
    r_blocked = await executor.execute_batch(
        [
            ToolCallPayload(
                call_id="r4",
                name="mock_write_file",
                args={"path": str(tmp_path / ".env"), "content": "bad"},
            )
        ]
    )
    assert r_blocked[0].response.get("blocked_by_policy") is True

    # 5. Disabled hides tool from Gemini & Ollama declarations + blocks execution
    policy.set_tool_tier_override("mock_write_file", "disabled")
    decls = registry.build_gemini_tools(
        include_google_search=False, disabled_tools=policy.disabled_tool_names()
    )[0].function_declarations
    assert [d.name for d in (decls or [])] == ["get_current_time"]
    ollama_tools = registry.build_ollama_tools(disabled_tools=policy.disabled_tool_names())
    assert [t["function"]["name"] for t in ollama_tools] == ["get_current_time"]

    # 6. Overrides persist across save_user_settings -> load_settings
    save_user_settings(settings)
    reloaded = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    assert reloaded.security.tool_tier_overrides["get_current_time"] == "restricted"
    assert reloaded.security.tool_tier_overrides["mock_write_file"] == "disabled"

    # 7. Untrusted external tools automatically carry untrusted source notice in ToolExecutor
    class _FakeUntrustedTool(BaseTool):
        name = "fake_ext_tool"
        description = "Fake external tool"
        risk_tier = RiskTier.SAFE
        untrusted_external_output = True
        server_id = "demo_ext"

        async def execute(self, args: object) -> ToolResult:
            return ToolResult(success=True, data={"payload": "ok"})

    registry.register(_FakeUntrustedTool())
    r_ext = await executor.execute_batch(
        [ToolCallPayload(call_id="ext1", name="fake_ext_tool", args={})]
    )
    assert r_ext[0].response["_untrusted_external_source"] == "mcp:demo_ext"
    assert "untrusted" in r_ext[0].response["_untrusted_notice"].lower()
