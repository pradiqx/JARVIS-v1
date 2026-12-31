"""End-of-session memory consolidation (gemini-4-hydrogen with local Ollama fallback)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from typing import Any, Literal

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel, Field, field_validator

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings
from jarvis.core.grounding import grounding_temperature
from jarvis.core.tanglish import tamil_to_tanglish

logger = get_logger("jarvis.memory.consolidation")

_CONSOLIDATION_SYSTEM_PROMPT = (
    "You extract durable long-term user memory from a personal assistant transcript "
    "(which may mix English, Tamil, and Tanglish).\n"
    "STRICT GROUNDING: Extract ONLY facts explicitly stated by the user in the transcript. "
    "NEVER infer, speculate, or invent unstated preferences, dates, names, or details.\n"
    "NEVER output Tamil Unicode script characters: write `episode_summary`, `topics`, and "
    "`facts[].value` in English or natural spoken Tanglish using plain English letters only.\n"
    "Return ONLY valid JSON matching the schema with:\n"
    "1. `episode_summary`: a concise 1-2 sentence summary of what happened in the session.\n"
    "2. `topics`: 1-5 short keyword tags.\n"
    "3. `facts`: durable user preferences, personal details, projects, or routines worth "
    "remembering long-term (skip transient greetings, small talk, or temporary timers). "
    "Use clean snake_case `key` names in English."
)


def _transliterate_payload(payload: ConsolidationPayload) -> ConsolidationPayload:
    """Convert any stray Tamil Unicode script in extracted memory fields to Tanglish."""
    return payload.model_copy(
        update={
            "episode_summary": tamil_to_tanglish(payload.episode_summary),
            "topics": [tamil_to_tanglish(t) for t in payload.topics],
            "facts": [
                f.model_copy(update={"value": tamil_to_tanglish(f.value)}) for f in payload.facts
            ],
        }
    )


class ExtractedFact(BaseModel):
    """Single durable fact extracted from a conversation session."""

    category: Literal["personal", "preference", "work", "routine", "general"] = "general"
    key: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=300)
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)

    @field_validator("category", mode="before")
    @classmethod
    def _normalize_category(cls, value: Any) -> str:
        raw = str(value or "general").strip().lower().replace("-", "_")
        if raw in {"personal", "preference", "work", "routine", "general"}:
            return raw
        if any(tok in raw for tok in ("person", "bio", "identity", "loc", "city", "family")):
            return "personal"
        if any(tok in raw for tok in ("pref", "like", "fav", "interest", "hobby", "food", "drink")):
            return "preference"
        if any(tok in raw for tok in ("work", "job", "project", "tech", "code", "career")):
            return "work"
        if any(tok in raw for tok in ("rout", "habit", "sched", "daily")):
            return "routine"
        return "general"


class ConsolidationPayload(BaseModel):
    """Structured JSON returned by Gemini 4 Hydrogen or local Ollama fallback."""

    episode_summary: str = Field(min_length=1, max_length=600)
    topics: list[str] = Field(default_factory=list)
    facts: list[ExtractedFact] = Field(default_factory=list)


ClientFactory = Callable[[str, str], Any]
HttpClientFactory = Callable[[float], httpx.AsyncClient]


def _default_genai_factory(api_key: str, api_version: str) -> genai.Client:
    return genai.Client(api_key=api_key, http_options={"api_version": api_version})


def _default_http_factory(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout))


def _strip_code_fences(raw_text: str) -> str:
    text = raw_text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
    return fence.group(1).strip() if fence else text


class MemoryConsolidator:
    """Extracts structured facts and episodic summaries on sleep or exit."""

    def __init__(
        self,
        settings: JarvisSettings,
        *,
        client_factory: ClientFactory | None = None,
        http_client_factory: HttpClientFactory | None = None,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory or _default_genai_factory
        self._http_factory = http_client_factory or _default_http_factory

    async def extract(
        self,
        transcript: str,
        *,
        prefer_offline: bool = False,
    ) -> tuple[ConsolidationPayload | None, str]:
        """Extract ConsolidationPayload via gemini-4-hydrogen, falling back to local Ollama."""
        clean = transcript.strip()
        if not clean:
            return None, "empty"

        timeout = float(self._settings.memory.consolidation_timeout_seconds)
        if (
            not prefer_offline
            and self._settings.has_gemini_api_key
            and self._settings.gemini_api_key is not None
        ):
            for attempt in range(2):
                try:
                    async with asyncio.timeout(timeout):
                        payload = await self._extract_via_gemini(clean)
                        return payload, "gemini"
                except Exception as exc:
                    err_txt = repr(exc)
                    is_transient = "503" in err_txt or "UNAVAILABLE" in err_txt
                    if attempt == 0 and is_transient:
                        logger.info("gemini_consolidation_retrying_transient", error=err_txt)
                        await asyncio.sleep(1.0)
                        continue
                    logger.warning("gemini_consolidation_failed_trying_ollama", error=err_txt)
                    break

        try:
            async with asyncio.timeout(max(timeout, 30.0)):
                payload = await self._extract_via_ollama(clean)
                return payload, "ollama"
        except Exception as exc:
            logger.warning("ollama_consolidation_failed", error=repr(exc))
            return None, "failed"

    async def _extract_via_gemini(self, transcript: str) -> ConsolidationPayload:
        if self._settings.gemini_api_key is None:
            raise RuntimeError("Gemini API key is missing for memory consolidation.")
        api_key = self._settings.gemini_api_key.get_secret_value().strip()
        client = self._client_factory(api_key, self._settings.brain.api_version)
        prompt = f"{_CONSOLIDATION_SYSTEM_PROMPT}\n\nTranscript:\n{transcript}"
        from jarvis.brain.gemini_live import build_gemini_safety_settings

        config_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "response_schema": ConsolidationPayload,
            "temperature": grounding_temperature(self._settings.brain.grounding_mode),
        }
        safety_settings = build_gemini_safety_settings(self._settings.brain.gemini_safety_mode)
        if safety_settings is not None:
            config_kwargs["safety_settings"] = safety_settings
        response = await client.aio.models.generate_content(
            model=self._settings.brain.consolidation_model,
            contents=prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise ValueError("Empty response from consolidation model.")
        return _transliterate_payload(
            ConsolidationPayload.model_validate_json(_strip_code_fences(raw_text))
        )

    async def _extract_via_ollama(self, transcript: str) -> ConsolidationPayload:
        base_url = self._settings.memory.ollama_base_url.rstrip("/")
        model = self._settings.memory.ollama_model
        http_timeout = max(float(self._settings.memory.consolidation_timeout_seconds), 30.0)
        schema_hint = json.dumps(
            {
                "episode_summary": "short 1-2 sentence summary",
                "topics": ["topic1"],
                "facts": [
                    {
                        "category": "preference",
                        "key": "snake_case_key",
                        "value": "concise fact value",
                        "confidence": 0.9,
                    }
                ],
            }
        )
        async with self._http_factory(http_timeout) as client:
            resp = await client.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "format": "json",
                    "options": {
                        "temperature": grounding_temperature(self._settings.brain.grounding_mode)
                    },
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                f"{_CONSOLIDATION_SYSTEM_PROMPT}\n"
                                f"Output JSON shape example: {schema_hint}"
                            ),
                        },
                        {"role": "user", "content": f"Transcript:\n{transcript}"},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        raw_content = ((data.get("message") or {}).get("content") or "").strip()
        if not raw_content:
            raise ValueError("Empty JSON response from Ollama consolidation.")
        return _transliterate_payload(
            ConsolidationPayload.model_validate_json(_strip_code_fences(raw_content))
        )
