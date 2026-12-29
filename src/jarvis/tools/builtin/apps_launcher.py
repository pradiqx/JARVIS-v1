"""Windows application launcher, URL opener, and window focus/close tools."""

from __future__ import annotations

import asyncio
import ctypes
import os
import subprocess
import webbrowser
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import psutil
from pydantic import BaseModel, Field

from jarvis.config.settings import ToolsConfig
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult

_BLOCKED_BINARIES = frozenset(
    {
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "regedit",
        "regedit.exe",
        "reg",
        "reg.exe",
        "taskkill",
        "taskkill.exe",
        "wscript",
        "wscript.exe",
        "cscript",
        "cscript.exe",
        "mshta",
        "mshta.exe",
        "rundll32",
        "rundll32.exe",
        "diskpart",
        "diskpart.exe",
        "bcdedit",
        "bcdedit.exe",
        "wsl",
        "wsl.exe",
        "bash",
        "bash.exe",
        "net",
        "net.exe",
        "sc",
        "sc.exe",
        "schtasks",
        "schtasks.exe",
    }
)

_BLOCKED_SCRIPT_SUFFIXES = frozenset(
    {".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".msi"}
)

_CRITICAL_PROCESSES = frozenset(
    {
        "explorer.exe",
        "csrss.exe",
        "lsass.exe",
        "winlogon.exe",
        "services.exe",
        "smss.exe",
        "dwm.exe",
        "svchost.exe",
        "system",
        "registry",
        "fontdrvhost.exe",
        "wininit.exe",
        "sihost.exe",
        "taskmgr.exe",
    }
)

_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})
_SAFE_ALIAS_URI_PREFIXES = ("ms-settings:",)


@dataclass(frozen=True)
class RunningWindow:
    """Visible desktop top-level window descriptor."""

    pid: int
    process_name: str
    title: str
    hwnd: int = 0


class AppLauncherBackend(Protocol):
    """Injectable Windows app/URL/window backend."""

    def find_start_menu_shortcut(self, app_name: str) -> str | None:
        """Return safe Start Menu shortcut path matching `app_name`, or None."""

    def launch_target(self, target: str) -> None:
        """Launch an application target, alias command, or shortcut."""

    def open_url(self, url: str) -> None:
        """Open an HTTP/HTTPS URL in the user's default browser."""

    def list_running_windows(self) -> list[RunningWindow]:
        """Return visible desktop windows."""

    def focus_window(self, hwnd: int) -> bool:
        """Bring the given window handle to the foreground."""

    def close_window(self, hwnd: int) -> bool:
        """Send a graceful WM_CLOSE message to the given window handle."""


def _is_blocked_binary_name(value: str) -> bool:
    cleaned = value.strip().strip('"').strip("'").lower()
    if not cleaned:
        return False
    basename = Path(cleaned).name.lower()
    stem = Path(cleaned).stem.lower()
    if basename in _BLOCKED_BINARIES or stem in _BLOCKED_BINARIES:
        return True
    return Path(basename).suffix.lower() in _BLOCKED_SCRIPT_SUFFIXES


def _looks_like_explicit_path(value: str) -> bool:
    stripped = value.strip()
    return any(sep in stripped for sep in ("\\", "/", ":")) or stripped.lower().endswith(
        (".exe", ".lnk")
    )


def _default_start_menu_dirs() -> list[Path]:
    dirs: list[Path] = []
    for env_key in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(env_key)
        if base:
            candidate = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if candidate.exists():
                dirs.append(candidate)
    return dirs


class WindowsAppLauncherBackend:
    """Native Windows implementation using Start Menu shortcuts, os.startfile, and user32."""

    def __init__(self, start_menu_dirs: Sequence[Path] | None = None) -> None:
        self._start_menu_dirs = (
            list(start_menu_dirs) if start_menu_dirs is not None else _default_start_menu_dirs()
        )
        self._shortcut_cache: dict[str, Path] | None = None

    def _scan_start_menu(self) -> dict[str, Path]:
        if self._shortcut_cache is not None:
            return self._shortcut_cache
        found: dict[str, Path] = {}
        for root in self._start_menu_dirs:
            if not root.exists():
                continue
            for item in root.rglob("*"):
                if item.suffix.lower() not in {".lnk", ".appref-ms"}:
                    continue
                key = " ".join(item.stem.lower().split())
                if _is_blocked_binary_name(key):
                    continue
                if any(word in key for word in ("uninstall", "command prompt", "powershell")):
                    continue
                found.setdefault(key, item)
        self._shortcut_cache = found
        return found

    def find_start_menu_shortcut(self, app_name: str) -> str | None:
        """Resolve a desktop app name to a Start Menu shortcut if available."""
        query = " ".join(app_name.lower().split())
        if not query or _is_blocked_binary_name(query):
            return None
        shortcuts = self._scan_start_menu()
        if query in shortcuts:
            return str(shortcuts[query])
        for name, path in shortcuts.items():
            if query in name:
                return str(path)
        return None

    def launch_target(self, target: str) -> None:
        """Launch an app executable, alias, ms-settings URI, or .lnk shortcut."""
        cleaned = target.strip()
        if cleaned.lower().startswith(_SAFE_ALIAS_URI_PREFIXES) or cleaned.lower().endswith(
            (".lnk", ".appref-ms")
        ):
            os.startfile(cleaned)  # noqa: S606
            return

        target_path = Path(cleaned)
        if target_path.is_absolute() or "\\" in cleaned or "/" in cleaned:
            if not target_path.exists():
                raise FileNotFoundError(f"Executable not found: {cleaned}")
            os.startfile(str(target_path))  # noqa: S606
            return

        subprocess.Popen(  # noqa: S603 - allowlisted app executable with shell=False
            [cleaned],
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def open_url(self, url: str) -> None:
        """Open URL in the user's default browser."""
        opened = webbrowser.open(url, new=2)
        if not opened:
            os.startfile(url)  # noqa: S606

    def list_running_windows(self) -> list[RunningWindow]:
        """Enumerate visible top-level Windows desktop windows with process names."""
        user32 = ctypes.windll.user32
        windows: list[RunningWindow] = []
        pid_names: dict[int, str] = {}

        enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            proc_id = int(pid.value)
            if proc_id <= 0:
                return True
            proc_name = pid_names.get(proc_id)
            if proc_name is None:
                try:
                    proc_name = psutil.Process(proc_id).name()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    proc_name = "unknown"
                pid_names[proc_id] = proc_name
            windows.append(
                RunningWindow(pid=proc_id, process_name=proc_name, title=title, hwnd=int(hwnd))
            )
            return True

        user32.EnumWindows(enum_proc_type(_callback), 0)
        return windows

    def focus_window(self, hwnd: int) -> bool:
        """Restore if minimized and focus the target window."""
        user32 = ctypes.windll.user32
        sw_restore = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, sw_restore)
        if user32.SetForegroundWindow(hwnd):
            return True
        # Fallback: temporarily attach input thread to foreground window
        fg = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        if fg_tid and fg_tid != cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, True)
            ok = bool(user32.SetForegroundWindow(hwnd))
            user32.AttachThreadInput(cur_tid, fg_tid, False)
            return ok
        return False

    def close_window(self, hwnd: int) -> bool:
        """Politely request window close via WM_CLOSE."""
        wm_close = 0x0010
        return bool(ctypes.windll.user32.PostMessageW(hwnd, wm_close, 0, 0))


class OpenAppArgs(BaseModel):
    """Arguments accepted by open_app."""

    app_name: str = Field(
        min_length=1,
        description="App name (e.g. 'chrome', 'notepad', 'vscode', 'spotify') or file path.",
    )


class OpenAppTool(BaseTool):
    """Opens curated Windows aliases & Start Menu apps (Tier 1) or unlisted paths (Tier 2)."""

    name = "open_app"
    description = (
        "Launch a Windows desktop application by common name (e.g. Chrome, Notepad, "
        "Calculator, VS Code, Explorer, Spotify, Settings) or approved executable path."
    )
    risk_tier = RiskTier.SAFE
    args_schema = OpenAppArgs

    def __init__(
        self,
        tools_config: ToolsConfig | None = None,
        backend: AppLauncherBackend | None = None,
    ) -> None:
        cfg = tools_config or ToolsConfig()
        self._aliases = {k.strip().lower(): v for k, v in cfg.app_aliases.items()}
        self._backend = backend or WindowsAppLauncherBackend()

    def _resolve_candidate(self, app_name: str) -> tuple[str, RiskTier, bool]:
        query = app_name.strip()
        lower = query.lower()
        if lower in self._aliases:
            return self._aliases[lower], RiskTier.SAFE, True
        shortcut = self._backend.find_start_menu_shortcut(query)
        if shortcut is not None:
            return shortcut, RiskTier.SAFE, True
        return query, RiskTier.CONFIRM, False

    def validate_safety(self, args: OpenAppArgs) -> str | None:
        raw = args.app_name.strip()
        if _is_blocked_binary_name(raw):
            return f"Launching shell or administrative binary '{raw}' via open_app is blocked."
        resolved, _, _ = self._resolve_candidate(raw)
        if _is_blocked_binary_name(resolved):
            return f"Target '{resolved}' is a blocked shell or administrative binary."
        return None

    def effective_risk_tier(self, args: OpenAppArgs) -> RiskTier:
        _, tier, _ = self._resolve_candidate(args.app_name)
        return tier

    def extra_path_values(self, args: OpenAppArgs) -> Sequence[str]:
        resolved, tier, is_known = self._resolve_candidate(args.app_name)
        if is_known or tier == RiskTier.SAFE:
            return ()
        if _looks_like_explicit_path(resolved):
            return (resolved,)
        return ()

    async def execute(self, args: OpenAppArgs) -> ToolResult:
        resolved, tier, is_known = self._resolve_candidate(args.app_name)
        if not is_known and not _looks_like_explicit_path(resolved):
            return ToolResult(
                success=False,
                error=(
                    f"Application '{args.app_name}' was not found in app_aliases or Start Menu. "
                    "Provide an allowed executable path or add it to tools.app_aliases."
                ),
            )
        try:
            await asyncio.to_thread(self._backend.launch_target, resolved)
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to launch '{args.app_name}': {exc}")
        return ToolResult(
            success=True,
            data={
                "app": args.app_name,
                "target": resolved,
                "tier": tier.value,
            },
        )


class OpenUrlArgs(BaseModel):
    """Arguments accepted by open_url."""

    url: str = Field(min_length=4, description="Public HTTP or HTTPS URL to open in browser.")


def _validate_browser_url(raw_url: str) -> str | None:
    cleaned = raw_url.strip()
    if any(ch.isspace() for ch in cleaned):
        return "URL must not contain whitespace."
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _ALLOWED_URL_SCHEMES or not parsed.netloc:
        return "Only valid http:// or https:// URLs are allowed."
    return None


class OpenUrlTool(BaseTool):
    """Opens a validated http/https URL in the user's default web browser."""

    name = "open_url"
    description = "Open an http:// or https:// website URL in the default Windows web browser."
    risk_tier = RiskTier.SAFE
    args_schema = OpenUrlArgs

    def __init__(self, backend: AppLauncherBackend | None = None) -> None:
        self._backend = backend or WindowsAppLauncherBackend()

    def validate_safety(self, args: OpenUrlArgs) -> str | None:
        return _validate_browser_url(args.url)

    async def execute(self, args: OpenUrlArgs) -> ToolResult:
        cleaned = args.url.strip()
        await asyncio.to_thread(self._backend.open_url, cleaned)
        return ToolResult(success=True, data={"opened_url": cleaned})


class ListRunningAppsTool(BaseTool):
    """Lists visible open desktop windows and their process names."""

    name = "list_running_apps"
    description = "List currently open visible Windows desktop windows and application names."
    risk_tier = RiskTier.SAFE
    args_schema = EmptyArgs

    def __init__(self, backend: AppLauncherBackend | None = None) -> None:
        self._backend = backend or WindowsAppLauncherBackend()

    async def execute(self, _args: EmptyArgs) -> ToolResult:
        windows = await asyncio.to_thread(self._backend.list_running_windows)
        items = [
            {"pid": w.pid, "process_name": w.process_name, "title": w.title} for w in windows[:40]
        ]
        return ToolResult(success=True, data={"count": len(items), "windows": items})


def _match_windows(windows: Sequence[RunningWindow], query: str) -> list[RunningWindow]:
    needle = query.strip().lower()
    if not needle:
        return []
    exact = [
        w
        for w in windows
        if w.process_name.lower() in {needle, f"{needle}.exe"} or w.title.lower() == needle
    ]
    if exact:
        return exact
    return [w for w in windows if needle in w.process_name.lower() or needle in w.title.lower()]


class AppQueryArgs(BaseModel):
    """Arguments accepted by focus_app and close_app."""

    app_name: str = Field(
        min_length=1,
        description="Process name or window title substring (e.g. 'notepad', 'chrome').",
    )


class FocusAppTool(BaseTool):
    """Brings a matching running Windows application window to the foreground."""

    name = "focus_app"
    description = "Bring a running Windows application or window to the foreground."
    risk_tier = RiskTier.SAFE
    args_schema = AppQueryArgs

    def __init__(self, backend: AppLauncherBackend | None = None) -> None:
        self._backend = backend or WindowsAppLauncherBackend()

    async def execute(self, args: AppQueryArgs) -> ToolResult:
        windows = await asyncio.to_thread(self._backend.list_running_windows)
        matches = _match_windows(windows, args.app_name)
        if not matches:
            return ToolResult(
                success=False,
                error=f"No visible running window matched '{args.app_name}'.",
            )
        target = matches[0]
        focused = await asyncio.to_thread(self._backend.focus_window, target.hwnd)
        return ToolResult(
            success=focused,
            data={"pid": target.pid, "process_name": target.process_name, "title": target.title},
            error=None if focused else f"Windows blocked focusing '{target.title}'.",
        )


class CloseAppTool(BaseTool):
    """Gracefully closes a running desktop application window after Tier-2 confirmation."""

    name = "close_app"
    description = (
        "Gracefully close a running desktop application window by name or title. "
        "Requires user confirmation and protects critical OS processes."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = AppQueryArgs

    def __init__(self, backend: AppLauncherBackend | None = None) -> None:
        self._backend = backend or WindowsAppLauncherBackend()

    def validate_safety(self, args: AppQueryArgs) -> str | None:
        lower = args.app_name.strip().lower()
        normalized = lower if lower.endswith(".exe") else f"{lower}.exe"
        if lower in _CRITICAL_PROCESSES or normalized in _CRITICAL_PROCESSES:
            return f"Closing critical Windows system process '{args.app_name}' is blocked."
        return None

    async def execute(self, args: AppQueryArgs) -> ToolResult:
        windows = await asyncio.to_thread(self._backend.list_running_windows)
        matches = _match_windows(windows, args.app_name)
        self_pid = os.getpid()
        safe_matches = [
            w
            for w in matches
            if w.pid != self_pid and w.process_name.lower() not in _CRITICAL_PROCESSES
        ]
        if not safe_matches:
            if matches:
                return ToolResult(
                    success=False,
                    error="Matched window belongs to JARVIS or a protected Windows system process.",
                )
            return ToolResult(
                success=False,
                error=f"No closeable running window matched '{args.app_name}'.",
            )

        closed: list[dict[str, Any]] = [
            {"pid": win.pid, "process_name": win.process_name, "title": win.title}
            for win in safe_matches
            if await asyncio.to_thread(self._backend.close_window, win.hwnd)
        ]
        if not closed:
            return ToolResult(
                success=False,
                error=f"Failed to send close signal to '{args.app_name}'.",
            )
        return ToolResult(success=True, data={"closed_count": len(closed), "closed": closed})
