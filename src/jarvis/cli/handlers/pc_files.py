"""PC automation, filesystem, browser CDP, and screen vision CLI handlers."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from jarvis.cli.formatters import render_kv, render_table
from jarvis.cli.handlers._base import DispatcherMixinBase


class PcFilesHandlersMixin(DispatcherMixinBase):
    """Handles `pc`, `files`, `browser`, and `vision` command groups."""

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
