"""Local RAG Document Workspace (pure-Python extractors, SQLite WAL v3, hybrid RRF)."""

from jarvis.rag.extractors import (
    SUPPORTED_DOC_EXTENSIONS,
    TEXT_EXTENSIONS,
    DocumentChunkDraft,
    ExtractedSection,
    ExtractionError,
    chunk_sections,
    extract_document_sections,
    is_supported_doc,
)
from jarvis.rag.store import RagChunkMatch, RagDocumentRecord, RagStore
from jarvis.rag.workspace import IndexSummary, RagWorkspaceManager

__all__ = [
    "DocumentChunkDraft",
    "ExtractedSection",
    "ExtractionError",
    "IndexSummary",
    "RagChunkMatch",
    "RagDocumentRecord",
    "RagStore",
    "RagWorkspaceManager",
    "SUPPORTED_DOC_EXTENSIONS",
    "TEXT_EXTENSIONS",
    "chunk_sections",
    "extract_document_sections",
    "is_supported_doc",
]
