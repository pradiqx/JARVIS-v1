"""System, session, settings, and logs CLI command handlers."""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Sequence
from typing import Any

from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase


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


class SystemHandlersMixin(DispatcherMixinBase):
    """Handles `status`, `session`, `settings`, and `logs` command groups."""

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
                ("Gemini Safety Mode", state.get("gemini_safety_mode", "off")),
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
