"""Unit tests for configuration loading, secrets masking, and cache anchoring."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from jarvis.config.settings import load_settings


def test_load_settings_anchors_runtime_paths_under_jarvis_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaFakeSecretTestKey123456")
    for cache_var in (
        "HF_HOME",
        "TORCH_HOME",
        "FASTEMBED_CACHE_PATH",
        "OPENWAKEWORD_CACHE_DIR",
    ):
        monkeypatch.delenv(cache_var, raising=False)

    settings = load_settings(env_file=tmp_path / ".env")

    assert settings.jarvis_home == tmp_path
    assert settings.data_path == (tmp_path / "data").resolve()
    assert settings.logs_path == (tmp_path / "data" / "logs").resolve()
    assert settings.cache_path == (tmp_path / ".cache").resolve()
    assert settings.db_path == (tmp_path / "data" / "jarvis_memory.db").resolve()

    assert settings.data_path.is_dir()
    assert settings.logs_path.is_dir()
    assert settings.cache_path.is_dir()

    assert os.environ["HF_HOME"].startswith(str(settings.cache_path))
    assert os.environ["TORCH_HOME"].startswith(str(settings.cache_path))
    assert os.environ["FASTEMBED_CACHE_PATH"].startswith(str(settings.cache_path))
    assert os.environ["OPENWAKEWORD_CACHE_DIR"].startswith(str(settings.cache_path))


def test_gemini_api_key_is_secret_and_not_leaked_in_repr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret_value = "AIzaSuperSecretValue987654321"
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", secret_value)

    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    assert settings.has_gemini_api_key is True
    assert secret_value not in repr(settings)
    assert secret_value not in str(settings)


def test_security_policy_placeholders_expand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    assert tmp_path.resolve().as_posix() in settings.security.allowed_roots
    assert settings.security.confirmation_timeout_seconds == 30
    assert settings.brain.model == "gemini-4-live"
    assert settings.brain.api_version == "v1beta"
    assert settings.vision.max_fps == 1.0
    assert settings.vision.max_width == 1280
    assert settings.vision.max_height == 720
    assert settings.vision.media_resolution == "medium"


def test_dotenv_overrides_stale_os_env_and_reports_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config.settings import describe_gemini_key_source

    env_file = tmp_path / ".env"
    dotenv_secret = "AIzaDotenvKeyPreferred12345"
    os_secret = "AIzaStaleOsEnvKey999999999"
    env_file.write_text(f"GEMINI_API_KEY={dotenv_secret}\n", encoding="utf-8")

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", os_secret)

    settings = load_settings(env_file=env_file, anchor_caches=False)
    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == dotenv_secret
    assert describe_gemini_key_source(env_file) == ("dotenv", True)

    monkeypatch.setenv("GEMINI_API_KEY", dotenv_secret)
    assert describe_gemini_key_source(env_file) == ("both_match", False)

    env_file.unlink()
    assert describe_gemini_key_source(env_file) == ("os_env", False)

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert describe_gemini_key_source(env_file) == ("missing", False)


def test_save_user_settings_persists_non_secret_defaults_and_merges_on_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.config import save_user_settings, user_settings_path

    secret_val = "AIzaDoNotWriteToUserYaml999"
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", secret_val)

    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.brain.voice_name = "en-in-concierge-11"
    settings.brain.thinking_level = "low"
    settings.audio.echo_guard_mode = "full_duplex"
    settings.vision.media_resolution = "high"

    saved = save_user_settings(settings)
    assert saved == user_settings_path(settings)
    raw_yaml = saved.read_text(encoding="utf-8")
    assert "en-in-concierge-11" in raw_yaml
    assert secret_val not in raw_yaml
    assert "blocked_shell_patterns" not in raw_yaml

    reloaded = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    assert reloaded.brain.voice_name == "en-in-concierge-11"
    assert reloaded.brain.thinking_level == "low"
    assert reloaded.audio.echo_guard_mode == "full_duplex"
    assert reloaded.vision.media_resolution == "high"
