"""Unit tests for the grounded Hybrid AI Feature Guide powering F1 / '?' in --app."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from jarvis.config.settings import load_settings
from jarvis.native_app.feature_guide import (
    FEATURE_CATALOG,
    answer_feature_question,
    context_label,
    rank_features,
    starter_questions_for,
)


def test_feature_catalog_entries_have_valid_tabs_and_starters() -> None:
    assert len(FEATURE_CATALOG) >= 20
    ids = [e.id for e in FEATURE_CATALOG]
    assert len(ids) == len(set(ids))
    for entry in FEATURE_CATALOG:
        assert 0 <= entry.tab_index <= 6
        assert entry.sub_tab_index >= 0
        assert entry.title.strip()
        assert entry.button_label.strip()

    assert "Action Tiers" in context_label(5, 1)
    assert len(starter_questions_for(5, 1)) == 3
    assert len(starter_questions_for(1, 2)) == 3


def test_rank_features_finds_action_tiers_telegram_and_uncensored_ollama() -> None:
    tier_hits = rank_features("where can I change action tiers to 1 or 2 or 3?")
    assert tier_hits[0].id == "action_tiers"
    assert (tier_hits[0].tab_index, tier_hits[0].sub_tab_index) == (5, 1)

    tg_hits = rank_features("how do I pair telegram bot on my phone?")
    assert tg_hits[0].id == "telegram_gateway"
    assert (tg_hits[0].tab_index, tg_hits[0].sub_tab_index) == (3, 5)

    uncensored_hits = rank_features("how do I run an uncensored ollama dolphin model?")
    assert uncensored_hits[0].id == "ai_tuning_uncensored"
    assert (uncensored_hits[0].tab_index, uncensored_hits[0].sub_tab_index) == (1, 2)


async def test_answer_feature_question_gemini_ollama_and_offline_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    # 1. Deterministic offline fallback (zero network)
    offline = await answer_feature_question(
        "change action tier to tier 1", settings, skip_network=True
    )
    assert offline["source"] == "Built-in Guide"
    assert "Action Tiers" in offline["answer"]
    assert offline["actions"][0]["tabIndex"] == 5
    assert offline["actions"][0]["subTabIndex"] == 1

    # 2. Ollama fallback when Gemini key missing
    def _ollama_ok(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/api/chat")
        return httpx.Response(
            200,
            json={"message": {"content": "Go to Security & Memory -> Action Tiers and click T1."}},
        )

    oll_res = await answer_feature_question(
        "how to set tier 1",
        settings,
        ollama_http_factory=lambda _t: httpx.AsyncClient(transport=httpx.MockTransport(_ollama_ok)),
    )
    assert oll_res["source"] == "Ollama"
    assert "Action Tiers" in oll_res["answer"]

    # 3. Gemini synthesis when key configured
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeGuideKey123456")
    settings_gem = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    class _FakeResp:
        text = "Open Security & Memory → Action Tiers and click the T1 pill."

    class _FakeModels:
        async def generate_content(self, **_kwargs):
            return _FakeResp()

    class _FakeClient:
        class _Aio:
            models = _FakeModels()

        aio = _Aio()

    gem_res = await answer_feature_question(
        "where are action tiers?",
        settings_gem,
        gemini_client_factory=lambda _k, _v: _FakeClient(),
    )
    assert gem_res["source"] == "Gemini"
    assert "T1" in gem_res["answer"]
