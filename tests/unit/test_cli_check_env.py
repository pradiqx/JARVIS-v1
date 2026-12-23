"""Unit tests for the CLI entry point and --check-env diagnostics."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.main import format_env_report, main, run_env_check


def test_check_env_smoke_and_secret_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_secret = "AIzaFakeCliKey999999999"
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", fake_secret)

    exit_code = main(["--check-env"])
    captured = capsys.readouterr().out

    assert exit_code == 0
    assert "EventBus smoke  : OK" in captured
    assert "GEMINI_API_KEY  : SET (redacted)" in captured
    assert "ollama          :" in captured
    assert fake_secret not in captured


def test_check_env_reports_ollama_status_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    from jarvis.config.settings import load_settings
    from jarvis.main import _probe_ollama_status

    def _ok_get(*_args: object, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})

    monkeypatch.setattr(httpx, "get", _ok_get)
    reachable, ready = _probe_ollama_status("http://127.0.0.1:11434", "qwen2.5:3b")
    assert (reachable, ready) == (True, True)

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    report = run_env_check(settings=settings)
    if report.ollama_found:
        assert "daemon OK, qwen2.5:3b ready" in format_env_report(report)


def test_run_env_check_reports_missing_key_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    from jarvis.config.settings import load_settings

    settings = load_settings(env_file=tmp_path / ".env")
    report = run_env_check(settings=settings)
    formatted = format_env_report(report)

    assert report.gemini_key_set is False
    assert report.gemini_key_source == "missing"
    assert "GEMINI_API_KEY  : MISSING" in formatted


def test_check_env_reports_dotenv_conflict_without_leaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config.settings import load_settings

    dotenv_secret = "AIzaDotenvPreferredSecret99"
    stale_os_secret = "AIzaStaleOsEnvSecret11"
    env_file = tmp_path / ".env"
    env_file.write_text(f"GEMINI_API_KEY={dotenv_secret}\n", encoding="utf-8")

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", stale_os_secret)

    settings = load_settings(env_file=env_file, anchor_caches=False)
    report = run_env_check(settings=settings)
    formatted = format_env_report(report)

    assert report.gemini_key_set is True
    assert report.gemini_key_source == "dotenv"
    assert report.gemini_key_conflict is True
    assert "SET (redacted) [.env; overrides differing os_env]" in formatted
    assert dotenv_secret not in formatted
    assert stale_os_secret not in formatted
