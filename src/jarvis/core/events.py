"""Typed immutable event contracts shared across audio, brain, memory, tools, and GUI."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class AssistantState(StrEnum):
    """High-level lifecycle states for the JARVIS orchestrator."""

    SLEEPING = "sleeping"
    WAKING = "waking"
    LISTENING = "listening"
    THINKING_SPEAKING = "thinking_speaking"
    WARM_STANDBY = "warm_standby"
    OFFLINE_MODE = "offline_mode"
    ERROR = "error"


class BaseEvent(BaseModel):
    """Base contract for all events emitted onto the EventBus."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: uuid4().hex)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: str = "core"
    correlation_id: str | None = None


class SystemStartedEvent(BaseEvent):
    """Emitted once core subsystems finish startup."""

    version: str = "0.1.0"


class SystemShutdownEvent(BaseEvent):
    """Emitted when JARVIS begins graceful shutdown."""

    reason: str = "normal"


class SystemAlertEvent(BaseEvent):
    """Emitted for non-fatal warnings, connectivity changes, or errors."""

    level: Literal["info", "warning", "error"] = "info"
    message: str


class AssistantStateChangedEvent(BaseEvent):
    """Emitted on every lifecycle state transition."""

    previous: AssistantState
    current: AssistantState
    reason: str = ""


class AudioLevelEvent(BaseEvent):
    """Normalized RMS amplitude for GUI orb animation."""

    rms: float = Field(ge=0.0, le=1.0)
    direction: Literal["input", "output"]


class SpeechStartEvent(BaseEvent):
    """Emitted when local VAD detects human speech onset."""


class SpeechEndEvent(BaseEvent):
    """Emitted when local VAD detects end of utterance."""


class WakeWordDetectedEvent(BaseEvent):
    """Emitted when local wake-word engine detects wake phrase while sleeping."""

    phrase: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class TranscriptEvent(BaseEvent):
    """Streaming or finalized transcript line in English, Tamil, or Tanglish."""

    speaker: Literal["user", "jarvis", "system"]
    text: str
    language: str | None = None
    is_final: bool = True
    verification: Literal["", "verified", "unverified", "action_failed"] = ""


class InterruptPlaybackEvent(BaseEvent):
    """Signals immediate speaker buffer flush on user barge-in."""

    reason: str = "barge_in"


class ToolCallRequestedEvent(BaseEvent):
    """Emitted when the AI brain requests execution of a tool."""

    call_id: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    risk_tier: str = "safe"


class ConfirmationRequiredEvent(BaseEvent):
    """Emitted when a Tier-2 or Tier-3 action awaits explicit confirmation."""

    request_id: str
    tool_name: str
    summary: str
    risk_tier: str = "confirm"
    timeout_seconds: int = 30
    arguments: dict[str, Any] = Field(default_factory=dict)
    step: int = 1
    total_steps: int = 1
    warning_message: str = ""


class ConfirmationResponseEvent(BaseEvent):
    """Emitted when user approves, denies, or times out a confirmation request."""

    request_id: str
    approved: bool
    channel: Literal["voice", "gui", "cli", "telegram", "timeout"]


class ToolResultEvent(BaseEvent):
    """Emitted after tool execution completes or is blocked."""

    call_id: str
    tool_name: str
    success: bool
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class MemoryUpdatedEvent(BaseEvent):
    """Emitted when persistent memory changes so UI/caches stay synchronized."""

    operation: Literal["add", "update", "delete", "consolidate"]
    count: int = 1


class MemoryConflictEvent(BaseEvent):
    """Emitted when a high-confidence new fact contradicts an existing stored fact."""

    key: str
    category: str
    old_value: str
    new_value: str
    old_confidence: float
    new_confidence: float


class ReminderTriggeredEvent(BaseEvent):
    """Emitted when a local timer, alarm, or scheduled reminder expires."""

    alert_id: int
    kind: Literal["timer", "alarm", "reminder"]
    title: str
    fired_at: str


class ScreenVisionStatusEvent(BaseEvent):
    """Emitted when Tier-3 screen vision toggles on/off, changes target, or pauses."""

    enabled: bool
    streaming: bool
    target: str = "primary"
    reason: str = ""


class PluginsUpdatedEvent(BaseEvent):
    """Emitted when local plugins are scanned, toggled, re-tiered, or reloaded."""

    operation: Literal["scan", "enable", "disable", "reload", "tier_change"]
    plugin_id: str | None = None
    loaded_count: int = 0
    error: str | None = None


class MCPUpdatedEvent(BaseEvent):
    """Emitted when dynamic MCP server connections or configurations change."""

    operation: Literal[
        "scan",
        "add",
        "update",
        "remove",
        "enable",
        "disable",
        "reconnect",
        "tier_change",
        "error",
    ]
    server_id: str | None = None
    connected_count: int = 0
    tool_count: int = 0
    error: str | None = None


class ConnectorsUpdatedEvent(BaseEvent):
    """Emitted when Gallery presets, OAuth logins, or Custom REST connectors change."""

    operation: Literal[
        "scan",
        "enable",
        "disable",
        "add",
        "update",
        "remove",
        "oauth",
        "error",
    ]
    connector_id: str | None = None
    active_count: int = 0
    tool_count: int = 0
    error: str | None = None


class WorkflowUpdatedEvent(BaseEvent):
    """Emitted when workflow definitions change or execute."""

    operation: Literal[
        "scan",
        "add",
        "update",
        "enable",
        "disable",
        "remove",
        "run",
        "error",
    ]
    workflow_id: str | None = None
    enabled_count: int = 0
    error: str | None = None


class WorkflowTriggeredEvent(BaseEvent):
    """Emitted when a scheduled routine or proactive event workflow finishes a run."""

    workflow_id: str
    workflow_name: str
    trigger_source: str
    status: Literal["succeeded", "partial", "skipped_unattended", "failed"]
    summary: str = ""


class RagUpdatedEvent(BaseEvent):
    """Emitted when documents are indexed, reindexed, or removed from local RAG."""

    operation: Literal["scan", "index", "reindex", "remove", "error"]
    doc_count: int = 0
    chunk_count: int = 0
    path: str | None = None
    error: str | None = None
