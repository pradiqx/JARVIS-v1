"""Grounded Hybrid AI Feature Guide powering the F1 / '?' slide-over drawer in --app."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from jarvis.config.logging_setup import get_logger
from jarvis.config.settings import JarvisSettings

logger = get_logger("jarvis.native_app.feature_guide")

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "can",
        "do",
        "for",
        "how",
        "i",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "the",
        "this",
        "to",
        "use",
        "what",
        "where",
        "which",
        "with",
    }
)


@dataclass(frozen=True)
class FeatureEntry:
    """One verified, deep-linkable feature inside the JARVIS Native Qt 6 Desktop App."""

    id: str
    title: str
    location: str
    summary: str
    how_to: str
    keywords: tuple[str, ...]
    tab_index: int
    sub_tab_index: int = 0
    target: str = ""
    button_label: str = "Take me there"


FEATURE_CATALOG: tuple[FeatureEntry, ...] = (
    FeatureEntry(
        id="home_command",
        title="Home & Command Center",
        location="Home & Command (Ctrl+1)",
        summary="Live voice waveform, quick text prompt, system pulse, timers, and activity feed.",
        how_to=(
            "Type in the prompt box or click Pause/Wake in the top bar to talk. "
            "CPU, RAM, battery, and active reminders update live on the right."
        ),
        keywords=("home", "dashboard", "pulse", "cpu", "ram", "waveform", "start", "overview"),
        tab_index=0,
        button_label="Open Home",
    ),
    FeatureEntry(
        id="audio_devices",
        title="Microphone, Speakers & EchoGuard",
        location="Audio & Voice → Devices (Ctrl+2)",
        summary="Pick input/output audio devices and switch EchoGuard echo cancellation modes.",
        how_to=(
            "Open Audio & Voice → first sub-tab. Select your mic or speaker dropdown "
            "and click an EchoGuard mode card (Half Duplex, Strict, or Full Duplex)."
        ),
        keywords=("mic", "microphone", "speaker", "audio", "device", "echo", "headset", "input"),
        tab_index=1,
        sub_tab_index=0,
        button_label="Open Audio Devices",
    ),
    FeatureEntry(
        id="voice_library",
        title="Voice Library",
        location="Audio & Voice → Voice Library (Ctrl+2)",
        summary="Browse and filter Gemini Live prebuilt voices by language or style.",
        how_to=(
            "Open Audio & Voice → second sub-tab, filter by language (English/Tamil), "
            "and click a voice to save it as your default speaker."
        ),
        keywords=("voice", "voices", "tamil", "english", "accent", "tts", "speak", "sound"),
        tab_index=1,
        sub_tab_index=2,
        button_label="Open Voice Library",
    ),
    FeatureEntry(
        id="ai_tuning_uncensored",
        title="Direct Style, Uncensored Ollama, Hotkey & Instructions",
        location="Audio & Voice → AI & Tuning (Ctrl+2)",
        summary=(
            "Configure persona style, custom instructions, Gemini content filter, "
            "global hotkey, and local Ollama models (including uncensored models)."
        ),
        how_to=(
            "Choose 'Direct & Unfiltered' for terse responses, edit Custom System Instructions, "
            "pick Gemini API Content Filter (note: applies to text calls; Live WebSockets reject "
            "safetySettings), or select an uncensored local Ollama model such as dolphin3."
        ),
        keywords=(
            "uncensored",
            "direct",
            "filter",
            "safety",
            "custom",
            "instruction",
            "persona",
            "ollama",
            "dolphin",
            "offline",
            "hotkey",
            "shortcut",
            "tanglish",
            "language",
            "vad",
            "wake",
            "whisper",
            "kokoro",
            "affective",
            "proactive",
        ),
        tab_index=1,
        sub_tab_index=3,
        button_label="Open AI & Tuning",
    ),
    FeatureEntry(
        id="pc_controls",
        title="PC Volume, Brightness, Media & Power",
        location="PC & Browser → System Controls (Ctrl+3)",
        summary="Adjust Windows volume, mute, brightness, media playback, and power actions.",
        how_to=(
            "Use the Volume and Brightness sliders, Play/Pause/Next media buttons, "
            "or Screen Vision toggle to share your screen with JARVIS."
        ),
        keywords=(
            "volume",
            "mute",
            "brightness",
            "screen",
            "vision",
            "ocr",
            "power",
            "sleep",
            "shutdown",
            "restart",
            "media",
            "music",
            "spotify",
        ),
        tab_index=2,
        sub_tab_index=0,
        button_label="Open PC Controls",
    ),
    FeatureEntry(
        id="apps_windows",
        title="Apps & Running Windows",
        location="PC & Browser → Apps & Windows (Ctrl+3)",
        summary="Search Start Menu apps, launch programs, and focus or close open desktop windows.",
        how_to=(
            "Type in the search field to filter apps or live windows, then click Launch, "
            "Focus, or Close."
        ),
        keywords=(
            "app",
            "apps",
            "launch",
            "open",
            "window",
            "windows",
            "focus",
            "close",
            "program",
        ),
        tab_index=2,
        sub_tab_index=1,
        button_label="Open Apps & Windows",
    ),
    FeatureEntry(
        id="browser_cdp",
        title="Browser Tabs & CDP Automation",
        location="PC & Browser → Browser (Ctrl+3)",
        summary="View, open, navigate, and close tabs in JARVIS's isolated Chromium session.",
        how_to=(
            "Enter a URL and click New Tab or Navigate to control the isolated browser profile "
            "over CDP."
        ),
        keywords=("browser", "chrome", "edge", "tab", "tabs", "url", "website", "cdp"),
        tab_index=2,
        sub_tab_index=2,
        button_label="Open Browser Control",
    ),
    FeatureEntry(
        id="files_clipboard",
        title="File Explorer & Clipboard",
        location="PC & Browser → Files & Clipboard (Ctrl+3)",
        summary="Browse folders, edit text files, delete files, and read/write the clipboard.",
        how_to=(
            "Pick a folder or click a file to edit it on the right. "
            "Use Read/Write Clipboard for quick clipboard sync."
        ),
        keywords=("file", "files", "folder", "explorer", "edit", "clipboard", "copy", "delete"),
        tab_index=2,
        sub_tab_index=3,
        button_label="Open Files & Clipboard",
    ),
    FeatureEntry(
        id="workspace_gmail",
        title="Gmail Inbox, Compose & Drafts",
        location="Workspace → Mail / Compose (Ctrl+4)",
        summary="Read, search, star, mark read, draft, and send Gmail via OAuth or App Password.",
        how_to=(
            "Connect Google OAuth or an App Password on the setup card, browse messages in "
            "Inbox, or switch to Compose to write and send replies."
        ),
        keywords=("gmail", "email", "mail", "inbox", "draft", "send", "reply", "star", "oauth"),
        tab_index=3,
        sub_tab_index=0,
        button_label="Open Gmail",
    ),
    FeatureEntry(
        id="workspace_calendar",
        title="Google Calendar Events",
        location="Workspace → Calendar (Ctrl+4)",
        summary="List, search, and create Google Calendar events.",
        how_to="Open Workspace → Calendar, enter a filter query, or fill in a new event.",
        keywords=("calendar", "event", "meeting", "schedule", "google calendar"),
        tab_index=3,
        sub_tab_index=2,
        button_label="Open Calendar",
    ),
    FeatureEntry(
        id="workspace_drive",
        title="Google Drive Files",
        location="Workspace → Drive (Ctrl+4)",
        summary="Search and inspect files stored in Google Drive.",
        how_to="Open Workspace → Drive and search by filename to inspect Drive items.",
        keywords=("drive", "google drive", "cloud file", "docs"),
        tab_index=3,
        sub_tab_index=3,
        button_label="Open Drive",
    ),
    FeatureEntry(
        id="workspace_notes_timers",
        title="Reminders, Timers & Notes",
        location="Workspace → Notes & Timers (Ctrl+4)",
        summary="Create timers, alarms, reminders, tasks, and quick notes.",
        how_to=(
            "Add a reminder title and minutes or clock time, or jot a quick note/task below. "
            "Deleted notes show a 6-second Undo toast."
        ),
        keywords=("reminder", "timer", "alarm", "note", "notes", "task", "tasks", "todo"),
        tab_index=3,
        sub_tab_index=4,
        button_label="Open Notes & Timers",
    ),
    FeatureEntry(
        id="telegram_gateway",
        title="Telegram Bot Gateway",
        location="Workspace → Telegram (Ctrl+4)",
        summary="Control JARVIS from your phone and approve Tier-2/3 actions remotely on Telegram.",
        how_to=(
            "Paste your BotFather token, enable the gateway, generate a 6-digit pairing code, "
            "and send `/pair <code>` to your bot in Telegram."
        ),
        keywords=("telegram", "phone", "mobile", "bot", "remote", "pair", "pairing"),
        tab_index=3,
        sub_tab_index=5,
        button_label="Open Telegram Gateway",
    ),
    FeatureEntry(
        id="extensions_gallery",
        title="App Gallery Connectors",
        location="Tools & Extensions → App Gallery (Ctrl+5)",
        summary="1-click setup for built-in connectors such as GitHub, Notion, and Google.",
        how_to="Choose an app card, enter its encrypted API key or OAuth credentials, and enable.",
        keywords=("gallery", "connector", "github", "notion", "integration", "connect"),
        tab_index=4,
        sub_tab_index=0,
        button_label="Open App Gallery",
    ),
    FeatureEntry(
        id="extensions_plugins",
        title="Local Python Plugins",
        location="Tools & Extensions → Plugins (Ctrl+5)",
        summary="Enable, disable, reload, and set trust ceilings for local Python plugins.",
        how_to="Open Tools & Extensions → Plugins to inspect loaded plugins and toggle them.",
        keywords=("plugin", "plugins", "python", "extension", "reload"),
        tab_index=4,
        sub_tab_index=1,
        button_label="Open Plugins",
    ),
    FeatureEntry(
        id="extensions_mcp",
        title="MCP Servers",
        location="Tools & Extensions → Plugins & MCP (Ctrl+5)",
        summary="Add, connect, disconnect, and inspect stdio or Streamable HTTP MCP servers.",
        how_to=(
            "Enter server ID, name, command/URL, and arguments (quoted Windows paths with spaces "
            "are supported), then click Add & Connect."
        ),
        keywords=("mcp", "server", "stdio", "http", "model context"),
        tab_index=4,
        sub_tab_index=1,
        button_label="Open Plugins & MCP",
    ),
    FeatureEntry(
        id="extensions_tools",
        title="REST Connectors & Tool Studio",
        location="Tools & Extensions → Tool Studio (Ctrl+5)",
        summary="Register custom REST connectors and test any registered tool with a schema form.",
        how_to=(
            "Search for a tool on the left, fill its auto-generated parameters on the right, "
            "and click Run Action. Execution still obeys Security & Action Tiers."
        ),
        keywords=("tool", "tools", "studio", "rest", "api", "runner", "test", "execute", "schema"),
        tab_index=4,
        sub_tab_index=3,
        button_label="Open Tool Studio",
    ),
    FeatureEntry(
        id="security_memory",
        title="Personal Memory & Undo",
        location="Security & Memory → Memory (Ctrl+6)",
        summary="Search, add, organize, export/import, revert, or forget saved facts.",
        how_to=(
            "Use the search bar for semantic recall, add facts above, or click Forget "
            "(with a 6-second Undo toast to restore it immediately)."
        ),
        keywords=("memory", "fact", "facts", "remember", "forget", "backup", "export", "import"),
        tab_index=5,
        sub_tab_index=0,
        button_label="Open Memory",
    ),
    FeatureEntry(
        id="action_tiers",
        title="Action Tiers (T1 / T2 / T3 / Off)",
        location="Security & Memory → Action Tiers (Ctrl+6)",
        summary=(
            "Set any action or whole category to T1 Auto-allow, T2 Ask once, T3 Ask twice, "
            "or Off in one click. Manual choices survive Safety Preset switches."
        ),
        how_to=(
            "Open Security & Memory → Action Tiers. Click T1, T2, T3, or Off pills on any row, "
            "or use category bulk buttons (All T1 / All T2 / All T3 / Reset)."
        ),
        keywords=(
            "tier",
            "tiers",
            "t1",
            "t2",
            "t3",
            "tier1",
            "tier2",
            "tier3",
            "permission",
            "permissions",
            "approval",
            "confirm",
            "restricted",
            "auto",
            "allow",
            "disable",
            "off",
            "preset",
            "autonomous",
            "cautious",
            "balanced",
            "bulk",
        ),
        tab_index=5,
        sub_tab_index=1,
        button_label="Open Action Tiers",
    ),
    FeatureEntry(
        id="keys_guardrails",
        title="DPAPI Keys, Allowed Folders & Shell Rules",
        location="Security & Memory → Keys & Rules (Ctrl+6)",
        summary=(
            "Store encrypted Windows DPAPI API keys, allow/block folder roots, "
            "blocked shell patterns, default MCP tier, confirmation timeout, and vision opt-in."
        ),
        how_to=(
            "Add keys under Encrypted Local Keys (values are never shown again). "
            "Click 'Allow Home (~)' or 'Add Folder...' to expand file access, or add blocked paths."
        ),
        keywords=(
            "key",
            "keys",
            "api",
            "secret",
            "secrets",
            "dpapi",
            "folder",
            "root",
            "path",
            "block",
            "blocked",
            "shell",
            "guardrail",
            "guardrails",
            "timeout",
            "panic",
            "privacy",
        ),
        tab_index=5,
        sub_tab_index=2,
        button_label="Open Keys & Rules",
    ),
    FeatureEntry(
        id="audit_log",
        title="Activity & Approval Audit Log",
        location="Security & Memory → Audit (Ctrl+6)",
        summary="Inspect, filter, and export CSV history of every allowed and blocked tool call.",
        how_to="Search by tool or outcome, filter by risk tier, or click Export CSV.",
        keywords=("audit", "history", "log", "logs", "security log", "csv", "blocked"),
        tab_index=5,
        sub_tab_index=3,
        button_label="Open Audit Log",
    ),
    FeatureEntry(
        id="setup_readiness",
        title="Setup, Autostart & Readiness Checks",
        location="Security & Memory → Readiness (Ctrl+6)",
        summary=(
            "Toggle Windows startup, install shortcuts, run preflight checks, or open the wizard."
        ),
        how_to="Toggle Windows autostart, create Desktop shortcuts, or click Setup Wizard.",
        keywords=("setup", "readiness", "autostart", "startup", "shortcut", "desktop", "install"),
        tab_index=5,
        sub_tab_index=4,
        button_label="Open Readiness",
    ),
    FeatureEntry(
        id="workflows",
        title="Scheduled Workflows & Briefings",
        location="Schedules & Health → Routines (Ctrl+7)",
        summary=(
            "Create cron/interval/event routines such as Morning Briefing or Clipboard Assistant."
        ),
        how_to="Pick a template or fill in a routine name + schedule, then toggle or Run Now.",
        keywords=("workflow", "workflows", "routine", "cron", "schedule", "briefing", "morning"),
        tab_index=6,
        sub_tab_index=0,
        button_label="Open Routines",
    ),
    FeatureEntry(
        id="rag_docs",
        title="Local Document Search (RAG)",
        location="Schedules & Health → Documents (Ctrl+7)",
        summary=(
            "Index local PDFs, Word docs, code, and images so JARVIS can answer with citations."
        ),
        how_to="Click Index Folder/File, then search your indexed knowledge base below.",
        keywords=(
            "rag",
            "document",
            "documents",
            "pdf",
            "index",
            "knowledge",
            "citation",
            "search",
        ),
        tab_index=6,
        sub_tab_index=1,
        button_label="Open Documents",
    ),
    FeatureEntry(
        id="telemetry_logs",
        title="System Telemetry & Live Logs",
        location="Schedules & Health → Health & Logs (Ctrl+7)",
        summary=(
            "Check 24h CPU/RAM sparklines, disk space, token usage, Ollama status, and app logs."
        ),
        how_to="Open Schedules & Health → Health & Logs and filter log lines by keyword.",
        keywords=("telemetry", "health", "logs", "disk", "tokens", "usage", "debug", "error"),
        tab_index=6,
        sub_tab_index=2,
        button_label="Open Health & Logs",
    ),
    FeatureEntry(
        id="shortcuts_palette",
        title="Command Palette & Keyboard Shortcuts",
        location="Global Shortcuts",
        summary=(
            "Jump anywhere fast: Ctrl+K Command Palette, Ctrl+1..7 tabs, F1 Feature Guide, "
            "Ctrl+/ Chat Drawer, Ctrl+M Mute Mic, Ctrl+F Search, Ctrl+Shift+D Theme."
        ),
        how_to="Press Ctrl+K to search any tab, quick action, or tool instantly.",
        keywords=("shortcut", "shortcuts", "keyboard", "ctrl+k", "palette", "f1", "dark", "theme"),
        tab_index=0,
        target="palette",
        button_label="Open Ctrl+K Palette",
    ),
    FeatureEntry(
        id="mini_orb",
        title="Floating Mini-Orb",
        location="Top Bar Sparkles Icon",
        summary="Compact always-on-top floating voice pill when you minimize the main studio.",
        how_to="Click the sparkles icon in the top-right bar (or toggle it from Ctrl+K).",
        keywords=("orb", "mini", "floating", "pill", "overlay", "compact", "minimize"),
        tab_index=0,
        target="mini_orb",
        button_label="Toggle Mini-Orb",
    ),
    FeatureEntry(
        id="onboarding_wizard",
        title="4-Step First-Run Setup Wizard",
        location="Guided Setup Modal",
        summary="Walks through Gemini API key, Audio/Ollama check, Safety preset, and shortcuts.",
        how_to="Click 'Open Setup Wizard' below to re-run guided configuration anytime.",
        keywords=("wizard", "onboarding", "first run", "getting started", "setup"),
        tab_index=5,
        sub_tab_index=4,
        target="wizard",
        button_label="Open Setup Wizard",
    ),
)

_TAB_NAMES: dict[int, str] = {
    0: "Home & Command",
    1: "Audio & Voice",
    2: "PC & Browser",
    3: "Workspace",
    4: "Tools & Extensions",
    5: "Security & Memory",
    6: "Schedules & Health",
}


def context_label(current_tab: int, current_sub_tab: int = 0) -> str:
    """Return friendly label for the screen the user is currently viewing."""
    tab_title = _TAB_NAMES.get(int(current_tab), "Home & Command")
    for entry in FEATURE_CATALOG:
        if (
            entry.tab_index == int(current_tab)
            and entry.sub_tab_index == int(current_sub_tab)
            and "→" in entry.location
        ):
            sub = entry.location.split("→", 1)[1].split("(", 1)[0].strip()
            return f"{tab_title} → {sub}"
    return tab_title


def starter_questions_for(current_tab: int, current_sub_tab: int = 0) -> list[str]:
    """Return 3 context-aware quick starter prompts for the active screen."""
    if int(current_tab) == 5 and int(current_sub_tab) == 1:
        return [
            "How do T1, T2, T3, and Off differ?",
            "Will changing presets wipe my custom tiers?",
            "How do I reset one category?",
        ]
    if int(current_tab) == 5:
        return [
            "Where can I change action tiers to 1, 2, or 3?",
            "How do I add a DPAPI API key?",
            "How do I allow JARVIS to access my Home folder?",
        ]
    if int(current_tab) == 1:
        return [
            "How do I use an uncensored local Ollama model?",
            "Where do I change the global hotkey?",
            "How do I stop echo when speakers are on?",
        ]
    if int(current_tab) == 3:
        return [
            "How do I connect Telegram for phone approvals?",
            "How do I set up Gmail OAuth or App Password?",
            "Where are my timers and notes?",
        ]
    if int(current_tab) == 4:
        return [
            "How do I connect an MCP server?",
            "How do I test a tool manually?",
            "Where do I add a GitHub or Notion connector?",
        ]
    if int(current_tab) == 6:
        return [
            "How do I index local PDFs for citations?",
            "How do I set up a Morning Briefing routine?",
            "Where can I view live logs and token usage?",
        ]
    return [
        "Where do I change action tiers to 1, 2, or 3?",
        "How do I make responses direct or run uncensored Ollama?",
        "How do I connect Telegram or Gmail?",
    ]


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok and tok not in _STOP_WORDS]


def rank_features(
    query: str,
    *,
    current_tab: int = 0,
    current_sub_tab: int = 0,
    top_k: int = 3,
) -> list[FeatureEntry]:
    """Deterministically rank the top grounded JARVIS features matching `query`."""
    raw_q = query.strip().lower()
    tokens = _tokenize(raw_q)
    # Recognize shorthand like "tier 1", "tier 2", "tier 3"
    if "tier 1" in raw_q or "tier1" in raw_q or (re.search(r"\b1\b", raw_q) and "tier" in raw_q):
        tokens.append("t1")
    if "tier 2" in raw_q or "tier2" in raw_q or (re.search(r"\b2\b", raw_q) and "tier" in raw_q):
        tokens.append("t2")
    if "tier 3" in raw_q or "tier3" in raw_q or (re.search(r"\b3\b", raw_q) and "tier" in raw_q):
        tokens.append("t3")

    scored: list[tuple[float, int, FeatureEntry]] = []
    for idx, entry in enumerate(FEATURE_CATALOG):
        score = 0.0
        hay_title = entry.title.lower()
        hay_body = f"{entry.location} {entry.summary} {entry.how_to}".lower()
        kw_set = {k.lower() for k in entry.keywords}
        for tok in tokens:
            if tok in kw_set:
                score += 6.0
            elif any(tok in kw for kw in kw_set if len(tok) >= 3):
                score += 3.0
            if tok in hay_title:
                score += 4.0
            if tok in hay_body:
                score += 1.5
        if entry.tab_index == int(current_tab):
            score += 0.8
            if entry.sub_tab_index == int(current_sub_tab):
                score += 0.6
        if not tokens and entry.tab_index == int(current_tab):
            score += 2.0
        if score > 0:
            scored.append((score, -idx, entry))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if not scored:
        fallback = [e for e in FEATURE_CATALOG if e.tab_index == int(current_tab)]
        return (fallback or list(FEATURE_CATALOG))[:top_k]
    return [entry for _score, _neg_idx, entry in scored[:top_k]]


def _format_catalog_answer(matches: list[FeatureEntry], query: str) -> str:
    if not matches:
        return (
            "Press Ctrl+K to jump to any tab, quick action, or tool. "
            "Ask about a specific feature like Action Tiers, Telegram, Ollama, or DPAPI keys."
        )
    top = matches[0]
    lines = [f"{top.title} — {top.location}.", top.how_to]
    if len(matches) > 1 and query.strip():
        also = ", ".join(m.title for m in matches[1:3])
        lines.append(f"Related: {also}.")
    return " ".join(lines)


def _build_guide_prompt(
    query: str,
    matches: list[FeatureEntry],
    *,
    current_tab: int,
    current_sub_tab: int,
) -> str:
    facts = "\n".join(
        f"- {m.title} ({m.location}): {m.summary} How to use: {m.how_to}" for m in matches
    )
    where = context_label(current_tab, current_sub_tab)
    return (
        "You are the concise, accurate in-app Feature Guide inside the JARVIS Desktop App.\n"
        f"User is currently viewing: {where}.\n"
        "Answer the user's question in 2-4 crisp plain-text sentences using ONLY the verified "
        "features listed below. Never invent menu names, buttons, or shortcuts.\n\n"
        f"Verified JARVIS Features:\n{facts}\n\n"
        f"Question: {query.strip()}"
    )


async def _try_gemini_guide(
    prompt: str,
    settings: JarvisSettings,
    client_factory: Callable[[str, str], Any] | None = None,
) -> str | None:
    if not settings.has_gemini_api_key or settings.gemini_api_key is None:
        return None
    try:
        from google import genai
        from google.genai import types

        from jarvis.brain.gemini_live import build_gemini_safety_settings

        api_key = settings.gemini_api_key.get_secret_value().strip()
        factory = client_factory or (
            lambda key, ver: genai.Client(api_key=key, http_options={"api_version": ver})
        )
        client = factory(api_key, settings.brain.api_version)
        cfg_kwargs: dict[str, Any] = {"temperature": 0.2}
        ss = build_gemini_safety_settings(settings.brain.gemini_safety_mode)
        if ss is not None:
            cfg_kwargs["safety_settings"] = ss
        resp = await client.aio.models.generate_content(
            model=settings.brain.consolidation_model,
            contents=prompt,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        text = str(getattr(resp, "text", "") or "").strip()
        return text or None
    except Exception as exc:
        logger.debug("feature_guide_gemini_unavailable", error=str(exc))
        return None


async def _try_ollama_guide(
    prompt: str,
    settings: JarvisSettings,
    http_factory: Callable[[float], httpx.AsyncClient] | None = None,
) -> str | None:
    base_url = settings.offline.ollama_base_url.rstrip("/")
    model = settings.offline.ollama_model
    factory = http_factory or (lambda t: httpx.AsyncClient(timeout=httpx.Timeout(t, connect=2.0)))
    try:
        async with factory(6.0) as client:
            resp = await client.post(
                f"{base_url}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            if resp.status_code >= 400:
                return None
            payload = resp.json()
        msg = payload.get("message") if isinstance(payload, dict) else None
        text = str(msg.get("content") or "").strip() if isinstance(msg, dict) else ""
        return text or None
    except Exception as exc:
        logger.debug("feature_guide_ollama_unavailable", error=str(exc))
        return None


async def answer_feature_question(
    query: str,
    settings: JarvisSettings,
    *,
    current_tab: int = 0,
    current_sub_tab: int = 0,
    gemini_client_factory: Callable[[str, str], Any] | None = None,
    ollama_http_factory: Callable[[float], httpx.AsyncClient] | None = None,
    skip_network: bool = False,
) -> dict[str, Any]:
    """Answer a feature question with grounded synthesis + clickable deep-link actions."""
    clean_q = query.strip()
    matches = rank_features(
        clean_q,
        current_tab=current_tab,
        current_sub_tab=current_sub_tab,
        top_k=3,
    )
    actions = [
        {
            "label": m.button_label,
            "tabIndex": m.tab_index,
            "subTabIndex": m.sub_tab_index,
            "target": m.target,
        }
        for m in matches
    ]
    actions_json = json.dumps(actions)

    if not skip_network and clean_q:
        prompt = _build_guide_prompt(
            clean_q,
            matches,
            current_tab=current_tab,
            current_sub_tab=current_sub_tab,
        )
        gem_text = await _try_gemini_guide(prompt, settings, gemini_client_factory)
        if gem_text:
            return {
                "answer": gem_text,
                "source": "Gemini",
                "actions": actions,
                "actionsJson": actions_json,
            }
        oll_text = await _try_ollama_guide(prompt, settings, ollama_http_factory)
        if oll_text:
            return {
                "answer": oll_text,
                "source": "Ollama",
                "actions": actions,
                "actionsJson": actions_json,
            }

    return {
        "answer": _format_catalog_answer(matches, clean_q),
        "source": "Built-in Guide",
        "actions": actions,
        "actionsJson": actions_json,
    }


__all__ = [
    "FEATURE_CATALOG",
    "FeatureEntry",
    "answer_feature_question",
    "context_label",
    "rank_features",
    "starter_questions_for",
]
