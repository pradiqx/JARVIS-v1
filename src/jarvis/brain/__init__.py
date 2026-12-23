"""AI brain interfaces, Gemini Live client, session lifecycle, voices, and prompts."""

from jarvis.brain.base import (
    AudioChunkCallback,
    DisconnectCallback,
    GoAwayCallback,
    ResumptionCallback,
    SessionEngine,
    ToolCallCallback,
    ToolCallPayload,
    ToolResultPayload,
    TurnMetrics,
    TurnMetricsCallback,
)
from jarvis.brain.consolidation import (
    ConsolidationPayload,
    ExtractedFact,
    MemoryConsolidator,
)
from jarvis.brain.gemini_live import GeminiLiveEngine
from jarvis.brain.offline_fallback import (
    AutoLocalSTTBackend,
    LocalSTTBackend,
    LocalTTSBackend,
    OfflineFallbackEngine,
    WindowsSapiSTTBackend,
    WindowsSapiTTSBackend,
    pcm16_to_wav_bytes,
    select_sapi_voice,
)
from jarvis.brain.prompts import build_minimal_system_instruction, build_system_instruction
from jarvis.brain.session_manager import SessionManager, build_enter_sleep_tool
from jarvis.brain.voices import VoiceInfo, format_voices_table, list_prebuilt_voices

__all__ = [
    "AudioChunkCallback",
    "AutoLocalSTTBackend",
    "ConsolidationPayload",
    "DisconnectCallback",
    "ExtractedFact",
    "GeminiLiveEngine",
    "GoAwayCallback",
    "LocalSTTBackend",
    "LocalTTSBackend",
    "MemoryConsolidator",
    "OfflineFallbackEngine",
    "ResumptionCallback",
    "SessionEngine",
    "SessionManager",
    "ToolCallCallback",
    "ToolCallPayload",
    "ToolResultPayload",
    "TurnMetrics",
    "TurnMetricsCallback",
    "VoiceInfo",
    "WindowsSapiSTTBackend",
    "WindowsSapiTTSBackend",
    "build_enter_sleep_tool",
    "build_minimal_system_instruction",
    "build_system_instruction",
    "format_voices_table",
    "list_prebuilt_voices",
    "pcm16_to_wav_bytes",
    "select_sapi_voice",
]
