"""3-layer persistent local memory package (Working, SQLite FTS5, ONNX Semantic)."""

from jarvis.memory.consolidation import (
    ConsolidationPayload,
    ExtractedFact,
    MemoryConsolidator,
)
from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import (
    FastEmbedder,
    OnnxMultilingualEmbedder,
    TextEmbedder,
    pack_embedding,
    unpack_embedding,
)
from jarvis.memory.memory_manager import MemoryManager
from jarvis.memory.profile_store import ProfileFact, ProfileHistoryEntry, ProfileStore
from jarvis.memory.semantic_store import (
    EpisodeRecord,
    MemoryMatch,
    SemanticMemoryStore,
    build_safe_fts_query,
)
from jarvis.memory.working_memory import WorkingMemory, WorkingTurn

__all__ = [
    "ConsolidationPayload",
    "EpisodeRecord",
    "ExtractedFact",
    "FastEmbedder",
    "MemoryConsolidator",
    "MemoryDatabase",
    "MemoryManager",
    "MemoryMatch",
    "OnnxMultilingualEmbedder",
    "ProfileFact",
    "ProfileHistoryEntry",
    "ProfileStore",
    "SemanticMemoryStore",
    "TextEmbedder",
    "WorkingMemory",
    "WorkingTurn",
    "build_safe_fts_query",
    "pack_embedding",
    "unpack_embedding",
    "utc_now_iso",
]
