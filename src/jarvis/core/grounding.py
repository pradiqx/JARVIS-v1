"""Deterministic runtime grounding, temperature presets, and claim-vs-tool verification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from jarvis.core.native_accel import rs_module

VerificationStatus = Literal["", "verified", "unverified", "action_failed"]

_GROUNDING_TEMPERATURES: dict[str, float] = {
    "strict": 0.0,
    "balanced": 0.2,
    "creative": 0.7,
}

# English & Tanglish concrete action-completion phrases.
_ACTION_CLAIM_RE = re.compile(
    r"\b("
    r"i(?:'ve| have)?\s+(?:sent|emailed|deleted|removed|trashed|created|scheduled|updated|"
    r"saved|written|wrote|moved|copied|organized|opened|closed|launched|turned\s+(?:on|off)|"
    r"set|added|completed|marked|archived|booked|downloaded|uploaded|enabled|disabled|"
    r"installed|uninstalled|restarted|locked|muted|unmuted)|"
    r"email\s+(?:is\s+|has\s+been\s+)?sent|"
    r"file\s+(?:is\s+|has\s+been\s+)?(?:deleted|saved|created|moved|copied)|"
    r"(?:event|meeting|reminder|alarm|timer|task)\s+(?:is\s+|has\s+been\s+)?"
    r"(?:created|scheduled|added|set|deleted|updated|completed)|"
    r"done[!.,]?\s+(?:sent|deleted|saved|created|updated|opened|closed|scheduled)|"
    r"anuppitten|anupiten|delete\s+pannitten|save\s+pannitten|open\s+pannitten|"
    r"close\s+pannitten|create\s+pannitten|schedule\s+pannitten|set\s+pannitten|"
    r"update\s+pannitten|remove\s+pannitten"
    r")\b",
    flags=re.IGNORECASE,
)

# Phrases acknowledging failure/inability so honest refusals aren't flagged as contradictions.
_FAILURE_ACK_RE = re.compile(
    r"\b("
    r"fail(?:ed|ure)?|could(?:n't| not)|can(?:n't|not)|unable|error|denied|blocked|"
    r"skipped|timed\s+out|not\s+(?:approved|sent|deleted|saved|created|found|available|"
    r"connected|verified|executed)|didn't|did\s+not|wasn't|was\s+not|no\s+permission|"
    r"mudiyala|mudiyadhu|aagala|pannala|anuppala|theriyadhu|unavailable"
    r")\b",
    flags=re.IGNORECASE,
)


def grounding_temperature(mode: str | None) -> float:
    """Return decoding temperature for the configured grounding mode."""
    key = (mode or "strict").strip().lower()
    return _GROUNDING_TEMPERATURES.get(key, 0.0)


@dataclass
class TurnToolOutcome:
    """Tracks actual tool execution outcomes within a single conversational turn."""

    succeeded_tools: list[str] = field(default_factory=list)
    failed_tools: list[tuple[str, str]] = field(default_factory=list)
    denied_tools: list[str] = field(default_factory=list)

    def reset(self) -> None:
        self.succeeded_tools.clear()
        self.failed_tools.clear()
        self.denied_tools.clear()

    def record(self, tool_name: str, response: dict[str, Any] | None) -> None:
        """Record a normalized ToolResultPayload.response dict."""
        resp = response if isinstance(response, dict) else {}
        name = str(tool_name or "tool")
        if resp.get("success") is True:
            self.succeeded_tools.append(name)
            return
        if resp.get("approved") is False or resp.get("blocked_by_policy") is True:
            self.denied_tools.append(name)
            return
        err = str(resp.get("error") or "").strip()
        if err or resp.get("success") is False:
            self.failed_tools.append((name, err[:200] or "failed"))
        else:
            self.succeeded_tools.append(name)

    @property
    def had_any_tool(self) -> bool:
        return bool(self.succeeded_tools or self.failed_tools or self.denied_tools)

    @property
    def had_failure(self) -> bool:
        return bool(self.failed_tools or self.denied_tools)


@dataclass(frozen=True)
class GroundingVerdict:
    """Result of checking a model reply against the turn's actual tool outcomes."""

    status: VerificationStatus
    contradiction: bool
    correction_note: str = ""


def verify_reply_against_tools(
    reply_text: str,
    outcomes: TurnToolOutcome,
) -> GroundingVerdict:
    """Verify claimed actions against real tool outcomes observed in the same turn."""
    clean = (reply_text or "").strip()
    if not clean:
        return GroundingVerdict(status="", contradiction=False)

    rs = rs_module()
    if rs is not None:
        try:
            claims_action = bool(rs.has_action_claim_fast(clean))
            acks_failure = bool(rs.has_failure_ack_fast(clean))
        except OSError:
            claims_action = bool(_ACTION_CLAIM_RE.search(clean))
            acks_failure = bool(_FAILURE_ACK_RE.search(clean))
    else:
        claims_action = bool(_ACTION_CLAIM_RE.search(clean))
        acks_failure = bool(_FAILURE_ACK_RE.search(clean))

    # 1. Turn had failed or denied tools
    if outcomes.had_failure:
        failed_desc: list[str] = [
            f"{name} ({reason})" for name, reason in outcomes.failed_tools
        ]
        failed_desc.extend(f"{name} (denied/blocked)" for name in outcomes.denied_tools)
        summary = ", ".join(failed_desc)
        if claims_action and not acks_failure:
            return GroundingVerdict(
                status="action_failed",
                contradiction=True,
                correction_note=(
                    f"Grounding check: tool action did NOT succeed — {summary}. "
                    "Do not assume the action was completed."
                ),
            )
        if not outcomes.succeeded_tools:
            return GroundingVerdict(
                status="action_failed",
                contradiction=False,
                correction_note=f"Tool failed or blocked: {summary}.",
            )
        return GroundingVerdict(
            status="action_failed",
            contradiction=False,
            correction_note=f"Partial failure: {summary}.",
        )

    # 2. One or more tools succeeded cleanly and nothing failed
    if outcomes.succeeded_tools:
        return GroundingVerdict(status="verified", contradiction=False)

    # 3. No tools ran at all, yet model claims to have performed a concrete action
    if claims_action and not acks_failure:
        return GroundingVerdict(
            status="unverified",
            contradiction=True,
            correction_note=(
                "Grounding check: reply claimed an action was completed, "
                "but no tool executed in this turn."
            ),
        )

    return GroundingVerdict(status="", contradiction=False)


def build_retry_correction_prompt(verdict: GroundingVerdict) -> str:
    """Build a crisp transient system instruction for Offline Mode's single retry."""
    return (
        f"FACTUAL CORRECTION REQUIRED: {verdict.correction_note} "
        "Rewrite your answer honestly using ONLY verified tool results from this turn. "
        "If the action failed, was denied, or no tool was executed, state that directly "
        "and never claim it succeeded."
    )


__all__ = [
    "GroundingVerdict",
    "TurnToolOutcome",
    "VerificationStatus",
    "build_retry_correction_prompt",
    "grounding_temperature",
    "verify_reply_against_tools",
]
