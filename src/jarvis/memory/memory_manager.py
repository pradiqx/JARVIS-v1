"""Unified 3-layer memory facade coordinating working, profile, semantic, and consolidation."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import MemoryUpdatedEvent
from jarvis.memory.consolidation import ConsolidationPayload, MemoryConsolidator
from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import OnnxMultilingualEmbedder, TextEmbedder
from jarvis.memory.profile_store import ProfileFact, ProfileStore
from jarvis.memory.semantic_store import EpisodeRecord, MemoryMatch, SemanticMemoryStore
from jarvis.memory.working_memory import WorkingMemory

logger = get_logger("jarvis.memory.manager")


class MemoryManager:
    """Coordinates Layer 1-3 local memory, Incognito privacy, and sleep consolidation."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        event_bus: EventBus | None = None,
        embedder: TextEmbedder | None = None,
        consolidator: MemoryConsolidator | None = None,
    ) -> None:
        self._settings = settings
        self._bus = event_bus
        self._db = MemoryDatabase(settings.db_path)
        self._embedder: TextEmbedder = embedder or OnnxMultilingualEmbedder(
            model_name=settings.memory.embedding_model,
            cache_dir=settings.cache_path / "fastembed",
            enabled=settings.memory.enable_embeddings,
        )
        self._working = WorkingMemory(
            max_turns=settings.memory.working_memory_max_turns,
            incognito=settings.memory.incognito_default,
        )
        self._profile = ProfileStore(self._db, embedder=self._embedder)
        self._semantic = SemanticMemoryStore(self._db, embedder=self._embedder)
        self._consolidator = consolidator or MemoryConsolidator(settings)
        self._consolidate_lock = asyncio.Lock()

    @property
    def db(self) -> MemoryDatabase:
        """Expose underlying SQLite database manager."""
        return self._db

    @property
    def working(self) -> WorkingMemory:
        """Expose Layer-1 working memory buffer."""
        return self._working

    @property
    def profile(self) -> ProfileStore:
        """Expose Layer-2 user profile store."""
        return self._profile

    @property
    def semantic(self) -> SemanticMemoryStore:
        """Expose Layer-2/3 hybrid FTS5 + vector memory store."""
        return self._semantic

    @property
    def incognito(self) -> bool:
        """Return True when read-only Incognito privacy mode is active."""
        return self._working.incognito

    async def set_incognito(self, enabled: bool) -> bool:
        """Toggle read-only Incognito mode and notify subscribers."""
        self._working.incognito = bool(enabled)
        if self._bus is not None:
            await self._bus.publish(
                MemoryUpdatedEvent(operation="update", count=0, source="memory.manager")
            )
        logger.info("memory_incognito_changed", incognito=self._working.incognito)
        return self._working.incognito

    async def _emit_updated(
        self, operation: Literal["add", "update", "delete", "consolidate"], count: int
    ) -> None:
        if self._bus is not None:
            await self._bus.publish(
                MemoryUpdatedEvent(operation=operation, count=count, source="memory.manager")
            )

    async def record_turn(
        self,
        *,
        speaker: Literal["user", "jarvis"],
        text: str,
        language: str | None = None,
    ) -> bool:
        """Record turn in WorkingMemory and persist to SQLite unless Incognito is active."""
        turn, should_persist = self._working.add_turn(speaker=speaker, text=text, language=language)
        if turn is None or not should_persist:
            return False
        await asyncio.to_thread(
            self._semantic.add_turn,
            session_id=self._working.session_id,
            speaker=turn.speaker,
            text=turn.text,
            language=turn.language,
            created_at_utc=turn.timestamp_utc,
        )
        return True

    async def remember_fact(
        self,
        *,
        key: str,
        value: str,
        category: str = "general",
        confidence: float = 1.0,
        source: str = "explicit",
    ) -> ProfileFact | None:
        """Save or update a durable user fact (refuses cleanly in Incognito mode)."""
        if self.incognito:
            return None
        fact = await asyncio.to_thread(
            self._profile.upsert_fact,
            key=key,
            value=value,
            category=category,
            confidence=confidence,
            source=source,
        )
        await self._emit_updated("add", 1)
        return fact

    async def recall(
        self,
        query: str,
        *,
        limit: int = 6,
        include_turns: bool = True,
    ) -> list[MemoryMatch]:
        """Search persistent memory using hybrid FTS5 BM25 + vector cosine RRF."""
        return await asyncio.to_thread(
            self._semantic.hybrid_search,
            query,
            limit=limit,
            include_turns=include_turns,
        )

    async def forget(
        self,
        *,
        query: str | None = None,
        memory_id: int | None = None,
        kind: Literal["auto", "profile", "episode", "turn"] = "auto",
    ) -> dict[str, Any]:
        """Delete a targeted profile fact, episode, or turn by ID or specific query."""
        if memory_id is not None:
            if kind == "auto":
                return {
                    "deleted_count": 0,
                    "error": (
                        "Specify kind='profile', kind='episode', or kind='turn' "
                        "when deleting by memory_id."
                    ),
                }
            if kind == "profile":
                deleted = await asyncio.to_thread(self._profile.delete_by_id, memory_id)
            elif kind == "episode":
                deleted = await asyncio.to_thread(self._semantic.delete_episode, memory_id)
            else:
                deleted = await asyncio.to_thread(self._semantic.delete_turn, memory_id)
            if deleted:
                await self._emit_updated("delete", 1)
            return {
                "deleted_count": 1 if deleted else 0,
                "deleted_items": [{"kind": kind, "id": memory_id}] if deleted else [],
            }

        clean_q = (query or "").strip()
        if not clean_q:
            return {"deleted_count": 0, "error": "Provide either memory_id or a specific query."}

        # Prefer exact profile key match first
        exact_fact = await asyncio.to_thread(self._profile.get_fact, clean_q)
        if exact_fact is not None and kind in {"auto", "profile"}:
            await asyncio.to_thread(self._profile.delete_by_id, exact_fact.id)
            await self._emit_updated("delete", 1)
            return {
                "deleted_count": 1,
                "deleted_items": [{"kind": "profile", "id": exact_fact.id, "key": exact_fact.key}],
            }

        matches = await asyncio.to_thread(
            self._semantic.hybrid_search, clean_q, limit=3, include_turns=False
        )
        deleted_items: list[dict[str, Any]] = []
        for match in matches:
            if kind != "auto" and match.source_type != kind:
                continue
            if match.source_type == "profile":
                if await asyncio.to_thread(self._profile.delete_by_id, match.record_id):
                    deleted_items.append(
                        {"kind": "profile", "id": match.record_id, "text": match.text}
                    )
                    break
            elif match.source_type == "episode" and await asyncio.to_thread(
                self._semantic.delete_episode, match.record_id
            ):
                deleted_items.append({"kind": "episode", "id": match.record_id, "text": match.text})
                break

        if deleted_items:
            await self._emit_updated("delete", len(deleted_items))
        return {"deleted_count": len(deleted_items), "deleted_items": deleted_items}

    def build_session_context(self) -> str:
        """Build compact pre-session memory context from profile and recent episodes."""
        sections: list[str] = []
        profile_txt = self._profile.format_summary(limit=self._settings.memory.max_context_facts)
        if profile_txt:
            sections.append(f"Known user facts & preferences:\n{profile_txt}")
        episodes_txt = self._semantic.format_episodes_summary(
            limit=self._settings.memory.max_context_episodes
        )
        if episodes_txt:
            sections.append(f"Recent session summaries:\n{episodes_txt}")
        if self.incognito:
            sections.append("Privacy notice: Incognito Mode is currently ON (read-only).")
        return "\n\n".join(sections)

    def list_overview(
        self, *, max_facts: int = 20, max_episodes: int = 5
    ) -> tuple[list[ProfileFact], list[EpisodeRecord]]:
        """Return recent profile facts and episodes for inspection UI/CLI."""
        return (
            self._profile.list_facts(limit=max_facts),
            self._semantic.list_recent_episodes(limit=max_episodes),
        )

    async def consolidate_session(self) -> ConsolidationPayload | None:
        """Extract facts & episode summary from current WorkingMemory and persist on sleep/exit."""
        async with self._consolidate_lock:
            if self.incognito or self._working.turn_count < 2:
                self._working.reset_session()
                return None

            session_id = self._working.session_id
            started_at = self._working.started_at_utc
            ended_at = utc_now_iso()
            turn_count = self._working.turn_count
            transcript = self._working.format_transcript()
            self._working.reset_session()

            payload, backend = await self._consolidator.extract(transcript)
            if payload is None:
                return None

            saved_count = 0
            for fact in payload.facts:
                if fact.confidence < 0.6:
                    continue
                await asyncio.to_thread(
                    self._profile.upsert_fact,
                    key=fact.key,
                    value=fact.value,
                    category=fact.category,
                    confidence=fact.confidence,
                    source=f"consolidation:{backend}",
                )
                saved_count += 1

            await asyncio.to_thread(
                self._semantic.add_episode,
                session_id=session_id,
                summary=payload.episode_summary,
                topics=payload.topics,
                turn_count=turn_count,
                started_at_utc=started_at,
                ended_at_utc=ended_at,
            )
            saved_count += 1
            await self._emit_updated("consolidate", saved_count)
            logger.info(
                "memory_session_consolidated",
                session_id=session_id,
                backend=backend,
                facts_saved=saved_count - 1,
            )
            return payload
