# JARVIS v1

A zero-budget, low-latency, security-hardened personal voice assistant built from scratch in Python.

## Core Capabilities (Planned Across 15 Inches)
- **Live Voice Engine**: `gemini-4-live` (`v1beta` WebSocket Live API) for native English, Tamil, and Tanglish conversation.
- **Lifecycle**: Continuous listening when Awake -> explicit sleep command -> zero-cloud local wake-word listening when Sleeping.
- **Intelligent Memory**: 3-layer local SQLite + FTS5 + multilingual ONNX semantic recall.
- **PC Control & Extensibility**: 3-tier risk guardrails, built-in Windows/Web/Vision tools, local Python plugins, and dynamic MCP servers.
- **Futuristic GUI**: Native `PySide6` (Qt 6 / QML) HUD and floating Arc-Reactor orb.

## Inch 1–15 Complete Quickstart

```powershell
uv sync --python 3.11
uv run python -m jarvis.main --check-env
uv run python -m jarvis.main --list-audio
uv run python -m jarvis.main --list-voices --voice-lang ta-IN
uv run python -m jarvis.main --audio-smoke --seconds 3
uv run python -m jarvis.main --gui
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

`--gui` launches the PySide6 translucent dark-glass **Floating Arc-Reactor Orb** in the corner (click or press **`Ctrl+Shift+J`** to expand/collapse the **Command Center HUD** with **Live**, **Memory Inspector** including revision history/revert + JSON backup export/import, **Audit Viewer**, **Plugins / MCP**, and **Settings Drawer** views, `ConfirmationModal` overlay for Tier-2 1x & Tier-3 2x-warning approvals with `Y`/`N` shortcuts & redacted args, per-tool **PC Control Risk Ranking** (`Tier 1 Allow` / `Tier 2 Ask 1x` / `Tier 3 Ask 2x` / `Disabled`), Windows DPAPI encrypted `GEMINI_API_KEY` storage, `Nirmala UI` Tamil/Tanglish/English transcript stream, live audio device/voice switching with persistence to `data/user_settings.yaml`, local Python plugin enable/disable/trust/hot-reload via `data/plugins_state.json`, dynamic `stdio` & `streamable-http` MCP servers via `data/mcp_servers.json` with `${ENV_VAR}` secret expansion, amethyst `OFFLINE` toggle/recovery, and Windows System Tray menu; closing the HUD collapses back to the orb). `--live-cli` defaults to speaker-safe `half_duplex` EchoGuard (pass `--headphones` when wearing headphones for voice barge-in; pass `--google-search` only on billed tiers; pass `--incognito` for read-only privacy mode; pass `--vision` to explicitly enable Tier-3 opt-in screen vision on launch; pass `--offline` to launch pinned in local `OFFLINE_MODE`). Say **"go to sleep"** / **"thoongu"** to sleep and **"Hey Jarvis"** to wake. Built-in Inch 7–19 capabilities cover Windows telemetry/volume/brightness/power, apps & windows, **semantic Windows UI Automation (`inspect_ui_controls`, `control_ui_element`) and Desktop App Bridges (`explorer_context`, `media_control`, `office_bridge`)**, **isolated Chrome/Edge CDP Browser Automation (`browser_tabs`, `browser_navigate`, `browser_inspect_dom`, `browser_act`)**, **guided App Connector Gallery** (GitHub, Google Workspace Gmail & Calendar PKCE OAuth2, Telegram, Notion, Discord/Slack Webhooks + 1-click curated MCP presets) and **declarative Custom REST/Webhook Builder (`data/connectors.json`, `conn_*` tools with DPAPI `${SECRET}` resolution)**, **Scheduled Routines & Proactive Event Workflows (`manage_workflows`, pure-Python 5-field cron/interval + battery/CPU/clipboard/window/PathGuard folder triggers + `gemini-4-hydrogen`/`ollama` briefing summaries + quiet-hours & unattended Tier-2 rails stored in `data/workflows.json` & SQLite `workflow_runs`)**, Open-Meteo weather + `$0` DuckDuckGo `web_search` + SSRF-safe webpage reading (with untrusted prompt-injection boundary tagging), SQLite timers/alarms/reminders/notes, `PathGuard`-protected files/Recycle Bin/Unicode clipboard, obfuscation-hardened PowerShell, Tier-2 Win32 UI automation, 3-layer local memory (Working + SQLite FTS5 + cached ONNX vectors + `profile_history` + sleep consolidation), Tier-3 opt-in screen vision (`mss` + Pillow Lanczos JPEG diff-gated streaming + sensitive-window blocklist, auto-resetting OFF on sleep/exit), drop-in local Python plugins (`plugins/<id>/plugin.json` + `register_tools`, disabled by default with Tier-2 confirm ceiling and live `gemini-4-live` hot-reload), external MCP servers (`stdio` / `streamable-http`, namespaced `mcp_<server>_<tool>`, default Tier-2 confirm, see `config/mcp_servers.example.json`), and automatic **Offline Fallback** via local `ollama` (`qwen2.5:3b`) + Windows SAPI5/WinRT TTS (`David` / `Valluvar ta-IN`) + SAPI5/optional `faster-whisper` STT with curated local tool execution and automatic cloud recovery. Slash commands: `/tools`, `/plugins [list|enable|disable|reload|tier]`, `/mcp [list|add|enable|disable|reconnect|remove|tier]`, `/gallery [list|enable|disable|install]`, `/rest [list|toggle|remove]`, `/workflows [list|templates|install|enable|disable|run|remove|history]`, `/browser`, `/audit`, `/alerts`, `/notes`, `/dismiss [id]`, `/memory [query]`, `/incognito [on|off]`, `/forget <query>`, `/consolidate`, `/vision [on [target]|off|snap [target]|target <name>]`, `/approve` (`y`), `/deny` (`n`), `/sleep`, `/wake`, `/offline`, `/online`, `/stop` (or `Enter` while speaking), `/lang <adaptive|english|tamil>`, `/voice <id>`, `/thinking <minimal|low|medium|high>`, `/mute`, `/unmute`, `/halfduplex`, `/flush`, `/quit`.
