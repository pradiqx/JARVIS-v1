"""Canonical allowlist/denylist path verification resistant to traversal & symlinks."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from jarvis.config.settings import SecurityPolicyConfig

_PROTECTED_FILENAMES = frozenset(
    {
        ".env",
        "secrets.dpapi",
        "runtime_session.json",
        "security_policy.yaml",
        "mcp_servers.json",
        "connectors.json",
        "connectors_state.json",
        "workflows.json",
        "jarvis_memory.db",
        "jarvis_memory.db-wal",
        "jarvis_memory.db-shm",
    }
)
_PROTECTED_SUFFIXES = frozenset({".pem", ".key", ".pfx", ".p12", ".kdbx"})
_PROTECTED_DIRS = frozenset({".git", ".ssh", ".gnupg", ".venv", "browser_profile"})


def _norm_resolved(path: Path) -> Path:
    return Path(os.path.normcase(str(path)))


def _is_same_or_child(target: Path, parent: Path) -> bool:
    norm_t = _norm_resolved(target)
    norm_p = _norm_resolved(parent)
    return norm_t == norm_p or norm_p in norm_t.parents


@dataclass(frozen=True)
class PathCheckResult:
    """Result of validating a requested filesystem path against security policy."""

    allowed: bool
    resolved: Path | None
    reason: str


class PathGuard:
    """Enforces allowed_roots, blocked_paths, and internal secret/config protection."""

    def __init__(self, policy: SecurityPolicyConfig) -> None:
        self._policy = policy
        self._allowed_roots: list[Path] = []
        self._blocked_paths: list[Path] = []
        self.reload(policy)

    def reload(self, policy: SecurityPolicyConfig | None = None) -> None:
        """Recompile canonical allowed_roots & blocked_paths live without restarting."""
        if policy is not None:
            self._policy = policy
        self._allowed_roots = [
            Path(root).expanduser().resolve(strict=False)
            for root in self._policy.allowed_roots
            if str(root).strip()
        ]
        self._blocked_paths = [
            Path(blocked).expanduser().resolve(strict=False)
            for blocked in self._policy.blocked_paths
            if str(blocked).strip()
        ]

    @property
    def allowed_roots(self) -> list[str]:
        """Return configured allowed_roots strings."""
        return list(self._policy.allowed_roots)

    @property
    def blocked_paths(self) -> list[str]:
        """Return configured blocked_paths strings."""
        return list(self._policy.blocked_paths)

    def check_path(self, raw_path: str | Path) -> PathCheckResult:
        """Canonicalize raw_path and verify it stays strictly within safe boundaries."""
        text = str(raw_path).strip()
        if not text:
            return PathCheckResult(allowed=False, resolved=None, reason="Path is empty.")

        try:
            resolved = Path(text).expanduser().resolve(strict=False)
        except Exception as exc:
            return PathCheckResult(
                allowed=False, resolved=None, reason=f"Invalid path '{text}': {exc}"
            )

        lower_name = resolved.name.lower()
        if lower_name in _PROTECTED_FILENAMES or lower_name.startswith(".env."):
            return PathCheckResult(
                allowed=False,
                resolved=resolved,
                reason=f"Access to protected file '{resolved.name}' is blocked.",
            )

        if resolved.suffix.lower() in _PROTECTED_SUFFIXES:
            return PathCheckResult(
                allowed=False,
                resolved=resolved,
                reason=f"Access to sensitive credential/key file '{resolved.name}' is blocked.",
            )

        if any(part.lower() in _PROTECTED_DIRS for part in resolved.parts):
            return PathCheckResult(
                allowed=False,
                resolved=resolved,
                reason=f"Access inside protected directory in '{resolved}' is blocked.",
            )

        for blocked in self._blocked_paths:
            if _is_same_or_child(resolved, blocked):
                return PathCheckResult(
                    allowed=False,
                    resolved=resolved,
                    reason=f"Path '{resolved}' falls under blocked location '{blocked}'.",
                )

        if not self._allowed_roots:
            return PathCheckResult(
                allowed=False,
                resolved=resolved,
                reason="No allowed_roots configured in security policy.",
            )

        if not any(_is_same_or_child(resolved, root) for root in self._allowed_roots):
            return PathCheckResult(
                allowed=False,
                resolved=resolved,
                reason=f"Path '{resolved}' is outside allowed_roots.",
            )

        return PathCheckResult(allowed=True, resolved=resolved, reason="Path allowed.")
