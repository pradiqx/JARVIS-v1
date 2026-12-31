"""Abstract brain interface, tool call payloads, and turn telemetry."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jarvis.tools.base import ToolCallPayload, ToolResultPayload

AudioChunkCallback = Callable[[bytes], None]
TurnMetricsCallback = Callable[["TurnMetrics"], None]
ToolCallCallback = Callable[[list[ToolCallPayload]], Awaitable[None] | None]
ResumptionCallback = Callable[[str, bool], None]
GoAwayCallback = Callable[[str | None], None]
DisconnectCallback = Callable[[str], Awaitable[None] | None]


@dataclass(frozen=True)
class TurnMetrics:
    """Latency, transcript, and token usage metrics captured for a conversational turn."""

    turn_index: int
    ttfa_ms: float | None
    user_transcript: str
    jarvis_transcript: str
    interrupted: bool = False
    language: str | None = None
    interaction_status: str | None = None
    prompt_tokens: int | None = None
    response_tokens: int | None = None
    total_tokens: int | None = None


class SessionEngine(ABC):
    """Abstract bidirectional streaming brain backend (Gemini Live or local fallback)."""

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Return True while an active session is connected and ready."""

    @abstractmethod
    def set_audio_callback(self, callback: AudioChunkCallback | None) -> None:
        """Register a synchronous callback receiving 24 kHz 16-bit LE mono PCM output."""

    @abstractmethod
    def set_turn_metrics_callback(self, callback: TurnMetricsCallback | None) -> None:
        """Register a callback invoked when a turn completes or is interrupted."""

    @abstractmethod
    def set_tool_call_callback(self, callback: ToolCallCallback | None) -> None:
        """Register a callback invoked when the model emits function calls."""

    @abstractmethod
    def set_session_resumption_callback(self, callback: ResumptionCallback | None) -> None:
        """Register a callback receiving updated session resumption handles."""

    @abstractmethod
    def set_go_away_callback(self, callback: GoAwayCallback | None) -> None:
        """Register a callback notified when the server requests connection rotation."""

    @abstractmethod
    def set_disconnect_callback(self, callback: DisconnectCallback | None) -> None:
        """Register a callback notified on unexpected remote WebSocket termination."""

    @abstractmethod
    async def connect(
        self,
        system_instruction: str,
        tools: list[Any] | None = None,
        resume_handle: str | None = None,
    ) -> None:
        """Open a bidirectional streaming session."""

    @abstractmethod
    async def send_audio(self, pcm_16khz: bytes) -> None:
        """Stream a 16 kHz 16-bit LE mono PCM input chunk."""

    @abstractmethod
    async def send_video_frame(self, jpeg_bytes: bytes) -> None:
        """Stream a JPEG frame for multimodal vision (unused until Inch 10)."""

    @abstractmethod
    async def send_text(self, text: str) -> None:
        """Send a text utterance inside the active live session."""

    async def send_system_cue(self, text: str) -> None:
        """Inject a system alert cue without emitting a user transcript event."""
        await self.send_text(text)

    @abstractmethod
    async def send_audio_end(self) -> None:
        """Flush buffered audio input to signal end of speech stream."""

    @abstractmethod
    async def send_tool_responses(self, responses: list[ToolResultPayload]) -> None:
        """Return tool execution results back to the active session."""

    @abstractmethod
    async def update_context(
        self,
        system_instruction: str | None = None,
        tools: list[Any] | None = None,
    ) -> None:
        """Dynamically update system instruction and/or tools mid-session."""

    @abstractmethod
    async def cancel_active_turn(self) -> None:
        """Immediately suppress active output playback for manual barge-in."""

    @abstractmethod
    async def disconnect(self) -> None:
        """Close the streaming session and release network resources."""
