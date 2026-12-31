"""Unit tests for PathGuard, SecurityPolicyEngine, ConfirmationBroker, and AuditLogger."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from jarvis.config.settings import load_settings
from jarvis.core import ConfirmationRequiredEvent, ConfirmationResponseEvent, EventBus
from jarvis.security import (
    AuditLogger,
    ConfirmationBroker,
    PathGuard,
    PolicyAction,
    RiskTier,
    SecurityPolicyEngine,
)


def test_path_guard_enforces_allowlist_traversal_and_protected_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    guard = PathGuard(settings.security)

    # Safe workspace subpath allowed
    ok = guard.check_path(tmp_path / "notes" / "todo.txt")
    assert ok.allowed is True

    # Sensitive files inside JARVIS_HOME unconditionally blocked
    for forbidden in (
        tmp_path / ".env",
        tmp_path / ".env.local",
        tmp_path / "data" / "jarvis_memory.db",
        tmp_path / "config" / "security_policy.yaml",
        tmp_path / "secrets.pem",
        tmp_path / ".git" / "config",
    ):
        res = guard.check_path(forbidden)
        assert res.allowed is False, f"Expected blocked for {forbidden}"

    # Traversal out of allowed_roots blocked
    traversal = tmp_path / "notes" / ".." / ".." / "Windows" / "System32" / "cmd.exe"
    assert guard.check_path(traversal).allowed is False

    # Outside allowed_roots blocked
    outside = Path("Z:/some_unlisted_drive/secret.txt")
    assert guard.check_path(outside).allowed is False


def test_security_policy_engine_blocks_shell_patterns_and_requires_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    engine = SecurityPolicyEngine(settings.security)

    # Safe tool allowed immediately
    d_safe = engine.evaluate("get_current_time", RiskTier.SAFE, {})
    assert d_safe.action == PolicyAction.ALLOW

    # Confirm tool requires approval
    d_confirm = engine.evaluate(
        "run_shell", RiskTier.CONFIRM, {"command": "Get-Date"}, shell_keys=("command",)
    )
    assert d_confirm.action == PolicyAction.REQUIRE_CONFIRMATION

    # Blocked shell pattern denied even with extra whitespace/case
    d_bad_shell = engine.evaluate(
        "run_shell",
        RiskTier.CONFIRM,
        {"command": "DISKPART   /s script.txt"},
        shell_keys=("command",),
    )
    assert d_bad_shell.action == PolicyAction.DENY
    assert d_bad_shell.tier == RiskTier.RESTRICTED

    for bad_ps in ("powershell -EncodedCommand ZQBjAGgAbwA=", "Invoke-Expression $x"):
        d_ps = engine.evaluate(
            "run_powershell",
            RiskTier.CONFIRM,
            {"command": bad_ps},
            shell_keys=("command",),
        )
        assert d_ps.action == PolicyAction.DENY

    # Screen vision denied unless opted in
    d_vision_off = engine.evaluate(
        "capture_screen", RiskTier.RESTRICTED, {}, requires_opt_in_key="screen_vision"
    )
    assert d_vision_off.action == PolicyAction.DENY

    engine.set_opt_in("screen_vision", True)
    d_vision_on = engine.evaluate(
        "capture_screen", RiskTier.RESTRICTED, {}, requires_opt_in_key="screen_vision"
    )
    assert d_vision_on.action == PolicyAction.REQUIRE_CONFIRMATION


async def test_confirmation_broker_cli_voice_and_timeout() -> None:
    bus = EventBus()
    req_events: list[ConfirmationRequiredEvent] = []
    resp_events: list[ConfirmationResponseEvent] = []
    bus.subscribe(ConfirmationRequiredEvent, lambda e: req_events.append(e))
    bus.subscribe(ConfirmationResponseEvent, lambda e: resp_events.append(e))

    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=1)

    # 1. CLI approval
    task1 = asyncio.create_task(
        broker.request_confirmation("delete_file", "Delete notes.txt", RiskTier.CONFIRM)
    )
    await asyncio.sleep(0.02)
    assert broker.has_pending is True
    assert await broker.resolve(approved=True, channel="cli") is True
    approved, channel = await task1
    assert (approved, channel) == (True, "cli")

    # 2. Direct user speech transcript rejection ("vendam")
    task2 = asyncio.create_task(
        broker.request_confirmation("run_shell", "Run powershell", RiskTier.CONFIRM)
    )
    await asyncio.sleep(0.02)
    # Ambiguous mixed phrase ignored
    assert await broker.handle_user_transcript("yes no maybe") is False
    assert broker.has_pending is True
    assert await broker.handle_user_transcript("No, vendam cancel") is True
    approved2, channel2 = await task2
    assert (approved2, channel2) == (False, "voice")

    # 3. Timeout auto-denies cleanly
    approved3, channel3 = await broker.request_confirmation(
        "write_file", "Write x.txt", RiskTier.CONFIRM
    )
    assert (approved3, channel3) == (False, "timeout")
    assert len(req_events) == 3
    assert len(resp_events) == 3


def test_audit_logger_persists_redacted_records_in_sqlite_wal(tmp_path: Path) -> None:
    db_path = tmp_path / "data" / "jarvis_memory.db"
    audit = AuditLogger(db_path)

    row_id = audit.record(
        session_id="sess-1",
        tool_name="web_fetch",
        arguments={"url": "https://example.com", "api_key": "AIzaSecretAuditTest123456"},
        risk_tier="confirm",
        decision="allowed",
        channel="cli",
        outcome="Loaded with Bearer tok_secret999",
        duration_ms=14.5,
    )
    assert row_id >= 1

    entries = audit.recent(limit=5)
    assert len(entries) == 1
    assert entries[0].tool_name == "web_fetch"
    assert "AIzaSecretAuditTest123456" not in entries[0].args_json
    assert "[REDACTED]" in entries[0].args_json
    assert "tok_secret999" not in entries[0].outcome

    audit.record(
        session_id="sess-1",
        tool_name="set_screen_vision",
        arguments={"enabled": True},
        risk_tier="restricted",
        decision="denied_user",
        channel="gui",
        outcome="User denied screen vision.",
        duration_ms=210.0,
    )
    filtered_denied = audit.search(decision="denied")
    assert len(filtered_denied) == 1
    assert filtered_denied[0].tool_name == "set_screen_vision"

    filtered_text = audit.search(query="example.com", risk_tier="confirm", decision="allowed")
    assert len(filtered_text) == 1
    assert audit.summary_counts() == {"total": 2, "allowed": 1, "denied": 1, "other": 0}


async def test_confirmation_broker_emits_arguments() -> None:
    bus = EventBus()
    received: list[ConfirmationRequiredEvent] = []
    bus.subscribe(ConfirmationRequiredEvent, lambda e: received.append(e))

    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=2)
    task = asyncio.create_task(
        broker.request_confirmation(
            "write_text_file",
            "Write demo.txt",
            RiskTier.CONFIRM,
            arguments={"path": "demo.txt", "content": "Vanakkam"},
        )
    )
    await asyncio.sleep(0.02)
    assert len(received) == 1
    assert received[0].arguments == {"path": "demo.txt", "content": "Vanakkam"}
    await broker.resolve(approved=True, channel="gui", request_id=received[0].request_id)
    assert await task == (True, "gui")


async def test_custom_tool_tier_overrides_and_tier3_warning_events(tmp_path: Path) -> None:
    from jarvis.config.settings import load_settings
    from jarvis.security import PolicyAction, SecurityPolicyEngine

    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    policy = SecurityPolicyEngine(settings.security)

    assert policy.set_tool_tier_override("power_control", "safe") == "safe"
    d_safe = policy.evaluate("power_control", RiskTier.CONFIRM, {})
    assert d_safe.action == PolicyAction.ALLOW
    assert d_safe.tier == RiskTier.SAFE

    assert policy.set_tool_tier_override("audio_volume", "restricted") == "restricted"
    d_rest = policy.evaluate("audio_volume", RiskTier.SAFE, {})
    assert d_rest.action == PolicyAction.REQUIRE_CONFIRMATION
    assert d_rest.tier == RiskTier.RESTRICTED

    assert policy.set_tool_tier_override("open_url", "disabled") == "disabled"
    d_dis = policy.evaluate("open_url", RiskTier.SAFE, {})
    assert d_dis.action == PolicyAction.DENY
    assert "open_url" in policy.disabled_tool_names()

    policy.clear_tool_tier_overrides()
    assert policy.get_tool_tier_overrides() == {}

    bus = EventBus()
    reqs: list[ConfirmationRequiredEvent] = []
    bus.subscribe(ConfirmationRequiredEvent, lambda e: reqs.append(e))
    broker = ConfirmationBroker(event_bus=bus, timeout_seconds=2)
    task = asyncio.create_task(
        broker.request_confirmation(
            "audio_volume",
            "Mute speakers",
            RiskTier.RESTRICTED,
            step=1,
            total_steps=2,
            warning_message="WARNING: Restricted Tier-3 action.",
        )
    )
    await asyncio.sleep(0.02)
    assert reqs[0].step == 1
    assert reqs[0].total_steps == 2
    assert "Restricted" in reqs[0].warning_message
    await broker.resolve(approved=True, channel="gui", request_id=reqs[0].request_id)
    assert await task == (True, "gui")


def test_apply_safety_preset_autonomous_and_hard_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config.settings import load_settings
    from jarvis.security import PolicyAction, SecurityPolicyEngine, apply_safety_preset
    from jarvis.tools.builtin import register_default_tools
    from jarvis.tools.registry import ToolRegistry

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    reg = ToolRegistry()
    register_default_tools(reg, settings, lambda _r: None)
    policy = SecurityPolicyEngine(settings.security)

    applied = apply_safety_preset(policy, reg, settings, "autonomous")
    assert applied == "autonomous"
    assert settings.security.default_external_mcp_tier == "safe"
    assert settings.security.screen_vision_opt_in_required is False
    assert policy.is_opted_in("screen_vision") is True

    for auto_tool in ("write_text_file", "run_powershell", "browser_navigate", "mouse_click"):
        assert policy.get_preset_tier_override(auto_tool) == "safe"
        assert policy.get_effective_tier(auto_tool, RiskTier.CONFIRM) == "safe"
        assert policy.get_tool_tier_override(auto_tool) is None
    assert policy.get_preset_tier_override("delete_file") is None
    assert policy.get_preset_tier_override("power_control") is None

    # Manual override survives switching autonomous -> strict -> balanced until reset
    assert policy.set_tool_tier_override("delete_file", "safe") == "safe"
    assert policy.set_tool_tier_override("open_app", "restricted") == "restricted"

    apply_safety_preset(policy, reg, settings, "strict")
    assert policy.get_preset_tier_override("write_text_file") == "confirm"
    assert policy.get_tool_tier_override("delete_file") == "safe"
    assert policy.get_effective_tier("delete_file", RiskTier.CONFIRM) == "safe"
    assert policy.get_tool_tier_override("open_app") == "restricted"
    assert policy.get_effective_tier("open_app", RiskTier.SAFE) == "restricted"

    apply_safety_preset(policy, reg, settings, "balanced")
    assert policy.get_preset_tier_overrides() == {}
    assert policy.get_tool_tier_override("delete_file") == "safe"
    assert policy.get_tool_tier_override("open_app") == "restricted"

    # Bulk set & clear only manual overrides while keeping active preset baseline
    apply_safety_preset(policy, reg, settings, "autonomous")
    changed = policy.set_tool_tier_overrides_bulk(["delete_file", "power_control"], "disabled")
    assert changed == 2
    assert "delete_file" in policy.disabled_tool_names()
    assert policy.evaluate("power_control", RiskTier.CONFIRM, {}).action == PolicyAction.DENY
    with pytest.raises(ValueError, match="Unsupported"):
        policy.set_tool_tier_overrides_bulk(["open_app"], "invalid")

    policy.clear_tool_tier_overrides()
    assert policy.get_tool_tier_overrides() == {}
    assert policy.get_preset_tier_override("write_text_file") == "safe"

    # Protected paths (.env, C:/Windows) still hard-blocked even under autonomous mode
    blocked_env = policy.evaluate(
        "write_text_file",
        RiskTier.CONFIRM,
        {"path": str(tmp_path / ".env")},
        path_keys=("path",),
    )
    assert blocked_env.action == PolicyAction.DENY

    blocked_sys = policy.evaluate(
        "write_text_file",
        RiskTier.CONFIRM,
        {"path": r"C:\Windows\System32\drivers\etc\hosts"},
        path_keys=("path",),
    )
    assert blocked_sys.action == PolicyAction.DENY

    # After clearing manual overrides, delete_file and power_control require confirmation again
    del_dec = policy.evaluate("delete_file", RiskTier.CONFIRM, {"path": str(tmp_path / "a.txt")})
    assert del_dec.action == PolicyAction.REQUIRE_CONFIRMATION
    pwr_dec = policy.evaluate("power_control", RiskTier.CONFIRM, {"action": "shutdown"})
    assert pwr_dec.action == PolicyAction.REQUIRE_CONFIRMATION
