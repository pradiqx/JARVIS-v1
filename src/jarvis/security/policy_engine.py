"""3-tier security policy evaluator for tool invocations."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from jarvis.config.settings import SecurityPolicyConfig
from jarvis.security.path_guard import PathGuard
from jarvis.security.tiers import PolicyAction, PolicyDecision, RiskTier


class SecurityPolicyEngine:
    """Evaluates tool risk tier, custom overrides, filesystem paths, and opt-in toggles."""

    def __init__(
        self,
        policy: SecurityPolicyConfig,
        path_guard: PathGuard | None = None,
    ) -> None:
        self._policy = policy
        self._path_guard = path_guard or PathGuard(policy)
        self._blocked_shell_patterns = [
            " ".join(pat.lower().split()) for pat in policy.blocked_shell_patterns if pat.strip()
        ]
        self._opt_ins: dict[str, bool] = {
            "screen_vision": not policy.screen_vision_opt_in_required,
        }
        self._tool_tier_overrides: dict[str, str] = {
            str(k).strip(): str(v).strip().lower()
            for k, v in policy.tool_tier_overrides.items()
            if str(k).strip()
            and str(v).strip().lower() in {"safe", "confirm", "restricted", "disabled"}
        }

    @property
    def path_guard(self) -> PathGuard:
        """Return underlying PathGuard."""
        return self._path_guard

    def set_tool_tier_override(self, tool_name: str, tier: str | None) -> str | None:
        """Set/clear a per-tool tier override ('safe', 'confirm', 'restricted', 'disabled')."""
        clean_name = tool_name.strip()
        if not clean_name:
            raise ValueError("Tool name cannot be empty.")
        if tier is None or tier.strip().lower() == "default":
            self._tool_tier_overrides.pop(clean_name, None)
            self._policy.tool_tier_overrides.pop(clean_name, None)
            return None
        normalized = tier.strip().lower()
        if normalized not in {"safe", "confirm", "restricted", "disabled"}:
            raise ValueError(f"Unsupported tool risk tier override '{tier}'.")
        self._tool_tier_overrides[clean_name] = normalized
        self._policy.tool_tier_overrides[clean_name] = normalized  # type: ignore[assignment]
        return normalized

    def clear_tool_tier_overrides(self) -> None:
        """Reset all per-tool risk overrides back to built-in defaults."""
        self._tool_tier_overrides.clear()
        self._policy.tool_tier_overrides.clear()

    def get_tool_tier_override(self, tool_name: str) -> str | None:
        """Return custom tier override for `tool_name`, or None if using default."""
        return self._tool_tier_overrides.get(tool_name)

    def get_tool_tier_overrides(self) -> dict[str, str]:
        """Return shallow copy of all configured per-tool tier overrides."""
        return dict(self._tool_tier_overrides)

    def disabled_tool_names(self) -> set[str]:
        """Return set of tool names disabled by user PC control policy."""
        return {name for name, tier in self._tool_tier_overrides.items() if tier == "disabled"}

    def get_guardrails(self) -> dict[str, Any]:
        """Return current PathGuard roots, blocked paths, and shell denylist patterns."""
        return {
            "allowed_roots": list(self._policy.allowed_roots),
            "blocked_paths": list(self._policy.blocked_paths),
            "blocked_shell_patterns": list(self._policy.blocked_shell_patterns),
        }

    def update_guardrails(
        self,
        *,
        allowed_roots: Sequence[str] | None = None,
        blocked_paths: Sequence[str] | None = None,
        blocked_shell_patterns: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Live-update PathGuard paths and shell denylist patterns without restarting."""
        if allowed_roots is not None:
            self._policy.allowed_roots = [str(r).strip() for r in allowed_roots if str(r).strip()]
        if blocked_paths is not None:
            self._policy.blocked_paths = [str(b).strip() for b in blocked_paths if str(b).strip()]
        if blocked_shell_patterns is not None:
            self._policy.blocked_shell_patterns = [
                str(p).strip() for p in blocked_shell_patterns if str(p).strip()
            ]
            self._blocked_shell_patterns = [
                " ".join(pat.lower().split()) for pat in self._policy.blocked_shell_patterns
            ]
        self._policy._custom_guardrails_dirty = True
        self._path_guard.reload(self._policy)
        return self.get_guardrails()

    def set_opt_in(self, key: str, enabled: bool) -> None:
        """Enable or disable a restricted opt-in capability (e.g. 'screen_vision')."""
        self._opt_ins[key] = enabled

    def is_opted_in(self, key: str) -> bool:
        """Return True when the given opt-in toggle is enabled."""
        return self._opt_ins.get(key, False)

    def _matches_blocked_shell(self, command_text: str) -> str | None:
        normalized = re.sub(r"\s+", " ", command_text.lower()).strip()
        for pattern in self._blocked_shell_patterns:
            if pattern in normalized:
                return pattern
        return None

    def evaluate(
        self,
        tool_name: str,
        base_tier: RiskTier,
        arguments: Mapping[str, Any],
        path_keys: Sequence[str] = (),
        shell_keys: Sequence[str] = (),
        requires_opt_in_key: str | None = None,
        summary: str = "",
        extra_paths: Sequence[str] = (),
        custom_denial: str | None = None,
    ) -> PolicyDecision:
        """Evaluate whether a tool invocation may run, requires confirmation, or is denied."""
        display_summary = summary or f"Execute {tool_name}"

        if custom_denial:
            return PolicyDecision(
                action=PolicyAction.DENY,
                tier=RiskTier.RESTRICTED,
                reason=custom_denial,
                summary=display_summary,
            )

        path_candidates: list[str] = []
        for key in path_keys:
            if key not in arguments or arguments[key] is None:
                continue
            val = arguments[key]
            items = val if isinstance(val, (list, tuple)) else [val]
            path_candidates.extend(str(item) for item in items if str(item).strip())
        path_candidates.extend(str(item) for item in extra_paths if str(item).strip())

        for candidate in path_candidates:
            check = self._path_guard.check_path(candidate)
            if not check.allowed:
                return PolicyDecision(
                    action=PolicyAction.DENY,
                    tier=RiskTier.RESTRICTED,
                    reason=check.reason,
                    summary=display_summary,
                )

        for key in shell_keys:
            if key not in arguments or arguments[key] is None:
                continue
            cmd = str(arguments[key])
            matched = self._matches_blocked_shell(cmd)
            if matched is not None:
                return PolicyDecision(
                    action=PolicyAction.DENY,
                    tier=RiskTier.RESTRICTED,
                    reason=f"Command matches blocked pattern '{matched}'.",
                    summary=display_summary,
                )

        override = self._tool_tier_overrides.get(tool_name)
        if override == "disabled":
            return PolicyDecision(
                action=PolicyAction.DENY,
                tier=RiskTier.RESTRICTED,
                reason=f"Tool '{tool_name}' is disabled by user PC control policy.",
                summary=display_summary,
            )

        if requires_opt_in_key and override != "safe" and not self.is_opted_in(requires_opt_in_key):
            return PolicyDecision(
                action=PolicyAction.DENY,
                tier=RiskTier.RESTRICTED,
                reason=f"Capability '{requires_opt_in_key}' is disabled; opt-in required first.",
                summary=display_summary,
            )

        if override == "safe":
            return PolicyDecision(
                action=PolicyAction.ALLOW,
                tier=RiskTier.SAFE,
                reason="User-ranked Tier 1 (Always Allow).",
                summary=display_summary,
            )
        if override == "confirm":
            return PolicyDecision(
                action=PolicyAction.REQUIRE_CONFIRMATION,
                tier=RiskTier.CONFIRM,
                reason="User-ranked Tier 2 action requires 1x user confirmation.",
                summary=display_summary,
            )
        if override == "restricted":
            return PolicyDecision(
                action=PolicyAction.REQUIRE_CONFIRMATION,
                tier=RiskTier.RESTRICTED,
                reason="User-ranked Tier 3 action requires 2x confirmation with warning.",
                summary=display_summary,
            )

        if base_tier == RiskTier.SAFE:
            return PolicyDecision(
                action=PolicyAction.ALLOW,
                tier=RiskTier.SAFE,
                reason="Safe Tier-1 tool.",
                summary=display_summary,
            )

        if base_tier == RiskTier.CONFIRM:
            return PolicyDecision(
                action=PolicyAction.REQUIRE_CONFIRMATION,
                tier=RiskTier.CONFIRM,
                reason="Sensitive Tier-2 action requires user confirmation.",
                summary=display_summary,
            )

        # Tier-3 restricted tools with opt-in still require 2x explicit confirmation.
        return PolicyDecision(
            action=PolicyAction.REQUIRE_CONFIRMATION,
            tier=RiskTier.RESTRICTED,
            reason="Restricted Tier-3 action requires 2x confirmation with warning.",
            summary=display_summary,
        )
