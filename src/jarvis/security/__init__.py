"""3-tier security guardrails, PathGuard, confirmations, and SQLite audit logging."""

from jarvis.security.audit_logger import AuditEntry, AuditLogger, sanitize_arguments
from jarvis.security.confirmation import (
    ApprovalChannel,
    ConfirmationBroker,
    ResolutionChannel,
)
from jarvis.security.dpapi_secrets import DPAPISecretStore
from jarvis.security.path_guard import PathCheckResult, PathGuard
from jarvis.security.policy_engine import SecurityPolicyEngine
from jarvis.security.presets import (
    AUTONOMOUS_SAFE_TOOLS,
    DESTRUCTIVE_PROTECTED_TOOLS,
    STRICT_CONFIRM_TOOLS,
    apply_safety_preset,
    apply_safety_preset_for_manager,
)
from jarvis.security.tiers import PolicyAction, PolicyDecision, RiskTier

__all__ = [
    "AUTONOMOUS_SAFE_TOOLS",
    "DESTRUCTIVE_PROTECTED_TOOLS",
    "STRICT_CONFIRM_TOOLS",
    "ApprovalChannel",
    "AuditEntry",
    "AuditLogger",
    "ConfirmationBroker",
    "DPAPISecretStore",
    "PathCheckResult",
    "PathGuard",
    "PolicyAction",
    "PolicyDecision",
    "ResolutionChannel",
    "RiskTier",
    "SecurityPolicyEngine",
    "apply_safety_preset",
    "apply_safety_preset_for_manager",
    "sanitize_arguments",
]
