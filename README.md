# JARVIS v1

A zero-budget, low-latency, security-hardened personal voice assistant built from scratch in Python.

## Core Capabilities (Planned Across 15 Inches)
- **Live Voice Engine**: `gemini-4-live` (`v1beta` WebSocket Live API) for native English, Tamil, and Tanglish conversation.
- **Lifecycle**: Continuous listening when Awake -> explicit sleep command -> zero-cloud local wake-word listening when Sleeping.
- **Intelligent Memory**: 3-layer local SQLite + FTS5 + multilingual ONNX semantic recall.
- **PC Control & Extensibility**: 3-tier risk guardrails, built-in Windows/Web/Vision tools, local Python plugins, and dynamic MCP servers.
- **Futuristic GUI**: Native `PySide6` (Qt 6 / QML) HUD and floating Arc-Reactor orb.

## Inch 1–12 Quickstart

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
uv run python -m pytest -v
uv run python -m ruff check src tests
```

`--gui` launches the PySide6 translucent dark-glass **Floating Arc-Reactor Orb** in the corner (click or press **`Ctrl+Shift+J`** to expand/collapse the **Command Center HUD** with **Live**, **Memory Inspector**, **Audit Viewer**, and **Settings Drawer** views, `ConfirmationModal` overlay for Tier-2/3 approvals with `Y`/`N` shortcuts & redacted args, `Nirmala UI` Tamil/Tanglish/English transcript stream, live audio device/voice switching with persistence to `data/user_settings.yaml`, and Windows System Tray menu; closing the HUD collapses back to the orb). `--live-cli` defaults to speaker-safe `half_duplex` EchoGuard (pass `--headphones` when wearing headphones for voice barge-in; pass `--google-search` only on billed tiers; pass `--incognito` for read-only privacy mode; pass `--vision` to explicitly enable Tier-3 opt-in screen vision on launch). Say **"go to sleep"** / **"thoongu"** to sleep and **"Hey Jarvis"** to wake. Built-in Inch 7–10 tools cover Windows telemetry/volume/brightness/power, apps & windows, Open-Meteo weather + `$0` DuckDuckGo `web_search` + SSRF-safe webpage reading, SQLite timers/alarms/reminders/notes, `PathGuard`-protected files/Recycle Bin/Unicode clipboard, denylist-hardened PowerShell, Tier-2 Win32 UI automation, 3-layer local memory (Working + SQLite FTS5 + multilingual ONNX vectors + sleep consolidation), and Tier-3 opt-in screen vision (`mss` + Pillow Lanczos JPEG diff-gated streaming + sensitive-window blocklist, auto-resetting OFF on sleep/exit). Slash commands: `/tools`, `/audit`, `/alerts`, `/notes`, `/dismiss [id]`, `/memory [query]`, `/incognito [on|off]`, `/forget <query>`, `/consolidate`, `/vision [on [target]|off|snap [target]|target <name>]`, `/approve` (`y`), `/deny` (`n`), `/sleep`, `/wake`, `/stop` (or `Enter` while speaking), `/lang <adaptive|english|tamil>`, `/voice <id>`, `/thinking <minimal|low|medium|high>`, `/mute`, `/unmute`, `/halfduplex`, `/flush`, `/quit`.
