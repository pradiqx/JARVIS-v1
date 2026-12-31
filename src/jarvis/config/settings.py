"""Application settings loaded from YAML defaults, .env, and environment variables."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, Field, PrivateAttr, SecretStr, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class AppConfig(BaseModel):
    """Core application paths and metadata."""

    name: str = "JARVIS"
    version: str = "0.1.0"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    data_dir: str = "data"
    logs_dir: str = "data/logs"
    cache_dir: str = ".cache"


class EarbudsConfig(BaseModel):
    """Independent Bluetooth earbuds preferences (non-destructive alongside System Audio)."""

    mode: Literal["system", "earbuds"] = "system"
    target_device_name: str = "OnePlus Nord Buds 4 Pro"
    input_device: str | int | None = None
    output_device: str | int | None = None
    auto_fallback_to_system: bool = True
    prefer_handsfree_mic: bool = True
    mic_mode: Literal["always_on", "push_to_talk"] = "always_on"
    pair_hfp_output_with_mic: bool = True
    auto_connect_hfp: bool = True
    auto_watch_hfp: bool = True
    ptt_hotkey: str = "Ctrl+Shift+Space"


class AudioConfig(BaseModel):
    """Audio stream parameters for 16 kHz capture and 24 kHz playback."""

    input_sample_rate: int = Field(default=16000, ge=8000, le=48000)
    output_sample_rate: int = Field(default=24000, ge=8000, le=48000)
    channels: int = Field(default=1, ge=1, le=2)
    chunk_ms: int = Field(default=20, ge=10, le=100)
    prebuffer_ms: int = Field(default=20, ge=0, le=500)
    playback_buffer_seconds: float = Field(default=8.0, ge=1.0, le=30.0)
    fade_out_ms: int = Field(default=5, ge=0, le=50)
    rms_emit_hz: int = Field(default=25, ge=5, le=60)
    capture_queue_max_frames: int = Field(default=100, ge=10, le=1000)
    vad_threshold: float = Field(default=0.5, ge=0.05, le=0.95)
    vad_silence_ms: int = Field(default=550, ge=150, le=3000)
    preroll_ms: int = Field(default=500, ge=100, le=2000)
    echo_guard_mode: Literal["full_duplex", "adaptive_vad", "half_duplex"] = "half_duplex"
    echo_vad_threshold: float = Field(default=0.85, ge=0.3, le=0.99)
    echo_tail_holdoff_ms: int = Field(default=220, ge=100, le=1500)
    input_device: str | int | None = None
    output_device: str | int | None = None
    dsp_enabled: bool = True
    dsp_hpf_hz: float = Field(default=80.0, ge=20.0, le=300.0)
    dsp_noise_gate: bool = False
    dsp_agc_enabled: bool = True
    dsp_agc_target_rms: float = Field(default=0.09, ge=0.02, le=0.3)
    dsp_agc_max_gain_db: float = Field(default=9.0, ge=0.0, le=24.0)
    smart_echo_guard: bool = True
    low_latency_streams: bool = True
    earbuds: EarbudsConfig = Field(default_factory=EarbudsConfig)


class BrainConfig(BaseModel):
    """Gemini Live and reasoning configuration."""

    model: str = "gemini-4-live"
    api_version: str = "v1beta"
    consolidation_model: str = "gemini-4-hydrogen"
    thinking_level: Literal["minimal", "low", "medium", "high"] = "minimal"
    voice_name: str | None = "ta-in-techagent-2"
    voice_language_code: str | None = None
    language_mode: Literal["adaptive", "english", "tamil"] = "adaptive"
    persona_register: Literal["direct", "respectful_tanglish", "casual_buddy", "formal_butler"] = (
        "direct"
    )
    gemini_safety_mode: Literal["off", "relaxed", "default"] = "off"
    grounding_mode: Literal["strict", "balanced", "creative"] = "strict"
    custom_instructions: str = ""
    enable_google_search: bool = False
    enable_affective_dialog: bool = False
    enable_proactive_audio: bool = False

    @field_validator("gemini_safety_mode", mode="before")
    @classmethod
    def _coerce_yaml_bool_safety_mode(cls, value: Any) -> Any:
        if value is False:
            return "off"
        if value is True:
            return "default"
        if isinstance(value, str):
            return value.strip().lower()
        return value


class LifecycleConfig(BaseModel):
    """Session lifecycle and local wake/sleep triggers."""

    start_sleeping: bool = False
    warm_standby_idle_seconds: int = Field(default=90, ge=15, le=115)
    wake_word_threshold: float = Field(default=0.5, ge=0.1, le=0.99)
    wake_word_model: str = "hey_jarvis"
    wake_phrases: list[str] = Field(default_factory=lambda: ["hey jarvis", "wake up", "jarvis"])
    sleep_phrases: list[str] = Field(
        default_factory=lambda: ["go to sleep", "sleep now", "thoongu"]
    )


class MemoryConfig(BaseModel):
    """Local 3-layer memory configuration."""

    db_filename: str = "jarvis_memory.db"
    embedding_model: str = "intfloat/multilingual-e5-small"
    incognito_default: bool = False
    enable_embeddings: bool = True
    working_memory_max_turns: int = Field(default=40, ge=5, le=200)
    max_context_facts: int = Field(default=25, ge=0, le=100)
    max_context_episodes: int = Field(default=5, ge=0, le=20)
    consolidation_timeout_seconds: float = Field(default=20.0, ge=3.0, le=60.0)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"


class GUIConfig(BaseModel):
    """Desktop HUD, Native Studio app, and global hotkey configuration."""

    orb_always_on_top: bool = True
    hotkey: str = "Ctrl+Shift+J"
    tamil_font: str = "Nirmala UI"
    native_dark: bool = False


class ToolsConfig(BaseModel):
    """Built-in Windows PC, web, file, shell, UI, and productivity tool settings."""

    default_location: str | None = None
    weather_timeout_seconds: float = Field(default=10.0, ge=2.0, le=30.0)
    web_fetch_timeout_seconds: float = Field(default=12.0, ge=2.0, le=30.0)
    webpage_max_chars: int = Field(default=4000, ge=500, le=20000)
    productivity_poll_seconds: float = Field(default=0.5, ge=0.1, le=10.0)
    enable_windows_toasts: bool = True
    file_read_max_lines: int = Field(default=250, ge=20, le=1000)
    file_read_max_chars: int = Field(default=16000, ge=1000, le=64000)
    file_search_max_results: int = Field(default=50, ge=5, le=200)
    shell_default_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)
    shell_max_output_chars: int = Field(default=4000, ge=500, le=16000)
    app_aliases: dict[str, str] = Field(
        default_factory=lambda: {
            "notepad": "notepad.exe",
            "calculator": "calc.exe",
            "calc": "calc.exe",
            "paint": "mspaint.exe",
            "explorer": "explorer.exe",
            "files": "explorer.exe",
            "settings": "ms-settings:",
            "chrome": "chrome.exe",
            "edge": "msedge.exe",
            "vscode": "code",
            "spotify": "spotify",
            "vlc": "vlc.exe",
        }
    )


class SecurityPolicyConfig(BaseModel):
    """3-tier security guardrails, per-tool ranking overrides, and boundaries."""

    version: int = 1
    default_external_mcp_tier: Literal["safe", "confirm", "restricted"] = "confirm"
    confirmation_timeout_seconds: int = Field(default=30, ge=5, le=300)
    screen_vision_opt_in_required: bool = True
    allowed_roots: list[str] = Field(default_factory=list)
    blocked_paths: list[str] = Field(default_factory=list)
    blocked_shell_patterns: list[str] = Field(default_factory=list)
    tool_tier_overrides: dict[str, Literal["safe", "confirm", "restricted", "disabled"]] = Field(
        default_factory=dict
    )
    _custom_guardrails_dirty: bool = PrivateAttr(default=False)


class VisionConfig(BaseModel):
    """Tier-3 opt-in screen capture, resize, and diff-throttling configuration."""

    max_fps: float = Field(default=1.0, ge=0.2, le=2.0)
    max_width: int = Field(default=1280, ge=320, le=1920)
    max_height: int = Field(default=720, ge=240, le=1080)
    jpeg_quality: int = Field(default=75, ge=30, le=95)
    diff_threshold: float = Field(default=0.02, ge=0.0, le=0.5)
    idle_heartbeat_seconds: float = Field(default=0.0, ge=0.0, le=60.0)
    media_resolution: Literal["low", "medium", "high"] = "medium"
    default_target: Literal["primary", "active_window"] = "primary"
    blocked_window_patterns: list[str] = Field(
        default_factory=lambda: [
            ".env",
            "1password",
            "bitwarden",
            "keepass",
            "lastpass",
            "dashlane",
            "credential manager",
            "windows security",
            "inprivate",
            "incognito",
        ]
    )


class PluginsConfig(BaseModel):
    """Local Python plugin discovery, default trust ceiling, and state persistence."""

    plugins_dir: str = "plugins"
    state_filename: str = "plugins_state.json"
    default_risk_tier: Literal["confirm", "restricted"] = "confirm"
    auto_load_enabled_on_startup: bool = True


class MCPConfig(BaseModel):
    """Dynamic MCP client connection, timeout, and registry persistence settings."""

    config_filename: str = "mcp_servers.json"
    connect_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)
    tool_timeout_seconds: float = Field(default=30.0, ge=2.0, le=120.0)
    auto_connect_on_startup: bool = True


_DEFAULT_OFFLINE_TOOLS: list[str] = [
    "enter_sleep_mode",
    "get_current_time",
    "get_system_status",
    "audio_volume",
    "screen_brightness",
    "power_control",
    "open_app",
    "list_running_apps",
    "focus_app",
    "close_app",
    "set_timer",
    "set_alarm",
    "add_reminder",
    "manage_alerts",
    "manage_notes_tasks",
    "search_files",
    "list_directory",
    "read_text_file",
    "write_text_file",
    "move_copy_file",
    "delete_file",
    "organize_folder",
    "clipboard",
    "run_powershell",
    "get_ui_info",
    "inspect_ui_controls",
    "control_ui_element",
    "explorer_context",
    "media_control",
    "office_bridge",
    "browser_tabs",
    "browser_navigate",
    "browser_inspect_dom",
    "browser_act",
    "manage_workflows",
    "rag_search",
    "manage_documents",
    "recall_memory",
    "remember_fact",
    "forget_memory",
    "set_incognito_mode",
    "gui_control",
]


class OfflineConfig(BaseModel):
    """Local Ollama + neural/WinRT/SAPI5 + optional faster-whisper offline fallback settings."""

    enabled: bool = True
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_vision_model: str = ""
    request_timeout_seconds: float = Field(default=90.0, ge=5.0, le=180.0)
    cloud_reconnect_probe_seconds: float = Field(default=45.0, ge=10.0, le=300.0)
    stt_backend: Literal["auto", "faster_whisper", "sapi5", "none"] = "auto"
    whisper_model_size: str = "base"
    tts_backend: Literal["auto", "kokoro_onnx", "winrt_warm", "sapi5", "none"] = "auto"
    kokoro_voice: str = "af_heart"
    stream_sentences: bool = True
    tts_english_voice: str = "Microsoft David Desktop"
    tts_tamil_voice: str = "Microsoft Valluvar"
    max_history_turns: int = Field(default=12, ge=2, le=40)
    max_tool_rounds: int = Field(default=4, ge=1, le=8)
    local_tool_allowlist: list[str] = Field(default_factory=lambda: list(_DEFAULT_OFFLINE_TOOLS))


class BrowserConfig(BaseModel):
    """Native Chrome/Edge CDP automation settings with isolated browser profile."""

    enabled: bool = True
    preferred_browser: Literal["auto", "chrome", "edge"] = "auto"
    cdp_port: int = Field(default=9222, ge=1024, le=65535)
    headless: bool = False
    allow_local_urls: bool = False
    profile_dir: str = "data/browser_profile"
    navigation_timeout_seconds: float = Field(default=20.0, ge=3.0, le=60.0)
    max_dom_nodes: int = Field(default=50, ge=10, le=200)


class ConnectorsConfig(BaseModel):
    """App Connector Gallery, OAuth, and declarative Custom REST/Webhook settings."""

    config_filename: str = "connectors.json"
    state_filename: str = "connectors_state.json"
    request_timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
    auto_load_on_startup: bool = True


class WorkflowsConfig(BaseModel):
    """Scheduled routines, local event triggers, quiet hours, and AI briefing settings."""

    config_filename: str = "workflows.json"
    poll_interval_seconds: float = Field(default=1.0, ge=0.25, le=30.0)
    monitor_poll_seconds: float = Field(default=2.0, ge=0.5, le=60.0)
    default_cooldown_seconds: int = Field(default=60, ge=0, le=86400)
    quiet_hours_start: str = "23:00"
    quiet_hours_end: str = "07:00"
    ai_provider: Literal["auto", "ollama", "gemini"] = "auto"
    auto_start_scheduler: bool = True
    max_runs_history: int = Field(default=200, ge=20, le=2000)


class RagConfig(BaseModel):
    """Local RAG Document Workspace settings (pure-Python + SQLite FTS5 + ONNX RRF)."""

    enabled: bool = True
    chunk_chars: int = Field(default=900, ge=250, le=3000)
    chunk_overlap_chars: int = Field(default=160, ge=0, le=800)
    max_file_size_mb: int = Field(default=25, ge=1, le=200)
    max_files_per_batch: int = Field(default=100, ge=1, le=1000)
    default_top_k: int = Field(default=5, ge=1, le=20)
    auto_inject_context: bool = False
    auto_inject_max_chunks: int = Field(default=2, ge=1, le=5)
    watched_folders: list[str] = Field(default_factory=list)
    watch_sync_interval_seconds: float = Field(default=5.0, ge=1.0, le=300.0)


class OnboardingConfig(BaseModel):
    """First-run desktop onboarding state and Windows launcher integration flags."""

    completed: bool = False
    desktop_shortcut_created: bool = False
    autostart_enabled: bool = False
    launch_mode: Literal["app", "gui"] = "app"


class TelegramGatewayConfig(BaseModel):
    """Always-on encrypted Telegram Bot gateway settings & paired allowlist."""

    enabled: bool = False
    bot_username: str = ""
    allowed_user_ids: list[int] = Field(default_factory=list)
    allowed_chat_ids: list[int] = Field(default_factory=list)
    poll_timeout_seconds: int = Field(default=25, ge=5, le=50)
    forward_assistant_replies: bool = True
    forward_alerts: bool = True
    forward_confirmations: bool = True
    api_base_url: str = "https://api.telegram.org"


class WebPanelConfig(BaseModel):
    """Localhost Chamfered Telemetry HUD web control server settings."""

    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    auto_open_app_window: bool = False
    telemetry_interval_seconds: float = Field(default=2.0, ge=0.5, le=30.0)
    max_log_lines: int = Field(default=250, ge=50, le=2000)
    theme: Literal["cyan", "blue", "ember", "ice"] = "ember"
    reduced_motion: bool = False
    hud_sfx_enabled: bool = False
    sidebar_collapsed: bool = False
    developer_mode: bool = False
    safety_preset: Literal["strict", "balanced", "autonomous"] = "autonomous"

    @field_validator("theme", mode="before")
    @classmethod
    def _normalize_legacy_theme(cls, value: Any) -> Any:
        raw = str(value or "ember").strip().lower()
        if raw in {"obsidian", "onyx_slate", "arc_cyan", "daylight"}:
            return "cyan"
        return raw


class JarvisSettings(BaseSettings):
    """Unified settings combining environment secrets and YAML configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    jarvis_home: Path = Field(default=PROJECT_ROOT, alias="JARVIS_HOME")
    jarvis_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = Field(
        default=None, alias="JARVIS_LOG_LEVEL"
    )
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    _env_file_path: Path | None = PrivateAttr(default=None)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Prefer explicit init args and project .env over stale OS environment variables."""
        return (init_settings, dotenv_settings, env_settings, file_secret_settings)

    app: AppConfig = Field(default_factory=AppConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    brain: BrainConfig = Field(default_factory=BrainConfig)
    lifecycle: LifecycleConfig = Field(default_factory=LifecycleConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    gui: GUIConfig = Field(default_factory=GUIConfig)
    tools: ToolsConfig = Field(default_factory=ToolsConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    plugins: PluginsConfig = Field(default_factory=PluginsConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    offline: OfflineConfig = Field(default_factory=OfflineConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    connectors: ConnectorsConfig = Field(default_factory=ConnectorsConfig)
    workflows: WorkflowsConfig = Field(default_factory=WorkflowsConfig)
    rag: RagConfig = Field(default_factory=RagConfig)
    onboarding: OnboardingConfig = Field(default_factory=OnboardingConfig)
    telegram: TelegramGatewayConfig = Field(default_factory=TelegramGatewayConfig)
    web: WebPanelConfig = Field(default_factory=WebPanelConfig)
    security: SecurityPolicyConfig = Field(default_factory=SecurityPolicyConfig)

    @property
    def effective_log_level(self) -> str:
        """Return env log-level override when set, otherwise YAML app.log_level."""
        return self.jarvis_log_level or self.app.log_level

    @property
    def data_path(self) -> Path:
        """Resolved runtime data directory anchored under jarvis_home."""
        return self._resolve_under_home(self.app.data_dir)

    @property
    def logs_path(self) -> Path:
        """Resolved logs directory anchored under jarvis_home."""
        return self._resolve_under_home(self.app.logs_dir)

    @property
    def cache_path(self) -> Path:
        """Resolved ML cache directory anchored under jarvis_home."""
        return self._resolve_under_home(self.app.cache_dir)

    @property
    def db_path(self) -> Path:
        """Resolved SQLite memory database path."""
        return self.data_path / self.memory.db_filename

    @property
    def plugins_path(self) -> Path:
        """Resolved local plugins directory anchored under jarvis_home."""
        return self._resolve_under_home(self.plugins.plugins_dir)

    @property
    def plugins_state_path(self) -> Path:
        """Resolved JSON path storing per-plugin enablement and tier overrides."""
        return self.data_path / self.plugins.state_filename

    @property
    def mcp_config_path(self) -> Path:
        """Resolved JSON path storing dynamic MCP server definitions."""
        return self.data_path / self.mcp.config_filename

    @property
    def secrets_dpapi_path(self) -> Path:
        """Resolved path storing Windows DPAPI-encrypted user secrets."""
        return self.data_path / "secrets.dpapi"

    @property
    def browser_profile_path(self) -> Path:
        """Resolved isolated Chromium user-data directory anchored under jarvis_home."""
        return self._resolve_under_home(self.browser.profile_dir)

    @property
    def connectors_config_path(self) -> Path:
        """Resolved JSON path storing custom declarative REST/Webhook connectors."""
        return self.data_path / self.connectors.config_filename

    @property
    def connectors_state_path(self) -> Path:
        """Resolved JSON path storing enabled Gallery connector presets."""
        return self.data_path / self.connectors.state_filename

    @property
    def workflows_config_path(self) -> Path:
        """Resolved JSON path storing scheduled routines and proactive event workflows."""
        return self.data_path / self.workflows.config_filename

    @property
    def has_gemini_api_key(self) -> bool:
        """Return True when a non-empty GEMINI_API_KEY is available."""
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    @property
    def env_file_path(self) -> Path | None:
        """Return the .env file path inspected when loading these settings."""
        return self._env_file_path

    def _resolve_under_home(self, path_str: str) -> Path:
        candidate = Path(path_str)
        if candidate.is_absolute():
            return candidate
        return (self.jarvis_home / candidate).resolve()

    def ensure_runtime_dirs(self) -> None:
        """Create runtime data, logs, and local cache directories on disk."""
        self.data_path.mkdir(parents=True, exist_ok=True)
        self.logs_path.mkdir(parents=True, exist_ok=True)
        self.cache_path.mkdir(parents=True, exist_ok=True)

    def configure_cache_environment(self, overwrite: bool = False) -> dict[str, str]:
        """Anchor HuggingFace, Torch, FastEmbed, and OpenWakeWord caches under D:\\."""
        cache_root = self.cache_path
        targets = {
            "HF_HOME": str(cache_root / "huggingface"),
            "TORCH_HOME": str(cache_root / "torch"),
            "FASTEMBED_CACHE_PATH": str(cache_root / "fastembed"),
            "OPENWAKEWORD_CACHE_DIR": str(cache_root / "openwakeword"),
        }
        applied: dict[str, str] = {}
        for var_name, target_dir in targets.items():
            Path(target_dir).mkdir(parents=True, exist_ok=True)
            if overwrite or not os.environ.get(var_name):
                os.environ[var_name] = target_dir
            applied[var_name] = os.environ[var_name]
        return applied


def _read_yaml_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return raw if isinstance(raw, dict) else {}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def user_settings_path(settings: JarvisSettings) -> Path:
    """Return path to gitignored per-user overrides file under data/."""
    return settings.data_path / "user_settings.yaml"


def save_user_settings(settings: JarvisSettings, path: Path | None = None) -> Path:
    """Atomically persist non-secret runtime sections & tool tier overrides."""
    target = path or user_settings_path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        section: getattr(settings, section).model_dump(mode="json")
        for section in (
            "app",
            "audio",
            "brain",
            "lifecycle",
            "memory",
            "gui",
            "tools",
            "vision",
            "offline",
            "browser",
            "connectors",
            "workflows",
            "rag",
            "onboarding",
            "telegram",
            "web",
        )
    }
    dumped_sec = settings.security.model_dump(mode="json")
    sec_payload: dict[str, Any] = {
        "default_external_mcp_tier": dumped_sec["default_external_mcp_tier"],
        "confirmation_timeout_seconds": dumped_sec["confirmation_timeout_seconds"],
        "screen_vision_opt_in_required": dumped_sec["screen_vision_opt_in_required"],
        "tool_tier_overrides": dict(sorted(settings.security.tool_tier_overrides.items())),
    }
    if settings.security._custom_guardrails_dirty:
        sec_payload["allowed_roots"] = list(settings.security.allowed_roots)
        sec_payload["blocked_paths"] = list(settings.security.blocked_paths)
        sec_payload["blocked_shell_patterns"] = list(settings.security.blocked_shell_patterns)
    payload["security"] = sec_payload
    tmp_path = target.with_name(f".{target.name}.tmp")
    tmp_path.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    tmp_path.replace(target)
    return target


def _expand_policy_placeholders(policy_data: dict[str, Any], jarvis_home: Path) -> dict[str, Any]:
    user_home = Path.home().as_posix()
    jarvis_posix = jarvis_home.resolve().as_posix()

    def _expand(items: list[str]) -> list[str]:
        return [
            item.replace("{JARVIS_HOME}", jarvis_posix).replace("{USER_HOME}", user_home)
            for item in items
        ]

    expanded = dict(policy_data)
    if isinstance(expanded.get("allowed_roots"), list):
        expanded["allowed_roots"] = _expand(expanded["allowed_roots"])
    if isinstance(expanded.get("blocked_paths"), list):
        expanded["blocked_paths"] = _expand(expanded["blocked_paths"])
    return expanded


def describe_gemini_key_source(
    env_file: Path | None = None,
    dpapi_path: Path | None = None,
) -> tuple[str, bool]:
    """Return (source_label, has_conflict) for GEMINI_API_KEY without exposing secrets."""
    resolved_env = env_file if env_file is not None else (PROJECT_ROOT / ".env")
    dotenv_val = ""
    if resolved_env.exists():
        raw = dotenv_values(resolved_env).get("GEMINI_API_KEY")
        dotenv_val = (raw or "").strip()

    dpapi_val = ""
    if dpapi_path is not None and dpapi_path.exists():
        from jarvis.security.dpapi_secrets import DPAPISecretStore

        dpapi_val = (DPAPISecretStore(dpapi_path).get_secret("GEMINI_API_KEY") or "").strip()

    os_val = (os.environ.get("GEMINI_API_KEY") or "").strip()

    if dotenv_val and os_val:
        if dotenv_val == os_val:
            return "both_match", False
        return "dotenv", True
    if dotenv_val:
        return "dotenv", False
    if dpapi_val:
        has_conflict = bool(os_val and dpapi_val != os_val)
        return "dpapi", has_conflict
    if os_val:
        return "os_env", False
    return "missing", False


def load_settings(
    config_path: Path | None = None,
    security_path: Path | None = None,
    env_file: Path | None = None,
    ensure_dirs: bool = True,
    anchor_caches: bool = True,
) -> JarvisSettings:
    """Load JARVIS settings from YAML files, DPAPI secrets, and environment overrides."""
    base_dir = PROJECT_ROOT
    cfg_file = config_path or (base_dir / "config" / "default_config.yaml")
    sec_file = security_path or (base_dir / "config" / "security_policy.yaml")
    resolved_env = env_file if env_file is not None else (base_dir / ".env")

    # Instantiate once with minimal kwargs so env/JARVIS_HOME resolves first.
    env_bootstrap = JarvisSettings(_env_file=resolved_env if resolved_env.exists() else None)
    yaml_data = _read_yaml_dict(cfg_file)
    user_sec_overrides: dict[str, Any] = {}
    app_section = yaml_data.get("app") if isinstance(yaml_data.get("app"), dict) else {}
    data_rel = str(app_section.get("data_dir") or "data")
    data_candidate = Path(data_rel)
    resolved_data = (
        data_candidate
        if data_candidate.is_absolute()
        else (env_bootstrap.jarvis_home / data_candidate)
    )
    if config_path is None:
        user_cfg = _read_yaml_dict(resolved_data / "user_settings.yaml")
        if user_cfg:
            if isinstance(user_cfg.get("security"), dict):
                raw_sec = user_cfg["security"]
                if raw_sec.get("default_external_mcp_tier") in {
                    "safe",
                    "confirm",
                    "restricted",
                    "disabled",
                }:
                    user_sec_overrides["default_external_mcp_tier"] = str(
                        raw_sec["default_external_mcp_tier"]
                    )
                timeout_val = raw_sec.get("confirmation_timeout_seconds")
                if (
                    isinstance(timeout_val, (int, float))
                    and not isinstance(timeout_val, bool)
                    and float(timeout_val) > 0
                ):
                    user_sec_overrides["confirmation_timeout_seconds"] = float(timeout_val)
                if isinstance(raw_sec.get("screen_vision_opt_in_required"), bool):
                    user_sec_overrides["screen_vision_opt_in_required"] = bool(
                        raw_sec["screen_vision_opt_in_required"]
                    )
                if isinstance(raw_sec.get("tool_tier_overrides"), dict):
                    user_sec_overrides["tool_tier_overrides"] = {
                        str(k): str(v)
                        for k, v in raw_sec["tool_tier_overrides"].items()
                        if str(k).strip()
                        and str(v) in {"safe", "confirm", "restricted", "disabled"}
                    }
                for key in ("allowed_roots", "blocked_paths", "blocked_shell_patterns"):
                    if isinstance(raw_sec.get(key), list):
                        user_sec_overrides[key] = [
                            str(item).strip() for item in raw_sec[key] if str(item).strip()
                        ]
            yaml_data = _deep_merge(
                yaml_data, {k: v for k, v in user_cfg.items() if k != "security"}
            )
    sec_data = _expand_policy_placeholders(
        _read_yaml_dict(sec_file),
        jarvis_home=env_bootstrap.jarvis_home,
    )
    has_custom_guardrails = any(
        k in user_sec_overrides
        for k in ("allowed_roots", "blocked_paths", "blocked_shell_patterns")
    )
    if user_sec_overrides:
        expanded_user_sec = _expand_policy_placeholders(
            user_sec_overrides,
            jarvis_home=env_bootstrap.jarvis_home,
        )
        sec_data = _deep_merge(sec_data, expanded_user_sec)

    merged: dict[str, Any] = {**yaml_data}
    if sec_data:
        merged["security"] = sec_data

    # Inject Windows DPAPI key cleanly when .env did not define GEMINI_API_KEY
    dotenv_key = ""
    if resolved_env.exists():
        dotenv_key = str(dotenv_values(resolved_env).get("GEMINI_API_KEY") or "").strip()
    dpapi_file = resolved_data / "secrets.dpapi"
    if not dotenv_key and dpapi_file.exists():
        from jarvis.security.dpapi_secrets import DPAPISecretStore

        dpapi_key = DPAPISecretStore(dpapi_file).get_secret("GEMINI_API_KEY")
        if dpapi_key:
            merged["gemini_api_key"] = dpapi_key

    settings = JarvisSettings(
        _env_file=resolved_env if resolved_env.exists() else None,
        **merged,
    )
    if has_custom_guardrails:
        settings.security._custom_guardrails_dirty = True
    settings._env_file_path = resolved_env
    if ensure_dirs:
        settings.ensure_runtime_dirs()
    if anchor_caches:
        settings.configure_cache_environment()
    return settings


def resolve_powershell_executable(*, prefer_pwsh: bool = False) -> str:
    """Resolve an absolute PowerShell executable path when available on Windows."""
    names = ("pwsh", "powershell") if prefer_pwsh else ("powershell",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    sys_root = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
    win_ps = sys_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if win_ps.exists():
        return str(win_ps)
    return "powershell.exe"
