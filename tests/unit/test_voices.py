"""Unit tests for prebuilt voice discovery, pagination, and filtering."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from jarvis.brain.voices import format_voices_table, list_prebuilt_voices
from jarvis.config.settings import load_settings


@dataclass
class _FakeVoice:
    id: str
    display_name: str
    language_code: str
    gender: str
    accent: str
    persona: str
    description: str


@dataclass
class _FakeListResponse:
    voices: list[_FakeVoice]
    next_page_token: str | None = None


class _FakeVoicesResource:
    def __init__(self, pages: dict[str | None, _FakeListResponse]) -> None:
        self._pages = pages
        self.calls: list[dict[str, Any]] = []

    def list(self, **kwargs: Any) -> _FakeListResponse:
        self.calls.append(kwargs)
        token = kwargs.get("page_token")
        return self._pages[token]


class _FakeClient:
    def __init__(self, pages: dict[str | None, _FakeListResponse]) -> None:
        self.voices = _FakeVoicesResource(pages)


def test_list_prebuilt_voices_paginates_and_filters(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeVoicesKey12345")
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    pages = {
        None: _FakeListResponse(
            voices=[
                _FakeVoice(
                    id="en-in-concierge-11",
                    display_name="Concierge 11",
                    language_code="en-IN",
                    gender="male",
                    accent="Indian English",
                    persona="EA",
                    description="Direct and helpful",
                )
            ],
            next_page_token="page-2",
        ),
        "page-2": _FakeListResponse(
            voices=[
                _FakeVoice(
                    id="ta-in-techagent-2",
                    display_name="Tech Advisor 2",
                    language_code="ta-IN",
                    gender="male",
                    accent="Tamil",
                    persona="Tech Advisor",
                    description="Cool, confident, and collaborative.",
                ),
                _FakeVoice(
                    id="ta-in-concierge-1",
                    display_name="Concierge 1",
                    language_code="ta-IN",
                    gender="female",
                    accent="Tamil",
                    persona="EA",
                    description="Warm and clear.",
                ),
            ],
            next_page_token=None,
        ),
    }
    fake_client = _FakeClient(pages)

    tamil_voices = list_prebuilt_voices(
        settings,
        language_filter="ta-IN",
        query="confident",
        client_factory=lambda _k, _v: fake_client,
    )
    assert [v.voice_id for v in tamil_voices] == ["ta-in-techagent-2"]
    assert fake_client.voices.calls[0]["type_"] == ["prebuilt"]

    table = format_voices_table(tamil_voices)
    assert "ta-in-techagent-2" in table
    assert "ta-IN" in table
