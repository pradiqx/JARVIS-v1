"""Built-in local RAG search & document workspace management tools."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult, frame_untrusted_external_text

if TYPE_CHECKING:
    from jarvis.rag.workspace import RagWorkspaceManager


class RagSearchArgs(BaseModel):
    """Arguments for semantic + keyword search across indexed local documents."""

    query: str = Field(
        min_length=1,
        max_length=500,
        description=(
            "Question or keywords to search inside indexed documents (English/Tamil/Tanglish)."
        ),
    )
    limit: int = Field(default=5, ge=1, le=20)
    doc_filter: str | None = Field(
        default=None,
        description="Optional filename or path substring filter (e.g., 'report.pdf').",
    )


class RagSearchTool(BaseTool):
    """Search indexed local workspace documents and return cited excerpts."""

    name = "rag_search"
    description = (
        "Search locally indexed PDF, Word, Excel, Markdown, CSV, and code documents "
        "with hybrid keyword + semantic ranking and return cited snippets."
    )
    risk_tier = RiskTier.SAFE
    args_schema = RagSearchArgs
    untrusted_external_output = True

    def __init__(self, rag_manager: RagWorkspaceManager) -> None:
        self._rag = rag_manager

    async def execute(self, args: RagSearchArgs) -> ToolResult:
        matches = await self._rag.search(
            args.query,
            limit=args.limit,
            doc_filter=args.doc_filter,
        )
        rows = [
            {
                "chunk_id": m.chunk_id,
                "doc_id": m.doc_id,
                "filename": m.filename,
                "section": m.section_label,
                "page": m.page_number,
                "path": m.path,
                "score": m.score,
                "citation": m.citation,
                "content": frame_untrusted_external_text(
                    m.text,
                    source=f"doc:{m.filename}:{m.section_label}",
                ),
            }
            for m in matches
        ]
        return ToolResult(
            success=True,
            data={
                "query": args.query,
                "count": len(rows),
                "matches": rows,
                "citation_note": "Cite exact filenames and page/section references from matches.",
            },
        )


class ManageDocumentsArgs(BaseModel):
    """Arguments for listing, indexing, re-indexing, or removing local RAG documents."""

    action: Literal["list", "status", "index_path", "reindex_all", "remove"]
    path: str | None = Field(
        default=None,
        description="File or folder path to index when action='index_path'.",
    )
    doc_id_or_name: str | None = Field(
        default=None,
        description="Document numeric ID, filename, or full path when action='remove'.",
    )
    recursive: bool = True
    force: bool = False


class ManageDocumentsTool(BaseTool):
    """Inspect, index, incrementally refresh, or remove documents in the RAG workspace."""

    name = "manage_documents"
    description = (
        "List indexed workspace documents, inspect RAG status, re-index modified files, "
        "or add/remove local files and folders (Tier-2 confirmation for index/remove)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ManageDocumentsArgs
    timeout_seconds = 60.0

    def __init__(self, rag_manager: RagWorkspaceManager) -> None:
        self._rag = rag_manager

    def effective_risk_tier(self, args: ManageDocumentsArgs) -> RiskTier:
        if args.action in {"index_path", "remove"}:
            return RiskTier.CONFIRM
        return RiskTier.SAFE

    def extra_path_values(self, args: ManageDocumentsArgs) -> Sequence[str]:
        if args.action == "index_path" and args.path:
            return (args.path,)
        return ()

    def validate_safety(self, args: ManageDocumentsArgs) -> str | None:
        if args.action == "index_path" and not (args.path or "").strip():
            return "Provide a file or folder path when action='index_path'."
        if args.action == "remove" and not (args.doc_id_or_name or args.path or "").strip():
            return "Provide doc_id_or_name or path when action='remove'."
        return None

    async def execute(self, args: ManageDocumentsArgs) -> ToolResult:
        if args.action in {"list", "status"}:
            stats = self._rag.stats()
            docs = self._rag.list_documents(limit=100)
            payload_docs: list[dict[str, Any]] = [
                {
                    "id": d.id,
                    "filename": d.filename,
                    "path": d.path,
                    "ext": d.ext,
                    "chunk_count": d.chunk_count,
                    "status": d.status,
                    "error_message": d.error_message,
                    "indexed_at_utc": d.indexed_at_utc,
                }
                for d in docs
            ]
            return ToolResult(
                success=True,
                data={
                    "doc_count": stats["doc_count"],
                    "chunk_count": stats["chunk_count"],
                    "documents": payload_docs,
                },
            )

        if args.action == "index_path":
            raw_target = (args.path or "").strip()
            try:
                summary = await self._rag.index_path(
                    Path(raw_target),
                    recursive=args.recursive,
                    force=args.force,
                )
            except (PermissionError, FileNotFoundError, RuntimeError) as exc:
                return ToolResult(success=False, error=str(exc))
            return ToolResult(
                success=True,
                data={
                    "path": raw_target,
                    "indexed_count": summary.indexed_count,
                    "unchanged_count": summary.unchanged_count,
                    "skipped_count": summary.skipped_count,
                    "failed_count": summary.failed_count,
                    "total_chunks": summary.total_chunks,
                    "errors": list(summary.errors),
                },
            )

        if args.action == "reindex_all":
            summary = await self._rag.reindex_all(force=args.force)
            return ToolResult(
                success=True,
                data={
                    "indexed_count": summary.indexed_count,
                    "unchanged_count": summary.unchanged_count,
                    "skipped_count": summary.skipped_count,
                    "failed_count": summary.failed_count,
                    "total_chunks": summary.total_chunks,
                    "errors": list(summary.errors),
                },
            )

        target = (args.doc_id_or_name or args.path or "").strip()
        outcome = await self._rag.remove_document(target)
        if not outcome.get("removed"):
            return ToolResult(
                success=False,
                error=str(outcome.get("error") or f"Could not remove '{target}'."),
            )
        return ToolResult(success=True, data=outcome)


__all__ = [
    "ManageDocumentsArgs",
    "ManageDocumentsTool",
    "RagSearchArgs",
    "RagSearchTool",
]
