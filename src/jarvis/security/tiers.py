"""Risk tiers and policy decision contracts for JARVIS tools."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RiskTier(StrEnum):
    """3-tier risk classification for built-in tools, plugins, and MCP servers."""

    SAFE = "safe"
    CONFIRM = "confirm"
    RESTRICTED = "restricted"


class PolicyAction(StrEnum):
    """Outcome evaluated by SecurityPolicyEngine prior to tool execution."""

    ALLOW = "allow"
    REQUIRE_CONFIRMATION = "require_confirmation"
    DENY = "deny"


@dataclass(frozen=True)
class PolicyDecision:
    """Structured policy evaluation result for auditing and execution control."""

    action: PolicyAction
    tier: RiskTier
    reason: str
    summary: str = ""
