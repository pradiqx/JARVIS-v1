"""Unit tests for MemoryConsolidator (gemini-4-hydrogen + local Ollama fallback)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from jarvis.brain.consolidation import MemoryConsolidator
from jarvis.config.settings import load_settings


class _FakeResponse:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeAsyncModels:
    def __init__(self, response_text: str | None = None, error: Exception | None = None) -> None:
        self._text = response_text
        self._error = error
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return _FakeResponse(self._text or "")


class _FakeClient:
    def __init__(self, models: _FakeAsyncModels) -> None:
        class _Aio:
            def __init__(self, m):
                self.models = m

        self.aio = _Aio(models)


async def test_consolidator_extracts_structured_json_via_gemini_4_hydrogen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeConsolidateKey123")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    models = _FakeAsyncModels(
        response_text=(
            "```json\n"
            '{"episode_summary": "User shared their name and preferred Tamil responses.", '
            '"topics": ["profile", "language"], '
            '"facts": [{"category": "personal", "key": "user_name", '
            '"value": "Pradeep", "confidence": 0.95}]}\n'
            "```"
        )
    )
    consolidator = MemoryConsolidator(
        settings,
        client_factory=lambda _k, _v: _FakeClient(models),
    )

    payload, backend = await consolidator.extract("User: My name is Pradeep.\nJARVIS: Noted Sir!")
    assert backend == "gemini"
    assert payload is not None
    assert payload.facts[0].key == "user_name"
    assert payload.facts[0].value == "Pradeep"
    assert models.calls[0]["model"] == "gemini-4-hydrogen"
    cfg = models.calls[0]["config"]
    assert cfg.safety_settings is not None
    assert len(cfg.safety_settings) == 5


async def test_consolidator_falls_back_to_ollama_when_gemini_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeConsolidateKey123")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    failing_models = _FakeAsyncModels(error=RuntimeError("offline"))

    def _ollama_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/api/chat")
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": (
                        '{"episode_summary": "Discussed Chennai coffee spots.", '
                        '"topics": ["chennai", "coffee"], '
                        '"facts": [{"category": "interest", "key": "favorite_drink", '
                        '"value": "Filter Coffee", "confidence": 0.88}, '
                        '{"category": "personal_info", "key": "city", '
                        '"value": "Chennai", "confidence": 0.9}]}'
                    )
                }
            },
        )

    consolidator = MemoryConsolidator(
        settings,
        client_factory=lambda _k, _v: _FakeClient(failing_models),
        http_client_factory=lambda t: httpx.AsyncClient(
            transport=httpx.MockTransport(_ollama_handler), timeout=t
        ),
    )

    payload, backend = await consolidator.extract("User: Filter coffee super.\nJARVIS: Aama Sir!")
    assert backend == "ollama"
    assert payload is not None
    assert payload.episode_summary == "Discussed Chennai coffee spots."
    assert payload.facts[0].category == "preference"

    # When prefer_offline=True, Gemini is skipped completely and Ollama runs directly
    before_gemini_calls = len(failing_models.calls)
    payload_off, backend_off = await consolidator.extract(
        "User: Offline test.\nJARVIS: Done Sir.", prefer_offline=True
    )
    assert backend_off == "ollama"
    assert payload_off is not None
    assert len(failing_models.calls) == before_gemini_calls
    assert payload.facts[0].value == "Filter Coffee"
    assert payload.facts[1].category == "personal"
