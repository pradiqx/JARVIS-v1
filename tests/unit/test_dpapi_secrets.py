"""Unit tests for Inch 16 Windows DPAPI secret storage, settings loading, and CLI checks."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from jarvis.config.settings import describe_gemini_key_source, load_settings
from jarvis.main import format_env_report, run_env_check
from jarvis.security import DPAPISecretStore, PathGuard


def test_dpapi_secret_store_roundtrip_path_guard_and_settings_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    dpapi_path = tmp_path / "data" / "secrets.dpapi"
    # Test real Win32 CryptProtectData/CryptUnprotectData on Windows (or XOR stub on non-win32)
    store = (
        DPAPISecretStore(dpapi_path)
        if sys.platform == "win32"
        else DPAPISecretStore(
            dpapi_path,
            protect_fn=lambda b: bytes(x ^ 0x5A for x in b),
            unprotect_fn=lambda b: bytes(x ^ 0x5A for x in b),
        )
    )
    secret_key = "AIzaRealDpapiSecretValue123456"
    store.set_secret("GEMINI_API_KEY", secret_key)

    raw_json = dpapi_path.read_text(encoding="utf-8")
    assert secret_key not in raw_json
    assert store.list_keys() == ["GEMINI_API_KEY"]
    assert store.get_secret("GEMINI_API_KEY") == secret_key

    # Settings loads encrypted DPAPI key cleanly when .env and OS env are absent
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    assert settings.has_gemini_api_key is True
    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == secret_key
    assert describe_gemini_key_source(tmp_path / ".env", dpapi_path=dpapi_path) == ("dpapi", False)

    # PathGuard refuses tool reads/writes touching secrets.dpapi
    guard = PathGuard(settings.security)
    check = guard.check_path(dpapi_path)
    assert check.allowed is False
    assert "secrets.dpapi" in check.reason

    # CLI check-env reports DPAPI source cleanly without leaking plaintext
    report = run_env_check(settings)
    formatted = format_env_report(report)
    assert "Windows DPAPI encrypted" in formatted
    assert secret_key not in formatted

    # Stale OS env is still overridden by DPAPI
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaStaleOsKey000")
    assert describe_gemini_key_source(tmp_path / ".env", dpapi_path=dpapi_path) == ("dpapi", True)

    # Explicit .env takes precedence over DPAPI
    env_file = tmp_path / ".env"
    dotenv_secret = "AIzaExplicitDotenvKey999"
    env_file.write_text(f"GEMINI_API_KEY={dotenv_secret}\n", encoding="utf-8")
    reloaded = load_settings(env_file=env_file, anchor_caches=False)
    assert reloaded.gemini_api_key is not None
    assert reloaded.gemini_api_key.get_secret_value() == dotenv_secret

    assert store.delete_secret("GEMINI_API_KEY") is True
    assert store.get_secret("GEMINI_API_KEY") is None
