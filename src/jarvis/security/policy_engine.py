"""3-tier security policy evaluator for tool invocations."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from jarvis.config.settings import SecurityPolicyConfig
from jarvis.security.path_guard import PathGuard
from jarvis.security.tiers import PolicyAction, PolicyDecision, RiskTier


class SecurityPolicyEngine:
    """Evaluates tool risk tier, filesystem paths, shell patterns, and opt-in toggles."""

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

    @property
    def path_guard(self) -> PathGuard:
        """Return underlying PathGuard."""
        return self._path_guard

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
            path_candidates.extend(str(item) for item in items)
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

        if requires_opt_in_key and not self.is_opted_in(requires_opt_in_key):
            return PolicyDecision(
                action=PolicyAction.DENY,
                tier=RiskTier.RESTRICTED,
                reason=f"Capability '{requires_opt_in_key}' is disabled; opt-in required first.",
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

        # Tier-3 restricted tools with opt-in still require explicit confirmation.
        return PolicyDecision(
            action=PolicyAction.REQUIRE_CONFIRMATION,
            tier=RiskTier.RESTRICTED,
            reason="Restricted Tier-3 action requires explicit confirmation.",
            summary=display_summary,
        )
