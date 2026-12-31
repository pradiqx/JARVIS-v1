"""Unified 3-layer memory facade coordinating working, profile, semantic, and consolidation."""

from __future__ import annotations

import asyncio
import inspect
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import MemoryConflictEvent, MemoryUpdatedEvent
from jarvis.memory.consolidation import ConsolidationPayload, MemoryConsolidator
from jarvis.memory.db import MemoryDatabase, utc_now_iso
from jarvis.memory.embeddings import OnnxMultilingualEmbedder, TextEmbedder
from jarvis.memory.profile_store import ProfileFact, ProfileHistoryEntry, ProfileStore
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
        self._semantic = SemanticMemoryStore(self._db, embedder=self._embedder)
        self._profile = ProfileStore(
            self._db,
            embedder=self._embedder,
            on_change=self._semantic.invalidate_vector_cache,
        )
        self._consolidator = consolidator or MemoryConsolidator(settings)
        self._consolidate_lock = asyncio.Lock()

    @property
    def db(self) -> MemoryDatabase:
        """Expose underlying SQLite database manager."""
        return self._db

    @property
    def embedder(self) -> TextEmbedder:
        """Expose shared multilingual embedding backend."""
        return self._embedder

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
        rollover_min = max(6, min(12, self._settings.memory.working_memory_max_turns // 2))
        batch = self._working.consume_rollover_batch(min_turns=rollover_min)
        if batch:
            await self._consolidate_rollover_batch(batch)
        return True

    async def _check_and_emit_conflict(
        self, *, key: str, category: str, new_value: str, confidence: float
    ) -> None:
        if self._bus is None or confidence < 0.6:
            return
        existing = await asyncio.to_thread(self._profile.get_fact, key)
        if existing is None or existing.confidence < 0.75:
            return
        if existing.value.strip().lower() == new_value.strip().lower():
            return
        await self._bus.publish(
            MemoryConflictEvent(
                key=existing.key,
                category=category,
                old_value=existing.value,
                new_value=new_value,
                old_confidence=existing.confidence,
                new_confidence=confidence,
                source="memory.manager",
            )
        )

    async def _consolidate_rollover_batch(self, turns: list[Any]) -> None:
        """Micro-consolidate turns evicted from WorkingMemory without clearing active session."""
        if self.incognito or len(turns) < 2:
            return
        async with self._consolidate_lock:
            transcript = self._working.format_turns(turns)
            payload, backend = await self._run_consolidator(transcript, prefer_offline=False)
            if payload is None:
                return
            saved = 0
            for fact in payload.facts:
                if fact.confidence < 0.6:
                    continue
                await self._check_and_emit_conflict(
                    key=fact.key,
                    category=fact.category,
                    new_value=fact.value,
                    confidence=fact.confidence,
                )
                await asyncio.to_thread(
                    self._profile.upsert_fact,
                    key=fact.key,
                    value=fact.value,
                    category=fact.category,
                    confidence=fact.confidence,
                    source=f"rollover:{backend}",
                )
                saved += 1
            if payload.episode_summary.strip():
                await asyncio.to_thread(
                    self._semantic.add_episode,
                    session_id=self._working.session_id,
                    summary=payload.episode_summary,
                    topics=payload.topics,
                    turn_count=len(turns),
                    started_at_utc=turns[0].timestamp_utc,
                    ended_at_utc=turns[-1].timestamp_utc,
                )
                saved += 1
            if saved:
                await self._emit_updated("consolidate", saved)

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
        await self._check_and_emit_conflict(
            key=key, category=category, new_value=value, confidence=confidence
        )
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

    @staticmethod
    def _fact_salience_score(fact: ProfileFact, now_epoch: float) -> float:
        cat_bonus = 0.15 if fact.category in {"preference", "identity", "routine"} else 0.0
        age_days = 0.0
        try:
            dt = datetime.fromisoformat(fact.updated_at_utc.replace("Z", "+00:00"))
            age_days = max(0.0, (now_epoch - dt.timestamp()) / 86400.0)
        except Exception:
            age_days = 7.0
        recency = 1.0 / (1.0 + age_days / 30.0)
        return float(fact.confidence) * recency + cat_bonus

    def build_session_context(self) -> str:
        """Build salience- and recency-ranked pre-session memory context."""
        sections: list[str] = []
        max_facts = int(self._settings.memory.max_context_facts)
        if max_facts > 0:
            pool = self._profile.list_facts(limit=max(max_facts * 3, 50))
            if pool:
                now_ts = datetime.now(UTC).timestamp()
                ranked = sorted(
                    pool,
                    key=lambda f: (self._fact_salience_score(f, now_ts), f.id),
                    reverse=True,
                )[:max_facts]
                profile_txt = "\n".join(
                    f"- [{f.category}] {f.key}: {f.value}" for f in ranked
                )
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

    def list_fact_history(
        self, *, key: str | None = None, limit: int = 30
    ) -> list[ProfileHistoryEntry]:
        """Return profile fact revision history ordered newest-first."""
        return self._profile.list_history(key=key, limit=limit)

    async def revert_fact_history(self, history_id: int) -> ProfileFact | None:
        """Restore a profile fact to an earlier revision from profile_history."""
        if self.incognito:
            return None
        restored = await asyncio.to_thread(self._profile.revert_history, history_id)
        if restored is not None:
            await self._emit_updated("update", 1)
        return restored

    async def export_backup(self, target_path: Path) -> dict[str, Any]:
        """Export durable profile facts, episodes, and revision history to JSON."""
        facts = await asyncio.to_thread(self._profile.list_facts, limit=5000)
        episodes = await asyncio.to_thread(self._semantic.list_recent_episodes, limit=5000)
        history = await asyncio.to_thread(self._profile.list_history, limit=5000)
        payload = {
            "version": 1,
            "exported_at_utc": utc_now_iso(),
            "facts": [f.to_dict() for f in facts],
            "episodes": [e.to_dict() for e in episodes],
            "history": [h.to_dict() for h in history],
        }

        def _write() -> None:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = target_path.with_name(f".{target_path.name}.tmp")
            tmp.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            tmp.replace(target_path)

        await asyncio.to_thread(_write)
        return {
            "path": str(target_path),
            "facts": len(facts),
            "episodes": len(episodes),
            "history": len(history),
        }

    async def import_backup(self, source_path: Path) -> dict[str, int]:
        """Import facts and non-duplicate episodes from a JSON backup cleanly."""
        if self.incognito:
            raise RuntimeError("Cannot import memory backup while Incognito Mode is enabled.")
        raw_text = await asyncio.to_thread(source_path.read_text, encoding="utf-8")
        payload = json.loads(raw_text)
        if not isinstance(payload, dict):
            raise ValueError("Invalid memory backup JSON format.")

        facts_imported = 0
        episodes_imported = 0
        for item in payload.get("facts") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            value = str(item.get("value") or "").strip()
            if not key or not value:
                continue
            await asyncio.to_thread(
                self._profile.upsert_fact,
                key=key,
                value=value,
                category=str(item.get("category") or "general"),
                confidence=float(item.get("confidence", 1.0)),
                source=str(item.get("source") or "backup_import"),
            )
            facts_imported += 1

        existing_sessions = {
            (ep.session_id, ep.summary)
            for ep in await asyncio.to_thread(self._semantic.list_recent_episodes, limit=5000)
        }
        for ep in payload.get("episodes") or []:
            if not isinstance(ep, dict):
                continue
            session_id = str(ep.get("session_id") or "").strip() or "imported"
            summary = " ".join(str(ep.get("summary") or "").split()).strip()
            if not summary or (session_id, summary) in existing_sessions:
                continue
            topics = ep.get("topics") if isinstance(ep.get("topics"), list) else []
            await asyncio.to_thread(
                self._semantic.add_episode,
                session_id=session_id,
                summary=summary,
                topics=[str(t) for t in topics],
                turn_count=int(ep.get("turn_count") or 0),
                started_at_utc=ep.get("created_at_utc"),
                ended_at_utc=ep.get("created_at_utc"),
            )
            existing_sessions.add((session_id, summary))
            episodes_imported += 1

        total = facts_imported + episodes_imported
        if total:
            await self._emit_updated("update", total)
        return {"facts_imported": facts_imported, "episodes_imported": episodes_imported}

    async def _run_consolidator(
        self, transcript: str, *, prefer_offline: bool
    ) -> tuple[ConsolidationPayload | None, str]:
        extract_fn = self._consolidator.extract
        params = inspect.signature(extract_fn).parameters
        if "prefer_offline" in params or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        ):
            return await extract_fn(transcript, prefer_offline=prefer_offline)
        return await extract_fn(transcript)

    async def consolidate_session(
        self,
        *,
        prefer_offline: bool = False,
    ) -> ConsolidationPayload | None:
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

            payload, backend = await self._run_consolidator(
                transcript, prefer_offline=prefer_offline
            )
            if payload is None:
                return None

            saved_count = 0
            for fact in payload.facts:
                if fact.confidence < 0.6:
                    continue
                await self._check_and_emit_conflict(
                    key=fact.key,
                    category=fact.category,
                    new_value=fact.value,
                    confidence=fact.confidence,
                )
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
