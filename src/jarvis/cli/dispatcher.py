"""Unified async command dispatcher for one-shot CLI, `--cli` shell, and `--live-cli`."""

from __future__ import annotations

import argparse
import asyncio
import json
import shlex
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from jarvis.cli.client import ControlClient, ControlClientError
from jarvis.cli.formatters import render_json, render_kv, render_table, strip_ansi
from jarvis.cli.parser import (
    CONTROL_GROUPS,
    CliParserExit,
    build_repl_parser,
)
from jarvis.cli.prompts import parse_key_value_pairs, prompt_secret, prompt_tool_args

_DEFAULT_ACTIONS: dict[str, str] = {
    "session": "status",
    "pc": "status",
    "files": "list",
    "browser": "status",
    "gmail": "list",
    "calendar": "list",
    "drive": "list",
    "tasks": "list",
    "tool": "list",
    "security": "guardrails",
    "audit": "list",
    "settings": "show",
    "secrets": "status",
    "plugins": "list",
    "mcp": "list",
    "gallery": "list",
    "rest": "list",
    "workflows": "list",
    "alerts": "list",
    "notes": "list",
    "memory": "list",
    "rag": "list",
    "vision": "status",
    "logs": "tail",
}

_TOP_LEVEL_ALIASES: dict[str, list[str]] = {
    "tools": ["tool", "list"],
    "confirmations": ["session", "confirmations"],
    "wake": ["session", "wake"],
    "sleep": ["session", "sleep"],
    "mute": ["session", "mute"],
    "unmute": ["session", "unmute"],
    "offline": ["session", "offline"],
    "online": ["session", "online"],
    "panic": ["session", "panic"],
    "stop": ["session", "stop"],
    "flush": ["session", "flush"],
    "reconnect": ["session", "reconnect"],
}


def _coerce_setting_value(raw: str) -> Any:
    txt = raw.strip()
    low = txt.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"none", "null"}:
        return ""
    try:
        return int(txt)
    except ValueError:
        pass
    try:
        return float(txt)
    except ValueError:
        return raw


def _build_nested_settings(assignments: Sequence[str], *, save_defaults: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {"save_defaults": save_defaults}
    for item in assignments:
        if "=" not in item:
            raise ValueError(f"Expected dotted key=value setting, got '{item}'.")
        dotted, raw_val = item.split("=", 1)
        parts = [p.strip() for p in dotted.split(".") if p.strip()]
        if len(parts) != 2:
            raise ValueError(f"Setting key must use <section>.<field>=<value>, got '{dotted}'.")
        section, field = parts
        sec_map = payload.setdefault(section, {})
        if not isinstance(sec_map, dict):
            raise ValueError(f"Duplicate/invalid section '{section}'.")
        sec_map[field] = _coerce_setting_value(raw_val)
    return payload


def _format_settings_text(data: dict[str, Any], section: str = "") -> str:
    if section:
        val = data.get(section)
        if isinstance(val, dict):
            return render_kv(list(val.items()), title=f"SETTINGS.{section.upper()}")
        if section in data:
            return render_kv([(section, data[section])], title="SETTINGS")
        return f"Unknown settings section '{section}'."

    blocks: list[str] = []
    meta_pairs = [
        (k, data.get(k))
        for k in ("has_gemini_api_key", "gemini_key_source", "gemini_key_conflict")
        if k in data
    ]
    if meta_pairs:
        blocks.append(render_kv(meta_pairs, title="API KEY STATUS"))
    for key, val in data.items():
        if isinstance(val, dict):
            blocks.append(render_kv(list(val.items()), title=f"SECTION: {key}"))
    return "\n\n".join(blocks)


class CliControlDispatcher:
    """Executes structured control commands across all 25 JARVIS control groups."""

    def __init__(
        self,
        client: ControlClient,
        *,
        json_mode: bool = False,
        printer: Callable[[str], None] = print,
        input_fn: Callable[[str], str] = input,
    ) -> None:
        self._client = client
        self._json_mode = bool(json_mode)
        self._printer = printer
        self._input_fn = input_fn
        self._repl_parser = build_repl_parser()

    def _emit(
        self,
        ns: argparse.Namespace,
        payload: Any,
        text_formatter: Callable[[Any], str],
    ) -> None:
        use_json = bool(getattr(ns, "json", self._json_mode))
        out = render_json(payload) if use_json else strip_ansi(text_formatter(payload))
        self._printer(out)

    @staticmethod
    def normalize_tokens(tokens: Sequence[str]) -> list[str]:
        """Expand convenience aliases and single-word group defaults cleanly."""
        if not tokens:
            return []
        cleaned = list(tokens)
        head = cleaned[0].lower()
        if head in _TOP_LEVEL_ALIASES:
            return _TOP_LEVEL_ALIASES[head] + cleaned[1:]

        if head in _DEFAULT_ACTIONS:
            non_flag = [t for t in cleaned[1:] if not t.startswith("-")]
            has_help = any(t in {"-h", "--help"} for t in cleaned[1:])
            if not non_flag and not has_help:
                return [head, _DEFAULT_ACTIONS[head], *cleaned[1:]]
        return [head, *cleaned[1:]]

    async def dispatch_line(self, raw_line: str) -> int:
        """Parse and execute a plain or slash command line inside REPL / `--live-cli`."""
        stripped = raw_line.strip()
        if not stripped:
            return 0
        if stripped.startswith("/"):
            stripped = stripped[1:].strip()
        try:
            tokens = shlex.split(stripped)
        except ValueError as exc:
            self._printer(f"Parse error: {exc}")
            return 2
        if not tokens:
            return 0

        cmd = tokens[0].lower()
        if cmd in {"help", "?"}:
            return await self._print_help(tokens[1] if len(tokens) > 1 else "")

        if cmd == "chat" and len(tokens) > 1:
            ns = argparse.Namespace(command="session", cli_action="send", text=tokens[1:])
            return await self.dispatch_namespace(ns)

        norm = self.normalize_tokens(tokens)
        try:
            ns = self._repl_parser.parse_args(norm)
        except CliParserExit as exc:
            if exc.output.strip():
                self._printer(strip_ansi(exc.output.rstrip()))
            return exc.status
        except Exception as exc:
            self._printer(f"Invalid command: {exc}")
            return 2
        return await self.dispatch_namespace(ns)

    async def _print_help(self, group: str = "") -> int:
        if group:
            try:
                self._repl_parser.parse_args([group.lower(), "--help"])
            except CliParserExit as exc:
                self._printer(strip_ansi(exc.output.rstrip()))
                return exc.status
            return 2
        self._printer(
            "JARVIS Plain-Text CLI Control Panel Commands (prefix '/' optional inside shell):\n"
            f"Groups: {', '.join(CONTROL_GROUPS)}\n"
            "Quick aliases: tools, confirmations, wake, sleep, mute, unmute, offline, online, "
            "panic, stop, flush, reconnect, chat <msg>\n"
            "Tips: Run `<group> --help` or `<group> <action> --help` for full options. "
            "Pass `--json` for JSON output. Type `quit` or `exit` to leave shell."
        )
        return 0

    async def dispatch_namespace(self, ns: argparse.Namespace) -> int:
        """Execute a parsed argparse Namespace against ControlClient."""
        group = str(getattr(ns, "command", "") or "").lower()
        try:
            handler = getattr(self, f"_cmd_{group}", None)
            if handler is None:
                self._printer(f"Unknown control group '{group}'. Run --help.")
                return 2
            await handler(ns)
            return 0
        except ControlClientError as exc:
            self._printer(f"Error ({exc.status_code or 'client'}): {exc}")
            return 1
        except (ValueError, KeyError, OSError) as exc:
            self._printer(f"Error: {exc}")
            return 1

    # ---- 1. status & 2. session ----
    async def _cmd_status(self, ns: argparse.Namespace) -> None:
        state, tele = await asyncio.gather(
            self._client.get_state(),
            self._client.get_telemetry(),
        )
        combined = {
            "state": state,
            "telemetry": tele,
            "connection": {"mode": self._client.mode, "ws_status": self._client.ws_status},
        }
        vision = dict(state.get("vision") or {})
        pending = list(state.get("pending_confirmations") or [])

        def _fmt(_: Any) -> str:
            pairs = [
                ("Connection", f"{self._client.mode} ({self._client.ws_status})"),
                ("State", state.get("state")),
                ("Offline Mode", state.get("is_offline")),
                ("Mic Muted", state.get("muted")),
                ("EchoGuard", state.get("echo_guard_mode")),
                ("Voice", state.get("voice_name")),
                (
                    "Language / Register",
                    f"{state.get('language_mode')} / {state.get('persona_register')}",
                ),
                ("Thinking Level", state.get("thinking_level")),
                ("Last TTFA", f"{state.get('ttfa_ms')} ms" if state.get("ttfa_ms") else "n/a"),
                ("Incognito", state.get("incognito")),
                (
                    "Screen Vision",
                    f"enabled={vision.get('enabled', False)} "
                    f"target={vision.get('target', 'primary')}",
                ),
                ("Safety Preset", state.get("safety_preset")),
                ("Tools Registered", state.get("tools_count")),
                ("Plugins Loaded", state.get("plugins_loaded")),
                ("MCP Connected", state.get("mcp_connected")),
                ("Active Workflows", state.get("workflows_enabled")),
                ("Pending Approvals", len(pending)),
                (
                    "Host CPU / RAM",
                    f"{tele.get('cpu_percent', 0)}% / "
                    f"{tele.get('ram_used_gb', 0)}/{tele.get('ram_total_gb', 0)} GB",
                ),
                ("Uptime", tele.get("uptime")),
            ]
            return render_kv(pairs, title="JARVIS SYSTEM STATUS")

        self._emit(ns, combined, _fmt)

    async def _cmd_session(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        action_map = {
            "wake": "wake",
            "sleep": "sleep",
            "mute": "mute",
            "unmute": "unmute",
            "offline": "offline",
            "online": "online",
            "panic": "panic_privacy",
            "reconnect": "reconnect",
            "stop": "stop",
            "flush": "end_audio",
        }
        if act == "status":
            res = await self._client.get_state()
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("State", d.get("state")),
                        ("Offline", d.get("is_offline")),
                        ("Muted", d.get("muted")),
                        ("Incognito", d.get("incognito")),
                        ("Voice", d.get("voice_name")),
                        ("Language", d.get("language_mode")),
                        ("Pending Confirmations", len(d.get("pending_confirmations") or [])),
                    ],
                    title="SESSION STATUS",
                ),
            )
            return
        if act in action_map:
            if act == "reconnect":
                res = await self._client.reconnect_brain()
            else:
                res = await self._client.session_action(action_map[act])
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title=f"SESSION {act.upper()}")
            )
            return
        if act == "mic-mode":
            res = await self._client.patch_settings(
                {"audio": {"echo_guard_mode": ns.mode}, "save_defaults": True}
            )
            self._emit(
                ns,
                res,
                lambda d: f"EchoGuard mode updated to '{ns.mode}' (saved={d.get('saved')}).",
            )
            return
        if act in {"send", "chat"}:
            msg = " ".join(ns.text).strip()
            res = await self._client.send_text(msg)
            self._emit(ns, res, lambda _d: f"Sent to JARVIS: {msg}")
            return
        if act == "confirmations":
            st = await self._client.get_state()
            pending = list(st.get("pending_confirmations") or [])
            self._emit(
                ns,
                {"pending_confirmations": pending},
                lambda _d: render_table(
                    ["Request ID", "Tier", "Step", "Tool", "Summary"],
                    [
                        [
                            p.get("request_id", ""),
                            p.get("risk_tier", ""),
                            f"{p.get('step', 1)}/{p.get('total_steps', 1)}",
                            p.get("tool_name", ""),
                            p.get("summary", ""),
                        ]
                        for p in pending
                    ],
                    title="PENDING CONFIRMATIONS",
                    empty_message="No pending confirmations.",
                ),
            )
            return
        if act in {"approve", "deny"}:
            st = await self._client.get_state()
            pending = list(st.get("pending_confirmations") or [])
            rid = str(ns.request_id or "").strip()
            target_req: dict[str, Any] | None = None
            if rid:
                target_req = next((p for p in pending if p.get("request_id") == rid), None)
            elif pending:
                target_req = pending[0]
                rid = str(target_req.get("request_id") or "")
            if not rid:
                raise ValueError("No pending confirmation request found.")
            approved = act == "approve"
            if approved and target_req is not None:
                step = int(target_req.get("step") or 1)
                total = int(target_req.get("total_steps") or 1)
                if (
                    (total > 1 or str(target_req.get("risk_tier") or "") == "restricted")
                    and step >= 2
                    and not getattr(ns, "confirm", False)
                ):
                    raise ValueError(
                        "Tier-3 Step 2 approval requires `--confirm` flag or interactive prompt."
                    )
            res = await self._client.resolve_confirmation(rid, approved)
            self._emit(
                ns,
                res,
                lambda d: (
                    f"Confirmation {rid} -> {'APPROVED' if approved else 'DENIED'} "
                    f"({d.get('status', 'ok')})."
                ),
            )

    # ---- 3. pc ----
    async def _cmd_pc(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            res = await self._client.get_pc_status()

            def _fmt(d: dict[str, Any]) -> str:
                v = d.get("volume") or {}
                b = d.get("brightness") or {}
                m = d.get("media") or {}
                cdp = d.get("browser_cdp") or {}
                wins = d.get("windows") or []
                return render_kv(
                    [
                        (
                            "Volume",
                            f"{v.get('level')}% (muted={v.get('muted')})"
                            if not v.get("error")
                            else v.get("error"),
                        ),
                        (
                            "Brightness",
                            f"{b.get('level')}%" if not b.get("error") else b.get("error"),
                        ),
                        ("Media", f"{m.get('playback_status')} | {m.get('title', '')}"),
                        ("Open Windows", len(wins)),
                        (
                            "Browser CDP",
                            f"connected={cdp.get('connected')} port={cdp.get('cdp_port')} "
                            f"tabs={len(cdp.get('tabs') or [])}",
                        ),
                    ],
                    title="PC CONTROL STATUS",
                )

            self._emit(ns, res, _fmt)
            return
        if act == "volume":
            if ns.level is None and not ns.mute and not ns.unmute:
                res = await self._client.get_pc_status()
                vol = res.get("volume") or {}
                self._emit(
                    ns,
                    vol,
                    lambda d: render_kv(
                        [("Level", d.get("level")), ("Muted", d.get("muted"))], title="VOLUME"
                    ),
                )
                return
            muted_arg: bool | None = True if ns.mute else (False if ns.unmute else None)
            res = await self._client.set_volume(level=ns.level, muted=muted_arg)
            self._emit(ns, res, lambda d: f"Volume: {d.get('level')}% (muted={d.get('muted')})")
            return
        if act == "brightness":
            res = await self._client.set_brightness(ns.level)
            self._emit(ns, res, lambda d: f"Brightness set to {d.get('level')}%.")
            return
        if act == "media":
            res = await self._client.control_media(ns.action)
            self._emit(
                ns,
                res,
                lambda d: (
                    f"Media '{d.get('action')}' -> "
                    f"{(d.get('media') or {}).get('playback_status', 'ok')}"
                ),
            )
            return
        if act == "windows":
            res = await self._client.get_pc_status()
            wins = list(res.get("windows") or [])
            self._emit(
                ns,
                {"windows": wins},
                lambda _d: render_table(
                    ["HWND", "PID", "Process", "Title"],
                    [
                        [w.get("hwnd"), w.get("pid"), w.get("process_name"), w.get("title")]
                        for w in wins
                    ],
                    title="DESKTOP WINDOWS",
                ),
            )
            return
        if act == "focus":
            res = await self._client.focus_window(ns.hwnd)
            self._emit(ns, res, lambda d: f"Focus HWND {d.get('hwnd')}: {d.get('focused')}")
            return
        if act == "close":
            res = await self._client.close_window(" ".join(ns.target))
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("Target", d.get("target")), ("Result", d.get("response"))],
                    title="CLOSE WINDOW",
                ),
            )
            return
        if act == "apps":
            res = await self._client.list_pc_apps()
            apps = list(res.get("apps") or [])
            q = " ".join(ns.query).strip().lower()
            if q:
                apps = [
                    a
                    for a in apps
                    if q in str(a.get("id", "")).lower() or q in str(a.get("name", "")).lower()
                ]
            self._emit(
                ns,
                {"apps": apps},
                lambda _d: render_table(
                    ["ID", "Name", "Path"],
                    [[a.get("id"), a.get("name"), a.get("path")] for a in apps[:60]],
                    title=f"START MENU APPS ({len(apps)})",
                ),
            )
            return
        if act == "launch":
            name = " ".join(ns.app_name)
            res = await self._client.launch_pc_app(name)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("App", d.get("app_name", name)), ("Response", d.get("response"))],
                    title="LAUNCH APP",
                ),
            )
            return
        if act == "power":
            res = await self._client.pc_power(ns.action, delay_seconds=ns.delay)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("Action", d.get("action")), ("Response", d.get("response"))], title="PC POWER"
                ),
            )

    # ---- 4. files ----
    async def _cmd_files(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.list_files(ns.path)
            entries = list(res.get("entries") or [])
            cur = res.get("current_path") or "(PathGuard Allowed Roots)"
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Type", "Name", "Size", "Modified", "Path"],
                    [
                        [
                            e.get("category", ""),
                            e.get("name", ""),
                            e.get("size_bytes", 0),
                            e.get("modified_local", ""),
                            e.get("path", ""),
                        ]
                        for e in entries
                    ],
                    title=f"FILES: {cur}",
                ),
            )
            return
        if act == "read":
            res = await self._client.read_file(ns.path)
            self._emit(
                ns,
                res,
                lambda d: (
                    f"--- FILE: {d.get('path')} (truncated={d.get('truncated', False)}) ---\n"
                    f"{d.get('content', '')}"
                ),
            )
            return
        if act == "delete":
            res = await self._client.delete_file(ns.path)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("Path", d.get("path")), ("Response", d.get("response"))], title="DELETE FILE"
                ),
            )
            return
        if act == "clipboard":
            tokens = list(getattr(ns, "args", []) or [])
            if tokens and tokens[0].lower() == "set" and len(tokens) > 1:
                res = await self._client.set_clipboard(" ".join(tokens[1:]))
                self._emit(ns, res, lambda d: f"Clipboard write: {d.get('response')}")
                return
            if tokens:
                res = await self._client.set_clipboard(" ".join(tokens))
                self._emit(ns, res, lambda d: f"Clipboard write: {d.get('response')}")
                return
            res = await self._client.get_clipboard()
            self._emit(
                ns,
                res,
                lambda d: (
                    f"--- CLIPBOARD ({d.get('length', 0)} chars, "
                    f"truncated={d.get('truncated', False)}) ---\n{d.get('text', '')}"
                ),
            )
            return
        if act == "clipboard-set":
            res = await self._client.set_clipboard(" ".join(ns.text))
            self._emit(ns, res, lambda d: f"Clipboard write: {d.get('response')}")

    # ---- 5. browser ----
    async def _cmd_browser(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"status", "tabs"}:
            res = await self._client.control_browser("status")
            tabs = list(res.get("tabs") or [])
            if act == "tabs":
                self._emit(
                    ns,
                    {"tabs": tabs},
                    lambda _d: render_table(
                        ["ID", "Title", "URL"],
                        [[t.get("id"), t.get("title"), t.get("url")] for t in tabs],
                        title="BROWSER CDP TABS",
                        empty_message="No CDP tabs open.",
                    ),
                )
            else:
                self._emit(
                    ns,
                    res,
                    lambda d: render_kv(
                        [
                            ("Enabled", d.get("enabled")),
                            ("Connected", d.get("connected")),
                            ("CDP Port", d.get("cdp_port")),
                            ("Headless", d.get("headless")),
                            ("Playwright", d.get("playwright_available")),
                            ("Tabs", len(tabs)),
                        ],
                        title="BROWSER CDP STATUS",
                    ),
                )
            return
        if act == "new-tab":
            res = await self._client.control_browser("new_tab", url=ns.url)
        elif act == "navigate":
            res = await self._client.control_browser("navigate", url=ns.url, target_id=ns.target_id)
        elif act == "switch-tab":
            res = await self._client.control_browser("switch_tab", target_id=ns.target_id)
        else:
            res = await self._client.control_browser("close_tab", target_id=ns.target_id)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"BROWSER {act.upper()}"))

    # ---- 6. gmail, 7. calendar, 8. drive, 9. tasks ----
    async def _cmd_gmail(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            res = await self._client.get_workspace_status()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE WORKSPACE STATUS")
            )
            return
        if act == "list":
            res = await self._client.gmail_list(q=ns.q, label=ns.label, max_results=ns.limit)
            msgs = list(res.get("messages") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "From", "Subject", "Date"],
                    [[m.get("id"), m.get("from"), m.get("subject"), m.get("date")] for m in msgs],
                    title=f"GMAIL [{ns.label}] ({len(msgs)})",
                    empty_message=res.get("error") or "No messages matched.",
                ),
            )
            return
        if act == "read":
            res = await self._client.gmail_read(ns.message_id, include_thread=ns.thread)

            def _fmt_msg(d: dict[str, Any]) -> str:
                head = render_kv(
                    [
                        ("ID", d.get("id")),
                        ("From", d.get("from")),
                        ("To", d.get("to")),
                        ("Subject", d.get("subject")),
                        ("Date", d.get("date")),
                        ("Attachments", [a.get("filename") for a in (d.get("attachments") or [])]),
                    ],
                    title="GMAIL MESSAGE",
                )
                return f"{head}\n\n{d.get('body', d.get('snippet', ''))}"

            self._emit(ns, res, _fmt_msg)
            return
        if act == "drafts":
            res = await self._client.gmail_drafts(max_results=ns.limit)
            drafts = list(res.get("drafts") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Draft ID", "To", "Subject"],
                    [[dr.get("id"), dr.get("to"), dr.get("subject")] for dr in drafts],
                    title="GMAIL DRAFTS",
                ),
            )
            return
        if act in {"draft-create", "send"}:
            body_text = ns.body
            if getattr(ns, "body_file", ""):
                body_path = Path(ns.body_file)
                body_text = await asyncio.to_thread(body_path.read_text, encoding="utf-8")
            payload = {
                "to": ns.to,
                "subject": ns.subject,
                "body": body_text,
                "cc": ns.cc,
                "bcc": ns.bcc,
            }
            if act == "draft-create":
                payload["action"] = "create"
                res = await self._client.gmail_draft_manage(payload)
            else:
                res = await self._client.gmail_send(payload)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"GMAIL {act.upper()}"))
            return
        if act in {"draft-send", "draft-delete"}:
            sub = "send" if act == "draft-send" else "delete"
            res = await self._client.gmail_draft_manage({"action": sub, "draft_id": ns.draft_id})
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title=f"GMAIL DRAFT {sub.upper()}")
            )
            return
        if act == "attachment":
            res = await self._client.gmail_save_attachment(
                ns.message_id,
                ns.attachment_name,
                save_path=ns.save_path,
                index_to_rag=ns.rag,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GMAIL ATTACHMENT"))
            return
        if act == "modify":
            res = await self._client.gmail_modify(ns.message_id, ns.action, ns.label_name)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GMAIL MODIFY"))

    async def _cmd_calendar(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.calendar_list(q=ns.q, max_results=ns.limit)
            events = list(res.get("events") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Start", "End", "Summary", "Location"],
                    [
                        [
                            e.get("id"),
                            e.get("start"),
                            e.get("end"),
                            e.get("summary"),
                            e.get("location"),
                        ]
                        for e in events
                    ],
                    title="GOOGLE CALENDAR EVENTS",
                    empty_message=res.get("error") or "No events found.",
                ),
            )
            return
        if act == "create":
            res = await self._client.calendar_action(
                {
                    "action": "create",
                    "summary": ns.summary,
                    "start_iso": ns.start_iso,
                    "end_iso": ns.end_iso,
                    "description": ns.description,
                    "location": ns.location,
                }
            )
        elif act == "delete":
            res = await self._client.calendar_action({"action": "delete", "event_id": ns.event_id})
        else:
            res = await self._client.calendar_action(
                {"action": "rsvp", "event_id": ns.event_id, "rsvp": ns.response}
            )
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"CALENDAR {act.upper()}"))

    async def _cmd_drive(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "search"}:
            q = " ".join(ns.query) if act == "search" else ns.q
            max_res = 20 if act == "search" else ns.limit
            res = await self._client.drive_list(q=q, max_results=max_res)
            files = list(res.get("files") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Name", "MIME Type", "Modified"],
                    [
                        [f.get("id"), f.get("name"), f.get("mimeType"), f.get("modifiedTime")]
                        for f in files
                    ],
                    title="GOOGLE DRIVE FILES",
                    empty_message=res.get("error") or "No Drive files found.",
                ),
            )
            return
        res = await self._client.drive_action(
            {
                "action": "download_file" if ns.save_path else "download_text",
                "file_id": ns.file_id,
                "save_path": ns.save_path,
                "index_to_rag": ns.rag,
            }
        )
        self._emit(
            ns,
            res,
            lambda d: d.get("content") or render_kv(list(d.items()), title="DRIVE FILE"),
        )

    async def _cmd_tasks(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.contacts_tasks_list(action="list_tasks", q=ns.q)
            items = list(res.get("tasks") or res.get("items") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Status", "Title", "Due"],
                    [[t.get("id"), t.get("status"), t.get("title"), t.get("due")] for t in items],
                    title="GOOGLE TASKS",
                    empty_message=res.get("error") or "No tasks found.",
                ),
            )
            return
        if act == "contacts":
            q = ns.q
            res = await self._client.contacts_tasks_list(
                action="search_contacts" if q else "list_contacts", q=q
            )
            contacts = list(res.get("contacts") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Name", "Email", "Phone"],
                    [[c.get("name"), c.get("email"), c.get("phone")] for c in contacts],
                    title="GOOGLE CONTACTS",
                    empty_message=res.get("error") or "No contacts found.",
                ),
            )
            return
        if act == "create":
            res = await self._client.contacts_tasks_action(
                {
                    "action": "create_task",
                    "title": " ".join(ns.title),
                    "notes": ns.notes,
                    "due_iso": ns.due_iso,
                }
            )
        elif act == "complete":
            res = await self._client.contacts_tasks_action(
                {"action": "complete_task", "task_id": ns.task_id}
            )
        else:
            res = await self._client.contacts_tasks_action(
                {"action": "delete_task", "task_id": ns.task_id}
            )
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"TASKS {act.upper()}"))

    # ---- 10. tool ----
    async def _cmd_tool(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_tools(q=ns.q)
            tools = list(res.get("tools") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Tool", "Tier", "Category", "Description"],
                    [
                        [
                            t.get("name"),
                            t.get("effective_tier"),
                            t.get("category"),
                            t.get("description"),
                        ]
                        for t in tools
                    ],
                    title=f"REGISTERED TOOLS ({len(tools)})",
                ),
            )
            return
        if act == "info":
            spec = await self._find_tool_spec(ns.tool_name)
            schema = dict(spec.get("schema") or spec.get("parameters") or {})
            props = dict(schema.get("properties") or {})
            req = set(schema.get("required") or [])

            def _fmt_info(d: dict[str, Any]) -> str:
                head = render_kv(
                    [
                        ("Name", d.get("name")),
                        ("Category", d.get("category")),
                        ("Default Tier", d.get("default_tier")),
                        ("Effective Tier", d.get("effective_tier")),
                        ("Description", d.get("description")),
                    ],
                    title=f"TOOL INFO: {d.get('name')}",
                )
                if not props:
                    return f"{head}\nParameters: (none)"
                tbl = render_table(
                    ["Param", "Type", "Required", "Default", "Description"],
                    [
                        [
                            k,
                            v.get("type", "string"),
                            "yes" if k in req else "no",
                            v.get("default", ""),
                            v.get("description", ""),
                        ]
                        for k, v in props.items()
                        if isinstance(v, dict)
                    ],
                    title="PARAMETERS",
                )
                return f"{head}\n\n{tbl}"

            self._emit(ns, spec, _fmt_info)
            return
        if act == "run":
            spec = await self._find_tool_spec(ns.tool_name)
            schema = dict(spec.get("schema") or spec.get("parameters") or {})
            props = dict(schema.get("properties") or {})
            req_fields = list(schema.get("required") or [])
            if ns.args_json:
                loaded = json.loads(ns.args_json)
                if not isinstance(loaded, dict):
                    raise ValueError("--args-json must be a JSON object.")
                args_dict = loaded
            elif ns.kv_args:
                args_dict = parse_key_value_pairs(ns.kv_args, properties=props)
            elif props and (req_fields or (sys.stdin is not None and sys.stdin.isatty())):
                args_dict = prompt_tool_args(spec, input_fn=self._input_fn, printer=self._printer)
            else:
                args_dict = {}

            res = await self._client.execute_tool(ns.tool_name, args_dict)
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [("Tool", d.get("tool_name")), ("Response", d.get("response"))],
                    title="TOOL EXECUTION",
                ),
            )

    async def _find_tool_spec(self, tool_name: str) -> dict[str, Any]:
        res = await self._client.get_tools(q=tool_name)
        tools = list(res.get("tools") or [])
        exact = next(
            (t for t in tools if str(t.get("name", "")).lower() == tool_name.lower()), None
        )
        if exact is None:
            raise KeyError(f"Tool '{tool_name}' not found.")
        return exact

    # ---- 11. security ----
    async def _cmd_security(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "guardrails":
            res = await self._client.get_guardrails()
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("Allowed Roots", d.get("allowed_roots")),
                        ("Blocked Paths", d.get("blocked_paths")),
                        ("Blocked Shell Regex", d.get("blocked_shell_patterns")),
                        ("Tier Overrides", d.get("tool_tier_overrides")),
                        ("Offline Allowlist", d.get("offline_allowlist")),
                    ],
                    title="SECURITY GUARDRAILS",
                ),
            )
            return
        if act in {"allow-root", "block-path", "block-shell"}:
            field_map = {
                "allow-root": ("allowed_roots", "path"),
                "block-path": ("blocked_paths", "path"),
                "block-shell": ("blocked_shell_patterns", "pattern"),
            }
            list_key, attr = field_map[act]
            cur = await self._client.get_guardrails()
            items = list(cur.get(list_key) or [])
            target_val = str(getattr(ns, attr))
            if ns.op == "add":
                if target_val not in items:
                    items.append(target_val)
            else:
                items = [x for x in items if x != target_val]
            res = await self._client.save_guardrails({list_key: items, "persist": True})
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [(list_key, d.get(list_key)), ("Saved", d.get("saved"))],
                    title="GUARDRAILS UPDATED",
                ),
            )
            return
        if act == "tiers":
            q = " ".join(ns.query).strip()
            res = await self._client.get_tools(q=q)
            tools = list(res.get("tools") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Tool", "Default", "Override", "Effective"],
                    [
                        [
                            t.get("name"),
                            t.get("default_tier"),
                            t.get("override_tier"),
                            t.get("effective_tier"),
                        ]
                        for t in tools
                    ],
                    title="TOOL RISK TIERS",
                ),
            )
            return
        if act == "tier":
            res = await self._client.set_tool_tier(ns.tool_name, ns.tier)
            self._emit(ns, res, lambda d: f"Tool '{d.get('tool_name')}' -> {d.get('applied')}")
            return
        if act == "reset-tiers":
            res = await self._client.set_tool_tier(reset_all=True)
            self._emit(ns, res, lambda _d: "All custom tool risk tier overrides reset to defaults.")
            return
        if act == "preset":
            res = await self._client.patch_settings(
                {"web": {"safety_preset": ns.preset}, "save_defaults": True}
            )
            self._emit(
                ns, res, lambda d: f"Safety preset '{ns.preset}' applied (saved={d.get('saved')})."
            )

    # ---- 12. audit ----
    async def _cmd_audit(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_audit(
                q=ns.q,
                tier="" if ns.tier == "all" else ns.tier,
                decision="" if ns.decision == "all" else ns.decision,
                limit=ns.limit,
            )
            rows = list(res.get("entries") or res.get("items") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Tier", "Tool", "Decision", "Channel", "Duration", "Outcome"],
                    [
                        [
                            r.get("id"),
                            r.get("risk_tier"),
                            r.get("tool_name"),
                            r.get("decision"),
                            r.get("channel"),
                            f"{r.get('duration_ms', 0)}ms",
                            r.get("outcome"),
                        ]
                        for r in rows
                    ],
                    title=f"AUDIT LOG ({len(rows)})",
                ),
            )
            return
        if act == "stats":
            res = await self._client.get_audit_stats()
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="AUDIT STATS"))
            return
        if act == "export":
            raw = await self._client.export_audit_bytes(ns.fmt)
            if ns.out_path:
                out = Path(ns.out_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(out.write_bytes, raw)
                self._emit(
                    ns,
                    {"exported": str(out), "bytes": len(raw), "format": ns.fmt},
                    lambda d: (
                        f"Audit log exported to {d['exported']} "
                        f"({d['bytes']} bytes, {d['format']})."
                    ),
                )
            else:
                text = raw.decode("utf-8", errors="replace")
                self._printer(strip_ansi(text))

    # ---- 13. settings & 14. secrets ----
    async def _cmd_settings(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "show":
            res = await self._client.get_settings()
            self._emit(ns, res, lambda d: _format_settings_text(d, ns.section))
            return
        if act == "set":
            payload = _build_nested_settings(ns.assignments, save_defaults=not ns.no_save)
            res = await self._client.patch_settings(payload)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="SETTINGS UPDATED"))
            return
        if act == "audio-devices":
            res = await self._client.get_audio_devices()
            self._emit(
                ns,
                res,
                lambda d: (
                    render_table(
                        ["Spec", "Name", "HostAPI"],
                        [
                            [x.get("spec"), x.get("name"), x.get("hostapi")]
                            for x in (d.get("inputs") or [])
                        ],
                        title="AUDIO INPUTS",
                    )
                    + "\n\n"
                    + render_table(
                        ["Spec", "Name", "HostAPI"],
                        [
                            [x.get("spec"), x.get("name"), x.get("hostapi")]
                            for x in (d.get("outputs") or [])
                        ],
                        title="AUDIO OUTPUTS",
                    )
                ),
            )
            return
        if act == "voices":
            res = await self._client.get_voices(lang=ns.lang, q=ns.q)
            voices = list(res.get("voices") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Voice ID", "Language", "Gender", "Style"],
                    [
                        [v.get("id"), v.get("language"), v.get("gender"), v.get("style")]
                        for v in voices
                    ],
                    title=f"GEMINI LIVE VOICES ({len(voices)})",
                ),
            )

    async def _cmd_secrets(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            settings_data, ws, ob = await asyncio.gather(
                self._client.get_settings(),
                self._client.get_workspace_status(),
                self._client.get_onboarding(),
            )
            combined = {"settings_keys": settings_data, "workspace": ws, "onboarding": ob}
            self._emit(
                ns,
                combined,
                lambda _d: render_kv(
                    [
                        ("Gemini Key Set", settings_data.get("has_gemini_api_key")),
                        ("Gemini Source", settings_data.get("gemini_key_source")),
                        ("Workspace Enabled", ws.get("enabled")),
                        ("Workspace Configured", ws.get("configured")),
                        ("Auth Method", ws.get("auth_method")),
                        ("Account Email", ws.get("email") or ws.get("gmail_address")),
                        ("Onboarding Done", ob.get("completed")),
                    ],
                    title="SECRETS & ONBOARDING STATUS",
                ),
            )
            return
        if act == "set-gemini":
            key_val = prompt_secret(
                "Enter GEMINI_API_KEY",
                from_stdin=ns.from_stdin,
                input_fn=self._input_fn if ns.from_stdin else None,
            )
            if not key_val:
                raise ValueError("Empty API key aborted.")
            res = await self._client.set_gemini_key(key_val)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GEMINI API KEY SAVED"))
            return
        if act == "delete-gemini":
            res = await self._client.delete_gemini_key()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GEMINI API KEY DELETED")
            )
            return
        if act == "set-gmail":
            email = ns.email.strip()
            if not email:
                email = self._input_fn("Gmail address: ").strip()
            app_pw = prompt_secret(
                "Gmail 16-char App Password",
                from_stdin=ns.from_stdin,
                input_fn=self._input_fn if ns.from_stdin else None,
            )
            if not email or not app_pw:
                raise ValueError("Both Gmail address and App Password are required.")
            res = await self._client.gallery_action(
                "google_workspace",
                "secrets",
                values={"GMAIL_ADDRESS": email, "GMAIL_APP_PASSWORD": app_pw},
                enable=True,
            )
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GMAIL APP PASSWORD SAVED")
            )
            return
        if act == "oauth-google":
            secret_vals: dict[str, str] = {}
            if ns.client_id:
                secret_vals["GOOGLE_OAUTH_CLIENT_ID"] = ns.client_id
            if ns.client_secret_stdin:
                csec = prompt_secret("Google OAuth Client Secret", from_stdin=True)
                if csec:
                    secret_vals["GOOGLE_OAUTH_CLIENT_SECRET"] = csec
            if secret_vals:
                await self._client.gallery_action(
                    "google_workspace", "secrets", values=secret_vals, enable=False
                )
            res = await self._client.gallery_action(
                "google_workspace",
                "google_oauth",
                client_id=ns.client_id or None,
                open_browser=not ns.no_browser,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE OAUTH2"))
            return
        if act == "disconnect-google":
            res = await self._client.gallery_action("google_workspace", "google_disconnect")
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="GOOGLE WORKSPACE DISCONNECTED")
            )
            return
        if act == "onboarding-status":
            res = await self._client.get_onboarding()
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING STATUS"))
            return
        if act == "onboarding-shortcuts":
            res = await self._client.onboarding_action(
                "shortcuts",
                desktop=not ns.no_desktop,
                start_menu=not ns.no_start_menu,
                start_sleeping=ns.start_sleeping,
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING SHORTCUTS"))
            return
        if act == "onboarding-autostart":
            res = await self._client.onboarding_action("autostart", enabled=ns.state == "on")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING AUTOSTART"))
            return
        if act == "onboarding-complete":
            res = await self._client.onboarding_action("complete")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ONBOARDING COMPLETED"))

    # ---- 15. plugins, 16. mcp, 17. gallery, 18. rest ----
    async def _cmd_plugins(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_plugins()
            rows = list(res.get("plugins") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Version", "Status", "Tier", "Tools", "Error"],
                    [
                        [
                            p.get("id"),
                            p.get("version"),
                            p.get("status"),
                            p.get("effective_tier"),
                            ", ".join(
                                str(t.get("name") if isinstance(t, dict) else t)
                                for t in (p.get("tools") or [])
                            ),
                            p.get("error", ""),
                        ]
                        for p in rows
                    ],
                    title="LOCAL PLUGINS",
                ),
            )
            return
        if act in {"enable", "disable", "reload"}:
            res = await self._client.plugin_action(act, getattr(ns, "plugin_id", ""))
        else:
            res = await self._client.plugin_action("tier", ns.plugin_id, tier=ns.tier)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"PLUGIN {act.upper()}"))

    async def _cmd_mcp(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_mcp()
            srvs = list(res.get("servers") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Transport", "Status", "Tier", "Tools", "Target", "Error"],
                    [
                        [
                            s.get("id"),
                            s.get("transport"),
                            s.get("status"),
                            s.get("risk_tier"),
                            s.get("tool_count"),
                            s.get("target"),
                            s.get("error", ""),
                        ]
                        for s in srvs
                    ],
                    title="MCP SERVERS",
                ),
            )
            return
        if act in {"add", "add-stdio", "add-http"}:
            if act == "add-stdio":
                cfg: dict[str, Any] = {
                    "id": ns.server_id,
                    "transport": "stdio",
                    "command": ns.command,
                    "args": list(ns.extra_args),
                    "enabled": True,
                }
            elif act == "add-http":
                cfg = {
                    "id": ns.server_id,
                    "transport": "streamable-http",
                    "url": ns.url,
                    "enabled": True,
                }
            else:
                tr = "stdio" if ns.transport == "stdio" else "streamable-http"
                cfg = {"id": ns.server_id, "transport": tr, "enabled": True}
                if tr == "stdio":
                    cfg["command"] = ns.target
                    cfg["args"] = list(ns.extra_args)
                else:
                    cfg["url"] = ns.target
            res = await self._client.save_mcp(cfg)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="MCP SERVER ADDED"))
            return
        if act == "reload":
            srvs = list((await self._client.get_mcp()).get("servers") or [])
            results = []
            for s in srvs:
                results.append(await self._client.mcp_action(str(s.get("id")), "reconnect"))
            res = {"reloaded": len(results), "results": results}
            self._emit(ns, res, lambda d: f"Reconnected {d['reloaded']} MCP server(s).")
            return
        if act == "remove":
            res = await self._client.mcp_action(ns.server_id, "delete")
        elif act == "tier":
            res = await self._client.mcp_action(ns.server_id, "tier", tier=ns.tier)
        else:
            res = await self._client.mcp_action(ns.server_id, act)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"MCP {act.upper()}"))

    async def _cmd_gallery(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_extensions()
            rows = list(res.get("gallery") or [])
            self._emit(
                ns,
                {"gallery": rows},
                lambda _d: render_table(
                    ["ID", "Kind", "Enabled", "Configured", "Tools", "Name"],
                    [
                        [
                            g.get("id"),
                            g.get("kind"),
                            g.get("enabled"),
                            g.get("configured"),
                            g.get("tool_count"),
                            g.get("name"),
                        ]
                        for g in rows
                    ],
                    title="APP CONNECTOR GALLERY",
                ),
            )
            return
        if act in {"enable", "disable"}:
            res = await self._client.gallery_action(ns.preset_id, "toggle", enabled=act == "enable")
        else:
            res = await self._client.gallery_action(ns.preset_id, "install_mcp")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"GALLERY {act.upper()}"))

    async def _cmd_rest(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_extensions()
            rows = list(res.get("rest_connectors") or [])
            self._emit(
                ns,
                {"rest_connectors": rows},
                lambda _d: render_table(
                    ["ID", "Status", "Base URL", "Tools", "Error"],
                    [
                        [
                            r.get("id"),
                            r.get("status"),
                            r.get("base_url"),
                            r.get("tools"),
                            r.get("error", ""),
                        ]
                        for r in rows
                    ],
                    title="CUSTOM REST CONNECTORS",
                ),
            )
            return
        if act == "add":
            if ns.json_file:
                cfg_path = Path(ns.json_file)
                raw_cfg = json.loads(await asyncio.to_thread(cfg_path.read_text, encoding="utf-8"))
            else:
                if not ns.connector_id or not ns.base_url:
                    raise ValueError("Provide `--json-file` or `--id` + `--base-url`.")
                raw_cfg = {
                    "id": ns.connector_id,
                    "name": ns.name or ns.connector_id,
                    "base_url": ns.base_url,
                    "enabled": True,
                    "actions": [
                        {
                            "name": ns.action_name,
                            "description": f"{ns.method} {ns.endpoint}",
                            "method": ns.method,
                            "path": ns.endpoint,
                        }
                    ],
                }
            res = await self._client.save_rest_connector(raw_cfg)
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR SAVED"))
            return
        if act == "toggle":
            en = ns.state in {"on", "enable", "true"}
            res = await self._client.rest_connector_action(ns.connector_id, enabled=en)
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR TOGGLED")
            )
            return
        res = await self._client.rest_connector_action(ns.connector_id, delete=True)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="REST CONNECTOR REMOVED"))

    # ---- 19. workflows, 20. alerts, 21. notes ----
    async def _cmd_workflows(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "templates", "history"}:
            res = await self._client.get_workflows()
            if act == "templates":
                tpls = list(res.get("templates") or [])
                self._emit(
                    ns,
                    {"templates": tpls},
                    lambda _d: render_table(
                        ["ID", "Category", "Name", "Description"],
                        [
                            [t.get("id"), t.get("category"), t.get("name"), t.get("description")]
                            for t in tpls
                        ],
                        title="WORKFLOW TEMPLATES",
                    ),
                )
            elif act == "history":
                runs = list(res.get("runs") or [])
                wf_id = str(getattr(ns, "workflow_id", "") or "").strip()
                if wf_id:
                    runs = [r for r in runs if r.get("workflow_id") == wf_id]
                self._emit(
                    ns,
                    {"runs": runs},
                    lambda _d: render_table(
                        ["Run ID", "Workflow", "Trigger", "Status", "Summary"],
                        [
                            [
                                r.get("run_id"),
                                r.get("workflow_id"),
                                r.get("trigger_source"),
                                r.get("status"),
                                r.get("summary"),
                            ]
                            for r in runs
                        ],
                        title="WORKFLOW RUN HISTORY",
                    ),
                )
            else:
                wfs = list(res.get("workflows") or [])
                self._emit(
                    ns,
                    {"workflows": wfs},
                    lambda _d: render_table(
                        ["ID", "Enabled", "Next Run", "Last", "Trigger", "Name"],
                        [
                            [
                                w.get("id"),
                                w.get("enabled"),
                                w.get("next_run_local"),
                                w.get("last_status"),
                                w.get("trigger_summary"),
                                w.get("name"),
                            ]
                            for w in wfs
                        ],
                        title="CONFIGURED WORKFLOWS",
                    ),
                )
            return
        if act == "install":
            res = await self._client.save_workflow({"template_id": ns.template_id, "enabled": True})
        elif act in {"enable", "disable"}:
            res = await self._client.workflow_action(
                ns.workflow_id, "toggle", enabled=act == "enable"
            )
        elif act == "unattended":
            res = await self._client.workflow_action(
                ns.workflow_id, "unattended", allow_unattended=ns.state in {"on", "true"}
            )
        elif act == "remove":
            res = await self._client.workflow_action(ns.workflow_id, "delete")
        else:
            res = await self._client.workflow_action(ns.workflow_id, "run")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"WORKFLOW {act.upper()}"))

    async def _cmd_alerts(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_productivity()
            alerts = list(res.get("alerts") or [])
            self._emit(
                ns,
                {"alerts": alerts},
                lambda _d: render_table(
                    ["ID", "Kind", "Status", "Title", "Trigger At"],
                    [
                        [
                            a.get("id"),
                            a.get("kind"),
                            a.get("status"),
                            a.get("title"),
                            a.get("trigger_at_local"),
                        ]
                        for a in alerts
                    ],
                    title="TIMERS / ALARMS / REMINDERS",
                ),
            )
            return
        if act == "timer":
            res = await self._client.create_alert(
                {"kind": "timer", "seconds": ns.seconds, "title": " ".join(ns.title) or "Timer"}
            )
            self._emit(
                ns,
                res,
                lambda d: render_kv(list((d.get("alert") or d).items()), title="TIMER CREATED"),
            )
            return
        if act in {"alarm", "reminder"}:
            res = await self._client.create_alert(
                {"kind": act, "time_str": ns.time_str, "title": " ".join(ns.title) or act.title()}
            )
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    list((d.get("alert") or d).items()), title=f"{act.upper()} CREATED"
                ),
            )
            return
        if act == "dismiss":
            if ns.alert_id is not None:
                res = await self._client.update_alert(ns.alert_id, "dismiss")
            else:
                items = list((await self._client.get_productivity()).get("alerts") or [])
                fired = [a for a in items if a.get("status") == "fired"]
                count = 0
                for a in fired:
                    await self._client.update_alert(int(a["id"]), "dismiss")
                    count += 1
                res = {"dismissed_count": count}
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ALERT DISMISSED"))
            return
        res = await self._client.update_alert(ns.alert_id, "cancel")
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="ALERT CANCELLED"))

    async def _cmd_notes(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_productivity()
            items = list(res.get("notes_tasks") or [])
            self._emit(
                ns,
                {"notes_tasks": items},
                lambda _d: render_table(
                    ["ID", "Done", "Kind", "Content"],
                    [
                        [n.get("id"), n.get("completed"), n.get("kind"), n.get("content")]
                        for n in items
                    ],
                    title="NOTES & TASKS",
                ),
            )
            return
        if act == "add":
            res = await self._client.create_note_task(ns.kind, " ".join(ns.content))
            self._emit(
                ns,
                res,
                lambda d: render_kv(list((d.get("item") or d).items()), title="NOTE/TASK ADDED"),
            )
            return
        if act == "done":
            res = await self._client.complete_note_task(ns.item_id)
            self._emit(ns, res, lambda d: f"Task #{d.get('id')} completed={d.get('completed')}")
            return
        res = await self._client.delete_note_task(ns.item_id)
        self._emit(ns, res, lambda d: f"Item #{d.get('id')} deleted={d.get('deleted')}")

    # ---- 22. memory, 23. rag, 24. vision, 25. logs ----
    async def _cmd_memory(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act in {"list", "search", "history"}:
            q = " ".join(ns.query) if act == "search" else ""
            res = await self._client.get_memory(q=q)
            if act == "history":
                hist = list(res.get("history") or [])
                self._emit(
                    ns,
                    {"history": hist},
                    lambda _d: render_table(
                        ["Hist ID", "Key", "Old Value", "New Value", "Changed At"],
                        [
                            [
                                h.get("id"),
                                h.get("key"),
                                h.get("previous_value"),
                                h.get("new_value"),
                                h.get("changed_at_utc"),
                            ]
                            for h in hist
                        ],
                        title="FACT VERSION HISTORY",
                    ),
                )
            else:
                items = list(res.get("items") or [])
                self._emit(
                    ns,
                    res,
                    lambda _d: render_table(
                        ["ID", "Kind", "Category", "Title", "Content"],
                        [
                            [
                                i.get("id"),
                                i.get("kind"),
                                i.get("category"),
                                i.get("title"),
                                i.get("content"),
                            ]
                            for i in items
                        ],
                        title=f"MEMORY (incognito={res.get('incognito')})",
                    ),
                )
            return
        if act == "remember":
            res = await self._client.upsert_memory_fact(
                ns.key, " ".join(ns.value), category=ns.category
            )
            self._emit(
                ns, res, lambda d: render_kv(list((d.get("fact") or d).items()), title="FACT SAVED")
            )
            return
        if act == "forget":
            target = " ".join(ns.target).strip()
            if target.isdigit():
                res = await self._client.delete_memory_item(int(target), kind=ns.kind)
            else:
                res = await self._client.execute_tool("forget_memory", {"query": target})
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="MEMORY FORGET"))
            return
        if act == "incognito":
            mode = ns.mode
            if mode == "toggle":
                res = await self._client.session_action("incognito")
            else:
                res = await self._client.session_action("incognito", enabled=mode == "on")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="INCOGNITO MODE"))
            return
        if act == "consolidate":
            res = await self._client.memory_action("consolidate")
        elif act == "revert":
            res = await self._client.memory_action("revert", history_id=ns.history_id)
        elif act == "export":
            res = await self._client.memory_action(
                "export", **({"path": ns.path} if ns.path else {})
            )
        else:
            res = await self._client.memory_action("import", path=ns.path)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"MEMORY {act.upper()}"))

    async def _cmd_rag(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "list":
            res = await self._client.get_rag()
            docs = list(res.get("documents") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["ID", "Filename", "Chunks", "Status", "Path"],
                    [
                        [
                            d.get("id"),
                            d.get("filename"),
                            d.get("chunk_count"),
                            d.get("status"),
                            d.get("source_path"),
                        ]
                        for d in docs
                    ],
                    title=f"RAG DOCUMENTS (auto_inject={res.get('auto_inject')})",
                ),
            )
            return
        if act == "index":
            res = await self._client.rag_action(
                "index", path=ns.path, recursive=not ns.no_recursive
            )
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG INDEXED"))
            return
        if act == "reindex":
            res = await self._client.rag_action("reindex")
            self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG REINDEXED"))
            return
        if act in {"search", "query"}:
            res = await self._client.rag_action("search", query=" ".join(ns.query))
            matches = list(res.get("matches") or [])
            self._emit(
                ns,
                res,
                lambda _d: render_table(
                    ["Score", "Citation", "Section", "Text"],
                    [
                        [
                            round(float(m.get("score", 0.0)), 4),
                            m.get("citation"),
                            m.get("section"),
                            m.get("text"),
                        ]
                        for m in matches
                    ],
                    title="RAG SEARCH MATCHES",
                ),
            )
            return
        if act == "auto-inject":
            res = await self._client.rag_action("auto_inject", enabled=ns.state == "on")
            self._emit(ns, res, lambda d: f"RAG auto_inject={d.get('auto_inject')}")
            return
        res = await self._client.delete_rag_doc(ns.doc_id)
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title="RAG DOCUMENT DELETED"))

    async def _cmd_vision(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "status":
            res = await self._client.get_vision_status()
            self._emit(
                ns,
                res,
                lambda d: render_kv(
                    [
                        ("Enabled", d.get("enabled")),
                        ("Streaming", d.get("streaming")),
                        ("Target", d.get("target")),
                        ("Frames Sent", d.get("frames_sent")),
                        ("Skipped Static", d.get("frames_skipped_static")),
                        ("Skipped Sensitive", d.get("frames_skipped_sensitive")),
                        ("Has Preview", d.get("has_preview")),
                    ],
                    title="SCREEN VISION STATUS",
                ),
            )
            return
        if act == "on":
            res = await self._client.vision_action("toggle", enabled=True, target=ns.target or None)
        elif act == "off":
            res = await self._client.vision_action("toggle", enabled=False)
        elif act == "target":
            res = await self._client.vision_action("config", target=ns.target)
        elif act == "config":
            body: dict[str, Any] = {}
            if ns.resolution:
                body["media_resolution"] = ns.resolution
            if ns.fps is not None:
                body["max_fps"] = ns.fps
            res = await self._client.vision_action("config", **body)
        else:
            snap_res = await self._client.vision_action("snap", target=ns.target or None)
            if ns.save_path and snap_res.get("status") == "captured":
                jpg = await self._client.get_vision_preview_bytes()
                out = Path(ns.save_path)
                out.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(out.write_bytes, jpg)
                snap_res = {**snap_res, "saved_path": str(out), "bytes": len(jpg)}
            res = snap_res
        self._emit(ns, res, lambda d: render_kv(list(d.items()), title=f"VISION {act.upper()}"))

    async def _cmd_logs(self, ns: argparse.Namespace) -> None:
        act = str(ns.cli_action)
        if act == "env":
            res = await self._client.get_env_diagnostics()
            self._emit(
                ns, res, lambda d: render_kv(list(d.items()), title="ENVIRONMENT DIAGNOSTICS")
            )
            return
        res = await self._client.get_logs(limit=ns.limit, level=ns.level, q=ns.q)
        self._emit(
            ns,
            res,
            lambda d: (
                f"--- LOGS: {d.get('log_file')} ({len(d.get('lines') or [])} lines) ---\n"
                + "\n".join(str(line) for line in (d.get("lines") or ["(empty)"]))
            ),
        )


__all__ = ["CliControlDispatcher"]
