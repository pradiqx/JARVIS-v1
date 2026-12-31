# JARVIS v1

A zero-budget, low-latency, security-hardened personal voice assistant built from scratch in Python.

## Core Capabilities

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the repository layout, configuration precedence, and module overview.
- **Live Voice Engine**: `gemini-4-live` (`v1beta` WebSocket Live API) for native English, Tamil, and Tanglish conversation.
- **Lifecycle**: Continuous listening when Awake -> explicit sleep command -> zero-cloud local wake-word listening when Sleeping.
- **Intelligent Memory**: 3-layer local SQLite + FTS5 + multilingual ONNX semantic recall.
- **PC Control & Extensibility**: 3-tier risk guardrails, built-in Windows/Web/Vision tools, local Python plugins, and dynamic MCP servers.
- **Native Desktop Control Panel (`--app`)**: Calm, ultra-low-latency Qt 6 / QML Everyday Studio desktop app (`src/jarvis/native_app/`) running directly in-process against `SessionManager` with zero open TCP ports by default (`--app --serve-web` optionally enables loopback `--cli --attach`), Light Porcelain paper + Soft Slate Dark Mode toggle, `Ctrl+Shift+J` global hotkey, and Win32 system tray.
- **Chamfered Telemetry HUD (`--gui`)**: Localhost dark-glass Arc-Reactor HUD (React + TypeScript bundled offline in `src/jarvis/web/static`) in a frameless Edge/Chrome `--app` desktop window with Win32 System Tray and `Ctrl+Shift+J` global hotkey.
- **Plain-Text CLI Control Panel (`--cli`, `--attach`, & Domain Subcommands)**: Monochrome, non-clickable ASCII control panel covering all 25 domains (`status`, `session`, `pc`, `files`, `browser`, `gmail`, `calendar`, `drive`, `tasks`, `tool`, `security`, `audit`, `settings`, `secrets`, `plugins`, `mcp`, `gallery`, `rest`, `workflows`, `alerts`, `notes`, `memory`, `rag`, `vision`, `logs`) via one-shot subcommands (with optional `--json`), quiet-by-default `--cli` shell (`--mic` for voice), `--attach` to running `--gui`, and shared `/` routing inside `--live-cli`.

## Complete Quickstart

```powershell
uv sync --python 3.11
# Optional local Whisper STT extra:
# uv sync --python 3.11 --extra offline-stt
uv run python -m jarvis.main --check-env
uv run python -m jarvis.main --list-audio
uv run python -m jarvis.main --list-voices --voice-lang ta-IN
uv run python -m jarvis.main --audio-smoke --seconds 3
uv run python -m jarvis.main --app
uv run python -m jarvis.main --app --serve-web
uv run python -m jarvis.main --gui
uv run python -m jarvis.main --gui --no-tray
uv run python -m jarvis.main --cli
uv run python -m jarvis.main --cli --attach
uv run python -m jarvis.main status --json
uv run python -m jarvis.main pc status
uv run python -m jarvis.main gmail list --limit 10
uv run python -m jarvis.main tool run get_weather location=Chennai
uv run python -m jarvis.main --live-cli
uv run python -m jarvis.main --live-cli --headphones
uv run python -m jarvis.main --live-cli --start-sleeping
uv run python -m jarvis.main --live-cli --incognito
uv run python -m jarvis.main --live-cli --vision
uv run python -m jarvis.main --live-cli --offline
uv run python -m jarvis.main --gui --offline
uv run python -m pytest -v
uv run python -m ruff check src tests plugins
```

`--gui` launches the **JARVIS Chamfered Telemetry HUD** (`127.0.0.1` loopback Starlette + WebSocket control server, frameless Edge/Chrome `--app` desktop window, Win32 System Tray icon, and global `Ctrl+Shift+J` hotkey) featuring **Overview** (`CoreReactor` + live audio spectrum, diagnostics & quick actions), **Command** (live English/Tamil/Tanglish transcript stream + inline generative Gmail/files/system cards + `ConfirmationModal` with `Y`/`N` shortcuts for Tier-2 1x / Tier-3 2x approvals), **Workspace** (Gmail IMAP/SMTP + OAuth2 Calendar/Drive/Contacts/Tasks, Notes & Alarms, RAG Knowledge Workspace), **Tools Studio** (built-in 40+ tools schema form runner, App Connector Gallery, Chrome/Edge CDP Browser Bridge), **Systems** (audio device/voice/language/offline controls, DPAPI secrets, plugin/MCP/policy risk ranking persisted to `data/user_settings.yaml`), **Schedules** (cron & proactive triggers), **Telemetry** (CPU/RAM/disk/latency/logs), and **Approvals** (live risk gate & audit viewer), plus 4 HUD themes (`cyan`/`blue`/`ember`/`ice`), Command Palette (`Ctrl+K`), Mini-Orb PiP, and pass `--no-tray` when running headless or without Win32 tray. `--live-cli` defaults to speaker-safe `half_duplex` EchoGuard (pass `--headphones` when wearing headphones for voice barge-in; pass `--google-search` only on billed tiers; pass `--incognito` for read-only privacy mode; pass `--vision` to explicitly enable Tier-3 opt-in screen vision on launch; pass `--offline` to launch pinned in local `OFFLINE_MODE`). Say **"go to sleep"** / **"thoongu"** to sleep and **"Hey Jarvis"** to wake. Built-in Inch 7–20 capabilities cover Windows telemetry/volume/brightness/power, apps & windows, **semantic Windows UI Automation (`inspect_ui_controls`, `control_ui_element`) and Desktop App Bridges (`explorer_context`, `media_control`, `office_bridge`)**, **isolated Chrome/Edge CDP Browser Automation (`browser_tabs`, `browser_navigate`, `browser_inspect_dom`, `browser_act`)**, **guided App Connector Gallery** (GitHub, Google Workspace Gmail App Password IMAP/SMTP + OAuth2 Calendar/Drive/Contacts/Tasks, Telegram, Notion, Discord/Slack Webhooks + 1-click curated MCP presets) and **declarative Custom REST/Webhook Builder (`data/connectors.json`, `conn_*` tools with DPAPI `${SECRET}` resolution)**, **Scheduled Routines & Proactive Event Workflows (`manage_workflows`, pure-Python 5-field cron/interval + battery/CPU/clipboard/window/PathGuard folder triggers + `gemini-4-hydrogen`/`ollama` briefing summaries + quiet-hours & unattended Tier-2 rails stored in `data/workflows.json` & SQLite `workflow_runs`)**, **Local RAG Document Workspace (`ingest_documents`, `rag_search`, `rag_list_documents`, `rag_delete_document`)**, **Desktop Onboarding & Windows `.lnk` / HKCU autostart (`pythonw.exe -m jarvis.main --gui`)**, Open-Meteo weather + `$0` DuckDuckGo `web_search` + SSRF-safe webpage reading (with untrusted prompt-injection boundary tagging), SQLite timers/alarms/reminders/notes, `PathGuard`-protected files/Recycle Bin/Unicode clipboard, obfuscation-hardened PowerShell, Tier-2 Win32 UI automation, 3-layer local memory (Working + SQLite FTS5 + cached ONNX vectors + `profile_history` + sleep consolidation), Tier-3 opt-in screen vision (`mss` + Pillow Lanczos JPEG diff-gated streaming + sensitive-window blocklist, auto-resetting OFF on sleep/exit), drop-in local Python plugins (`plugins/<id>/plugin.json` + `register_tools`, disabled by default with Tier-2 confirm ceiling and live `gemini-4-live` hot-reload), external MCP servers (`stdio` / `streamable-http`, namespaced `mcp_<server>_<tool>`, default Tier-2 confirm, see `config/mcp_servers.example.json`), and automatic **Offline Fallback** via local `ollama` (`qwen2.5:3b`) + Windows SAPI5/WinRT TTS (`David` / `Valluvar ta-IN`) + SAPI5/optional `faster-whisper` STT with curated local tool execution and automatic cloud recovery. Slash commands: `/tools`, `/plugins [list|enable|disable|reload|tier]`, `/mcp [list|add|enable|disable|reconnect|remove|tier]`, `/gallery [list|enable|disable|install]`, `/rest [list|toggle|remove]`, `/workflows [list|templates|install|enable|disable|run|remove|history]`, `/browser`, `/audit`, `/alerts`, `/notes`, `/dismiss [id]`, `/memory [query]`, `/incognito [on|off]`, `/forget <query>`, `/consolidate`, `/vision [on [target]|off|snap [target]|target <name>]`, `/approve` (`y`), `/deny` (`n`), `/sleep`, `/wake`, `/offline`, `/online`, `/stop` (or `Enter` while speaking), `/lang <adaptive|english|tamil>`, `/voice <id>`, `/thinking <minimal|low|medium|high>`, `/mute`, `/unmute`, `/halfduplex`, `/flush`, `/quit`.

## Upgrades Added (Inches 26–30)

- **Local Neural Voice & Streaming Offline AI (`offline_tts.py`, `offline_fallback.py`)**: Optional `kokoro-onnx` neural TTS (under `[project.optional-dependencies] neural-tts`), persistent warm WinRT/SAPI5 synthesis worker with Tamil voice fallback (`Microsoft Valluvar`), NDJSON sentence-streamed Ollama replies, local Ollama Vision (`offline.ollama_vision_model`), plus Gemini Live affective/proactive flags & session token tracking.
- **Always-On Telegram Bot Gateway (`telegram_gateway.py`)**: Async long-polling daemon (`telegram` config + DPAPI `TELEGRAM_BOT_TOKEN`) with 6-digit phone pairing (`/pair <code>`), remote command/alert/reply routing, and interactive Tier-2 1-tap / Tier-3 2-step inline Approve/Deny buttons.
- **WinRT OCR, RAG v2 & Proactive Memory (`winrt_ocr.py`, `rag/`, `memory/`)**: Native `Windows.Media.Ocr` `read_screen_text` tool (respecting `is_sensitive_window`), AST Python & symbol-boundary TypeScript/JS/QML chunking, `.pptx` slide & image OCR extraction, debounced watched folders (`rag.watched_folders`), rollover memory micro-consolidation with `MemoryConflictEvent`, and expanded multi-source `morning_briefing`.
- **Native Studio Enhancements & Windows Onboarding (`native_app/`, `scripts/`)**: Floating always-on-top `MiniOrbWindow.qml` command pill, interactive `RichResultCard.qml` chat cards, lightweight 24h CPU/RAM/audit sparklines, 4-step `OnboardingWizardModal.qml`, `--app` default launcher shortcuts, WDAC-safe `scripts/bootstrap_windows.ps1` + `scripts/installer.iss`, and `windows-desktop-ci` workflow.
