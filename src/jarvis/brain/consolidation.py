"""Backward-compatible re-export for end-of-session memory consolidation."""

from jarvis.memory.consolidation import (
    ClientFactory,
    ConsolidationPayload,
    ExtractedFact,
    HttpClientFactory,
    MemoryConsolidator,
)

__all__ = [
    "ClientFactory",
    "ConsolidationPayload",
    "ExtractedFact",
    "HttpClientFactory",
    "MemoryConsolidator",
]
