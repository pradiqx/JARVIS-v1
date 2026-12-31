# JARVIS v1 Architecture & Directory Reference

JARVIS is structured as a `src/`-layout Python 3.11+ package (`jarvis`) paired with a Qt 6 / QML native desktop panel (`--app`), an embedded React + Starlette local Web HUD (`--gui`), and a plain-text CLI control panel (`--cli`, `--attach`, and one-shot subcommands).

## Top-Level Repository Layout

| Directory / File | Purpose | Version Control |
|---|---|---|
| `src/jarvis/` | Main Python package containing 17 modular subpackages and `main.py` entrypoint | Tracked |
| `frontend/` | React + TypeScript + Tailwind CSS source for the Web HUD (`npm run build` outputs to `src/jarvis/web/static/`) | Tracked (`node_modules/` ignored) |
| `config/` | Default YAML configuration (`default_config.yaml`), security policy (`security_policy.yaml`), and MCP example (`mcp_servers.example.json`) | Tracked |
| `plugins/` | Drop-in local Python plugins (ships with `example_hello/`) | Tracked |
| `scripts/` | Windows packaging and shortcut helpers (`install_desktop_shortcut.ps1`, `build_exe.ps1`, `jarvis.spec`) | Tracked |
| `tests/` | Unit (`tests/unit/`) and integration (`tests/integration/`) test suites | Tracked |
| `docs/` | Project architecture and developer documentation | Tracked |
| `data/` | Runtime user state: SQLite memory DB, DPAPI secrets, settings overrides, workflows, MCP registry, logs, and orb icon | Ignored |
| `.cache/` | Anchored local model caches (`fastembed`, `openwakeword`, `huggingface`, `torch`) | Ignored |
| `.env` / `.env.example` | Local secret overrides (`.env` ignored; `.env.example` template tracked) | `.env` ignored |
| `pyproject.toml` / `uv.lock` | Python package manifest, direct/optional dependencies, pytest & ruff configuration, and reproducible lockfile | Tracked |

---

## `src/jarvis/` Subpackage Map

| Package | Responsibility |
|---|---|
| `jarvis.main` | Primary CLI parser, diagnostics (`--check-env`, `--list-audio`, `--audio-smoke`), and mode launcher (`--app`, `--gui`, `--cli`, `--live-cli`, subcommands) |
| `jarvis.core` | Core orchestration primitives: typed events, `EventBus`, `AssistantStateMachine`, and `LiveVoiceCLI` |
| `jarvis.audio` | Local low-latency audio I/O, resampling, Silero VAD, OpenWakeWord, EchoGuard, and ring buffers |
| `jarvis.brain` | AI brain interfaces, Gemini Live client, `SessionManager` (with `_session_helpers.py`), `OfflineFallbackEngine` (Ollama + local STT/TTS), voices, and prompts (`brain.consolidation` re-exports `memory.consolidation`) |
| `jarvis.memory` | 3-layer persistent local memory (Working memory, SQLite FTS5 profile/episodic store, ONNX semantic recall, and sleep consolidation) |
| `jarvis.rag` | Local RAG Document Workspace (pure-Python extractors, SQLite WAL v3, hybrid RRF) |
| `jarvis.tools` | Extensible tool abstractions (`BaseTool`), dynamic registry, guarded executor, and `builtin/` Windows/Web/CDP/UIA/Vision/File/Shell/Workflow tools |
| `jarvis.security` | 3-tier risk guardrails (`safe`/`confirm`/`restricted`), `PathGuard`, confirmation manager, Windows DPAPI secret store, and SQLite audit logging |
| `jarvis.connectors` | App Connector Gallery, Google PKCE OAuth2, Gmail IMAP/SMTP, modular REST/Google adapters (`adapters/`), and declarative custom REST/Webhook builder |
| `jarvis.mcp_client` | Dynamic MCP (`stdio` and `streamable-http`) client configuration, tool adapter, and lifecycle manager |
| `jarvis.plugins` | Local Python plugin manifest validation, loader, and hot-reload lifecycle manager |
| `jarvis.workflows` | Scheduled cron/interval routines, proactive OS event monitors, and briefing summarizer |
| `jarvis.native_app` | Calm, low-latency Qt 6 / QML Native Desktop Control Panel (`--app`) running in-process against `SessionManager` (`bridge.py` + domain mixins `_bridge_*.py`, `_collectors.py`, `models.py`, `hotkeys.py`, `tray.py`, `qml/`) |
| `jarvis.web` | Embedded loopback Starlette + WebSocket control server (`--gui` / `--serve-web`), token/origin auth, API routes, Edge/Chrome `--app` launcher, and pre-built `static/` bundle |
| `jarvis.tray` | Lightweight pure-Win32 System Tray and `RegisterHotKey` daemon (zero Qt dependency, used by `--gui`) |
| `jarvis.cli` | Plain-text CLI Control Panel (`--cli`, `--attach`, and 25 domain subcommand groups via `dispatcher.py` + `handlers/`) with optional `--json` |
| `jarvis.onboarding` | Desktop onboarding diagnostics, orb `.ico` generation (`data/jarvis_orb.ico`), Windows `.lnk` shortcuts, and HKCU autostart helpers |
| `jarvis.config` | Pydantic settings schema, YAML/DPAPI/`.env` precedence loader, cache anchoring (`configure_cache_environment`), and `structlog` setup |

---

## Entry Points & Runtime Modes

- **Qt 6 Native Desktop App**: `uv run python -m jarvis.main --app` (in-process `NativeBridge` + `PySide6` QML UI; optional `--serve-web` to expose loopback HTTP/WS for `--cli --attach`)
- **Chamfered Web Telemetry HUD**: `uv run python -m jarvis.main --gui` (Starlette loopback server on `127.0.0.1:8765` + Edge/Chrome app window + Win32 tray)
- **Plain-Text CLI Control Panel**: `uv run python -m jarvis.main --cli` (interactive shell), `--cli --attach` (attaches to running `--gui` / `--serve-web` via `data/runtime_session.json`), or one-shot subcommands (`status --json`, `pc status`, `tool run ...`)
- **Live Voice CLI**: `uv run python -m jarvis.main --live-cli` (voice + text conversation, half-duplex EchoGuard by default)
- **Diagnostics**: `uv run python -m jarvis.main --check-env`, `--list-audio`, `--list-voices`, `--audio-smoke`

---

## Configuration, Secrets & Cache Boundaries

1. **Settings Precedence**: `config/default_config.yaml` and `config/security_policy.yaml` provide defaults -> merged with `data/user_settings.yaml` -> overridden by `.env` and Windows DPAPI (`data/secrets.dpapi`) -> overridden by OS environment variables for non-`GEMINI_API_KEY` settings (`.env` takes precedence over OS env for `GEMINI_API_KEY`).
2. **Cache Anchoring**: `JarvisSettings.configure_cache_environment()` anchors `HF_HOME`, `TORCH_HOME`, `FASTEMBED_CACHE_PATH`, and `OPENWAKEWORD_CACHE_DIR` under `.cache/` inside `JARVIS_HOME`.
3. **Runtime Isolation**: User databases (`data/jarvis_memory.db`), encrypted secrets (`data/secrets.dpapi`), workflow definitions (`data/workflows.json`), connector/plugin/MCP states, and logs (`data/logs/jarvis.log`) remain strictly inside gitignored `data/`.

## Inches 26–30 Additions

- `jarvis/brain/offline_tts.py`: Local TTS backend router (`auto`, `kokoro_onnx`, `winrt_warm`, `sapi5`, `none`) with Tamil Unicode delegation.
- `jarvis/connectors/telegram_gateway.py`: Always-on Telegram Bot long-polling service (`TelegramGatewayService`), 6-digit pairing & interactive confirmation callbacks.
- `jarvis/tools/builtin/winrt_ocr.py`: Privacy-guarded Tier-1 `read_screen_text` tool backed by `Windows.Media.Ocr`.
- `jarvis/rag/`: AST code symbol extractors, `.pptx` / image OCR extractors, and debounced `watched_folders` background sync.
- `jarvis/native_app/qml/`: Added `MiniOrbWindow.qml`, `RichResultCard.qml`, and `OnboardingWizardModal.qml`; default Windows shortcuts & HKCU autostart target `pythonw.exe -m jarvis.main --app`.
- `scripts/bootstrap_windows.ps1` & `scripts/installer.iss`: WDAC-safe automated setup and Inno Setup installer.
