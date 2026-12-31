"""Unified security preset definitions shared across SessionManager, Web HUD, and Native App."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from jarvis.security.tiers import RiskTier

if TYPE_CHECKING:
    from jarvis.config.settings import JarvisSettings
    from jarvis.security.confirmation import ConfirmationBroker
    from jarvis.security.policy_engine import SecurityPolicyEngine
    from jarvis.tools.registry import ToolRegistry

STRICT_CONFIRM_TOOLS: frozenset[str] = frozenset(
    {
        "open_app",
        "open_url",
        "focus_app",
        "close_app",
        "audio_volume",
        "screen_brightness",
        "media_control",
        "remember_fact",
        "forget_memory",
        "manage_workflows",
        "manage_documents",
        "manage_notes_tasks",
        "clipboard",
        "delete_file",
    }
)

DESTRUCTIVE_PROTECTED_TOOLS: frozenset[str] = frozenset(
    {
        "delete_file",
        "delete_to_recycle_bin",
        "power_control",
    }
)

AUTONOMOUS_SAFE_TOOLS: frozenset[str] = frozenset(
    {
        "open_app",
        "open_url",
        "focus_app",
        "close_app",
        "audio_volume",
        "screen_brightness",
        "media_control",
        "write_text_file",
        "move_copy_file",
        "organize_folder",
        "clipboard",
        "run_powershell",
        "office_bridge",
        "manage_workflows",
        "manage_documents",
        "read_screen_text",
        "mouse_click",
        "type_text",
        "press_hotkey",
        "scroll_screen",
        "control_ui_element",
        "browser_tabs",
        "browser_navigate",
        "browser_act",
        "set_screen_vision",
    }
)


def apply_safety_preset(
    policy_engine: SecurityPolicyEngine,
    registry: ToolRegistry,
    settings: JarvisSettings,
    preset: str,
    *,
    broker: ConfirmationBroker | None = None,
) -> str:
    """Apply Strict / Balanced / Autonomous preset consistently without lowering hard rails."""
    normalized = str(preset or "balanced").strip().lower()
    if normalized not in {"strict", "balanced", "autonomous"}:
        normalized = "balanced"

    settings.web.safety_preset = normalized  # type: ignore[assignment]
    preset_overrides: dict[str, str] = {}
    tools = registry.list_tools()

    if normalized == "strict":
        for tool in tools:
            if tool.risk_tier == RiskTier.RESTRICTED:
                continue
            if (
                tool.risk_tier == RiskTier.CONFIRM
                or tool.name in STRICT_CONFIRM_TOOLS
                or getattr(tool, "untrusted_external_output", False)
            ):
                preset_overrides[tool.name] = "confirm"
        settings.security.default_external_mcp_tier = "restricted"
        settings.security.screen_vision_opt_in_required = True
        settings.security.confirmation_timeout_seconds = 45
        policy_engine.set_opt_in("screen_vision", False)
    elif normalized == "autonomous":
        for tool in tools:
            if tool.name in DESTRUCTIVE_PROTECTED_TOOLS:
                continue
            if tool.name in AUTONOMOUS_SAFE_TOOLS:
                preset_overrides[tool.name] = "safe"
        settings.security.default_external_mcp_tier = "safe"
        settings.security.screen_vision_opt_in_required = False
        settings.security.confirmation_timeout_seconds = 30
        policy_engine.set_opt_in("screen_vision", True)
    else:
        settings.security.default_external_mcp_tier = "confirm"
        settings.security.screen_vision_opt_in_required = True
        settings.security.confirmation_timeout_seconds = 30
        policy_engine.set_opt_in("screen_vision", False)

    # Keep manual user overrides untouched across preset switches.
    policy_engine.set_preset_tier_overrides(preset_overrides)

    if broker is not None:
        broker._timeout_seconds = int(settings.security.confirmation_timeout_seconds)

    return normalized


async def apply_safety_preset_for_manager(mgr: Any, preset: str) -> str:
    """Apply preset onto a SessionManager and hot-reload tool schemas."""
    applied = apply_safety_preset(
        mgr.policy_engine,
        mgr.tool_registry,
        mgr.settings,
        preset,
        broker=mgr.confirmation_broker,
    )
    await mgr.refresh_tools()
    return applied


__all__ = [
    "AUTONOMOUS_SAFE_TOOLS",
    "DESTRUCTIVE_PROTECTED_TOOLS",
    "STRICT_CONFIRM_TOOLS",
    "apply_safety_preset",
    "apply_safety_preset_for_manager",
]
