"""Native Windows desktop app bridges: File Explorer COM, WinRT Media, and Office COM."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import ctypes.wintypes
import json
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import unquote, urlparse

from pydantic import BaseModel, Field

from jarvis.config.settings import VisionConfig, resolve_powershell_executable
from jarvis.security.path_guard import _PROTECTED_DIRS, _PROTECTED_FILENAMES, _PROTECTED_SUFFIXES
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult, sanitize_untrusted_text
from jarvis.tools.builtin.screen_vision import is_sensitive_window

_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_MEDIA_VK_MAP: dict[str, int] = {
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "play_pause": 0xB3,
    "play": 0xB3,
    "pause": 0xB3,
}

_CELL_ADDR_RE = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}$")
_RANGE_ADDR_RE = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]{0,6}(?::[A-Za-z]{1,3}[1-9][0-9]{0,6})?$")
_DDE_DANGEROUS_RE = re.compile(
    r"(?:^\s*[=+\-@]?(?:cmd|powershell|pwsh|mshta|wscript|cscript|rundll32)\s*\|"
    r"|^\s*=.*\bwebservice\s*\()",
    re.IGNORECASE,
)


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.wintypes.DWORD), ("union", _INPUT_UNION)]


def _is_protected_local_path(raw_path: str) -> bool:
    try:
        p = Path(raw_path)
    except Exception:
        return True
    name = p.name.lower()
    if name in _PROTECTED_FILENAMES or name.startswith(".env."):
        return True
    if p.suffix.lower() in _PROTECTED_SUFFIXES:
        return True
    return any(part.lower() in _PROTECTED_DIRS for part in p.parts)


def _decode_file_url(raw_url: str) -> str:
    if not raw_url.lower().startswith("file://"):
        return raw_url
    parsed = urlparse(raw_url)
    path_part = unquote(parsed.path or "")
    if len(path_part) >= 3 and path_part[0] == "/" and path_part[2] == ":":
        path_part = path_part[1:]
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        return f"//{parsed.netloc}{path_part}"
    return str(Path(path_part))


def _col_letters_to_index(letters: str) -> int:
    total = 0
    for ch in letters.upper():
        total = total * 26 + (ord(ch) - ord("A") + 1)
    return total


def _parse_cell_coords(cell_ref: str) -> tuple[int, int]:
    cleaned = cell_ref.strip().upper()
    m = re.match(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$", cleaned)
    if not m:
        raise ValueError(f"Invalid Excel cell reference: '{cell_ref}'.")
    return int(m.group(2)), _col_letters_to_index(m.group(1))


def _has_dangerous_excel_formula(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    return bool(_DDE_DANGEROUS_RE.search(val))


# ---------------------------------------------------------------------------
# File Explorer COM Bridge
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExplorerWindowInfo:
    """Open Windows File Explorer tab/window snapshot."""

    title: str
    folder_path: str
    selected_paths: tuple[str, ...] = ()
    focused_path: str | None = None
    hwnd: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize Explorer state cleanly with sensitive-path redaction."""
        return {
            "title": sanitize_untrusted_text(self.title),
            "folder_path": self.folder_path,
            "selected_paths": list(self.selected_paths),
            "focused_path": self.focused_path,
            "hwnd": self.hwnd,
        }


class ExplorerBackend(Protocol):
    """Injectable File Explorer COM backend."""

    def list_windows(self) -> list[ExplorerWindowInfo]:
        """Return open File Explorer windows, current folder paths, and selected files."""

    def open_folder(self, path: Path) -> None:
        """Open a folder cleanly in File Explorer."""

    def reveal_item(self, path: Path) -> None:
        """Open File Explorer and highlight the target file or folder."""


class WindowsExplorerBackend:
    """Native Shell.Application COM + explorer.exe launcher backend."""

    def list_windows(self) -> list[ExplorerWindowInfo]:
        import comtypes
        import comtypes.client

        windows: list[ExplorerWindowInfo] = []
        comtypes.CoInitialize()
        try:
            shell = comtypes.client.CreateObject("Shell.Application")
            com_windows = shell.Windows()
            count = int(com_windows.Count)
            for idx in range(count):
                win = None
                with contextlib.suppress(Exception):
                    win = com_windows.Item(idx)
                if win is None:
                    continue
                raw_url = ""
                title = ""
                hwnd = 0
                with contextlib.suppress(Exception):
                    raw_url = str(win.LocationURL or "")
                with contextlib.suppress(Exception):
                    title = str(win.LocationName or "")
                with contextlib.suppress(Exception):
                    hwnd = int(win.HWND or 0)

                if not raw_url.lower().startswith("file://"):
                    continue
                folder_path = _decode_file_url(raw_url)
                if _is_protected_local_path(folder_path):
                    continue

                selected: list[str] = []
                focused: str | None = None
                with contextlib.suppress(Exception):
                    doc = win.Document
                    if doc is not None:
                        sel_items = doc.SelectedItems()
                        sel_count = int(sel_items.Count)
                        for s_idx in range(min(sel_count, 50)):
                            item_path = str(sel_items.Item(s_idx).Path or "")
                            if item_path and not _is_protected_local_path(item_path):
                                selected.append(item_path)
                        foc = getattr(doc, "FocusedItem", None)
                        if foc is not None:
                            foc_path = str(foc.Path or "")
                            if foc_path and not _is_protected_local_path(foc_path):
                                focused = foc_path

                windows.append(
                    ExplorerWindowInfo(
                        title=title or Path(folder_path).name or folder_path,
                        folder_path=folder_path,
                        selected_paths=tuple(selected),
                        focused_path=focused,
                        hwnd=hwnd,
                    )
                )
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()
        return windows

    def open_folder(self, path: Path) -> None:
        resolved = path.resolve(strict=False)
        if not resolved.is_dir():
            raise FileNotFoundError(f"Directory not found: {resolved}")
        os.startfile(str(resolved))  # noqa: S606

    def reveal_item(self, path: Path) -> None:
        resolved = path.resolve(strict=False)
        if not resolved.exists():
            raise FileNotFoundError(f"Path not found: {resolved}")
        explorer_exe = (
            shutil.which("explorer.exe")
            or str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "explorer.exe")
        )
        subprocess.Popen(  # noqa: S603 - resolved explorer.exe path with shell=False
            [explorer_exe, f"/select,{resolved}"],
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


class ExplorerContextArgs(BaseModel):
    """Arguments accepted by explorer_context."""

    action: Literal["status", "open_folder", "reveal_item"] = Field(
        default="status",
        description="Inspect open Explorer windows/selections, open a folder, or reveal a file.",
    )
    path: str | None = Field(
        default=None,
        description="Target folder/file path (required for open_folder and reveal_item).",
    )


class ExplorerBridgeTool(BaseTool):
    """Reads File Explorer context (`Tier 1`) and opens/reveals paths (`Tier 2`)."""

    name = "explorer_context"
    description = (
        "Inspect currently open Windows File Explorer folders and selected files, open a folder, "
        "or highlight a file in File Explorer."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ExplorerContextArgs
    path_arg_names = ("path",)
    untrusted_external_output = True

    def __init__(self, backend: ExplorerBackend | None = None) -> None:
        self._backend = backend or WindowsExplorerBackend()

    def effective_risk_tier(self, args: ExplorerContextArgs) -> RiskTier:
        return RiskTier.SAFE if args.action == "status" else RiskTier.CONFIRM

    def validate_safety(self, args: ExplorerContextArgs) -> str | None:
        if args.action in {"open_folder", "reveal_item"} and not (args.path and args.path.strip()):
            return f"Provide a target 'path' for action='{args.action}'."
        return None

    async def execute(self, args: ExplorerContextArgs) -> ToolResult:
        try:
            if args.action == "status":
                wins = await asyncio.to_thread(self._backend.list_windows)
                return ToolResult(
                    success=True,
                    data={
                        "action": "status",
                        "count": len(wins),
                        "windows": [w.to_dict() for w in wins],
                    },
                )
            if args.path is None:
                raise ValueError("Missing 'path' for Explorer action.")
            raw_target = args.path.strip()

            def _run_path_action() -> Path:
                target = Path(raw_target).expanduser().resolve(strict=False)
                if args.action == "open_folder":
                    self._backend.open_folder(target)
                else:
                    self._backend.reveal_item(target)
                return target

            target = await asyncio.to_thread(_run_path_action)
            return ToolResult(
                success=True,
                data={"action": args.action, "path": str(target)},
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Explorer action failed: {exc}")


# ---------------------------------------------------------------------------
# Windows Media Transport Bridge
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MediaSessionStatus:
    """Now Playing telemetry from Windows GlobalSystemMediaTransportControls."""

    has_session: bool
    app_id: str = ""
    title: str = ""
    artist: str = ""
    album: str = ""
    playback_status: str = "None"

    def to_dict(self) -> dict[str, Any]:
        """Serialize active media track safely."""
        return {
            "has_session": self.has_session,
            "app_id": sanitize_untrusted_text(self.app_id),
            "title": sanitize_untrusted_text(self.title),
            "artist": sanitize_untrusted_text(self.artist),
            "album": sanitize_untrusted_text(self.album),
            "playback_status": sanitize_untrusted_text(self.playback_status),
        }


class MediaBackend(Protocol):
    """Injectable Windows system media transport backend."""

    def get_status(self) -> MediaSessionStatus:
        """Query current system media session track metadata and playback status."""

    def transport(
        self, action: Literal["play", "pause", "play_pause", "next", "previous", "stop"]
    ) -> str:
        """Send media playback control command and return execution method used."""


class WindowsMediaBackend:
    """WinRT GSMTC status/control backend with Win32 VK_MEDIA_* SendInput fallback."""

    def __init__(self, *, timeout_seconds: float = 4.0) -> None:
        self._timeout_seconds = timeout_seconds

    @staticmethod
    def _send_media_vk(vk_code: int) -> None:
        user32 = ctypes.windll.user32
        events = [
            _INPUT(
                type=_INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk_code, dwFlags=0)),
            ),
            _INPUT(
                type=_INPUT_KEYBOARD,
                union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk_code, dwFlags=_KEYEVENTF_KEYUP)),
            ),
        ]
        arr = (_INPUT * 2)(*events)
        user32.SendInput(2, arr, ctypes.sizeof(_INPUT))

    def _run_gsmtc_ps(self, ps_body: str) -> str:
        header = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, "
            "Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null; "
            "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { "
            "$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
            "$_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' })[0]; "
            "$sType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]; "
            "$op = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::"
            "RequestAsync(); "
            "$mgr = $asTask.MakeGenericMethod($sType).Invoke($null, @($op))"
            ".GetAwaiter().GetResult(); "
            "$cur = $mgr.GetCurrentSession(); "
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(  # noqa: S603 - resolved PowerShell binary with shell=False
            [
                resolve_powershell_executable(),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                header + ps_body,
            ],
            capture_output=True,
            text=True,
            timeout=self._timeout_seconds,
            creationflags=creationflags,
            check=False,
            shell=False,
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout.strip()

    def get_status(self) -> MediaSessionStatus:
        """Query active WinRT GSMTC media session details cleanly."""
        ps_body = (
            "if ($cur -eq $null) { "
            "  Write-Output '{\"has_session\":false}'; exit 0 "
            "}; "
            "$pType = "
            "[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]; "
            "$op2 = $cur.TryGetMediaPropertiesAsync(); "
            "$info = $asTask.MakeGenericMethod($pType).Invoke($null, @($op2))"
            ".GetAwaiter().GetResult(); "
            "$pb = $cur.GetPlaybackInfo(); "
            "$obj = @{ "
            "  has_session = $true; "
            "  app_id = [string]$cur.SourceAppUserModelId; "
            "  title = [string]$info.Title; "
            "  artist = [string]$info.Artist; "
            "  album = [string]$info.AlbumTitle; "
            "  playback_status = [string]$pb.PlaybackStatus "
            "}; "
            "$obj | ConvertTo-Json -Compress"
        )
        raw = ""
        with contextlib.suppress(Exception):
            raw = self._run_gsmtc_ps(ps_body)
        if not raw:
            return MediaSessionStatus(has_session=False)
        try:
            data = json.loads(raw)
        except Exception:
            return MediaSessionStatus(has_session=False)
        if not isinstance(data, dict) or not data.get("has_session"):
            return MediaSessionStatus(has_session=False)
        return MediaSessionStatus(
            has_session=True,
            app_id=str(data.get("app_id") or ""),
            title=str(data.get("title") or ""),
            artist=str(data.get("artist") or ""),
            album=str(data.get("album") or ""),
            playback_status=str(data.get("playback_status") or "Unknown"),
        )

    def transport(
        self, action: Literal["play", "pause", "play_pause", "next", "previous", "stop"]
    ) -> str:
        """Control system media via WinRT GSMTC, falling back to hardware VK_MEDIA_* keys."""
        method_map = {
            "play": "TryPlayAsync",
            "pause": "TryPauseAsync",
            "play_pause": "TryTogglePlayPauseAsync",
            "next": "TrySkipNextAsync",
            "previous": "TrySkipPreviousAsync",
            "stop": "TryStopAsync",
        }
        method_name = method_map[action]
        ps_body = (
            "if ($cur -eq $null) { Write-Output 'NONE'; exit 0 }; "
            f"$op = $cur.{method_name}(); "
            "$ok = $asTask.MakeGenericMethod([bool]).Invoke($null, @($op))"
            ".GetAwaiter().GetResult(); "
            "if ($ok) { Write-Output 'GSMTC_OK' } else { Write-Output 'GSMTC_FALSE' }"
        )
        with contextlib.suppress(Exception):
            out = self._run_gsmtc_ps(ps_body)
            if "GSMTC_OK" in out:
                return f"winrt_gsmtc:{method_name}"

        self._send_media_vk(_MEDIA_VK_MAP[action])
        return f"win32_sendinput:{action}"


class MediaControlArgs(BaseModel):
    """Arguments accepted by media_control."""

    action: Literal["status", "play", "pause", "play_pause", "next", "previous", "stop"] = Field(
        default="status",
        description="Inspect current playing media or control system media playback.",
    )


class MediaControlTool(BaseTool):
    """Inspects Now Playing metadata and controls media apps (Spotify, Chrome/Edge, VLC)."""

    name = "media_control"
    description = (
        "Check what song or video is currently playing on Windows and control Play, Pause, "
        "Next, Previous, or Stop across Spotify, browsers, and media players."
    )
    risk_tier = RiskTier.SAFE
    args_schema = MediaControlArgs
    untrusted_external_output = True

    def __init__(self, backend: MediaBackend | None = None) -> None:
        self._backend = backend or WindowsMediaBackend()

    async def execute(self, args: MediaControlArgs) -> ToolResult:
        try:
            if args.action == "status":
                status = await asyncio.to_thread(self._backend.get_status)
                return ToolResult(success=True, data=status.to_dict())

            method = await asyncio.to_thread(self._backend.transport, args.action)
            status = await asyncio.to_thread(self._backend.get_status)
            return ToolResult(
                success=True,
                data={
                    "action": args.action,
                    "method": method,
                    **status.to_dict(),
                },
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Media control failed: {exc}")


# ---------------------------------------------------------------------------
# Microsoft Office COM Bridge (Word & Excel)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OfficeStatus:
    """Snapshot of currently open Microsoft Word and Excel instances."""

    word_active: bool = False
    word_doc_name: str | None = None
    word_doc_path: str | None = None
    word_count: int = 0
    excel_active: bool = False
    excel_workbook_name: str | None = None
    excel_workbook_path: str | None = None
    excel_active_sheet: str | None = None
    excel_sheets: tuple[str, ...] = ()
    excel_selection: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize open Office application summary cleanly."""
        return {
            "word": {
                "active": self.word_active,
                "doc_name": sanitize_untrusted_text(self.word_doc_name or "") or None,
                "doc_path": self.word_doc_path,
                "word_count": self.word_count,
            },
            "excel": {
                "active": self.excel_active,
                "workbook_name": sanitize_untrusted_text(self.excel_workbook_name or "") or None,
                "workbook_path": self.excel_workbook_path,
                "active_sheet": sanitize_untrusted_text(self.excel_active_sheet or "") or None,
                "sheets": [sanitize_untrusted_text(s) for s in self.excel_sheets],
                "selection": self.excel_selection,
            },
        }


class OfficeBackend(Protocol):
    """Injectable Microsoft Word & Excel COM bridge."""

    def get_status(self) -> OfficeStatus:
        """Inspect running Word and Excel active document/workbook metadata."""

    def read_content(
        self,
        *,
        app: Literal["word", "excel"],
        cell_range: str | None = None,
        sheet: str | None = None,
        max_chars: int = 4000,
        max_rows: int = 30,
        max_cols: int = 15,
    ) -> dict[str, Any]:
        """Read active Word document/selection text or Excel sheet range."""

    def word_edit(
        self,
        *,
        mode: Literal["append_text", "replace_selection"],
        text: str,
    ) -> dict[str, Any]:
        """Append text or type at active selection inside an open Word document."""

    def excel_set_cell(
        self,
        *,
        cell: str,
        value: str | int | float,
        sheet: str | None = None,
    ) -> dict[str, Any]:
        """Write a single cell value in an open Excel workbook."""

    def excel_write_range(
        self,
        *,
        start_cell: str,
        rows: list[list[str | int | float]],
        sheet: str | None = None,
    ) -> dict[str, Any]:
        """Write a bounded 2D grid of values starting at `start_cell` in Excel."""


class WindowsOfficeBackend:
    """Native COM GetActiveObject bridge for running Word & Excel instances."""

    def __init__(self, *, blocked_patterns: Sequence[str] | None = None) -> None:
        self._blocked_patterns = list(
            blocked_patterns
            if blocked_patterns is not None
            else VisionConfig().blocked_window_patterns
        )

    def _assert_safe_doc(self, name: str, full_name: str, app_label: str) -> None:
        if full_name and _is_protected_local_path(full_name):
            raise PermissionError(f"Refusing {app_label} access to protected file '{full_name}'.")
        hit = is_sensitive_window(f"{name} {full_name}", app_label, self._blocked_patterns)
        if hit:
            raise PermissionError(f"Document '{name}' matched sensitive-window filter ('{hit}').")

    @staticmethod
    def _get_active_word() -> Any | None:
        import comtypes.client

        with contextlib.suppress(Exception):
            app = comtypes.client.GetActiveObject("Word.Application")
            if app is not None and int(app.Documents.Count) > 0:
                return app
        return None

    @staticmethod
    def _get_active_excel() -> Any | None:
        import comtypes.client

        with contextlib.suppress(Exception):
            app = comtypes.client.GetActiveObject("Excel.Application")
            if app is not None and app.ActiveWorkbook is not None:
                return app
        return None

    def get_status(self) -> OfficeStatus:
        """Inspect active Word and Excel COM sessions without spawning new instances."""
        import comtypes

        comtypes.CoInitialize()
        try:
            word_active = False
            word_name: str | None = None
            word_path: str | None = None
            word_count = 0
            w_app = self._get_active_word()
            if w_app is not None:
                doc = w_app.ActiveDocument
                d_name = str(doc.Name or "")
                d_full = str(doc.FullName or "")
                self._assert_safe_doc(d_name, d_full, "winword.exe")
                word_active = True
                word_name = d_name
                word_path = d_full or None
                with contextlib.suppress(Exception):
                    word_count = int(doc.Words.Count)

            excel_active = False
            wb_name: str | None = None
            wb_path: str | None = None
            active_sheet: str | None = None
            sheets: list[str] = []
            sel_addr: str | None = None
            e_app = self._get_active_excel()
            if e_app is not None:
                wb = e_app.ActiveWorkbook
                w_name = str(wb.Name or "")
                w_full = str(wb.FullName or "")
                self._assert_safe_doc(w_name, w_full, "excel.exe")
                excel_active = True
                wb_name = w_name
                wb_path = w_full or None
                with contextlib.suppress(Exception):
                    active_sheet = str(e_app.ActiveSheet.Name or "")
                with contextlib.suppress(Exception):
                    sheets.extend(
                        str(wb.Worksheets.Item(idx).Name)
                        for idx in range(1, int(wb.Worksheets.Count) + 1)
                    )
                with contextlib.suppress(Exception):
                    sel_addr = str(e_app.Selection.Address(False, False))

            return OfficeStatus(
                word_active=word_active,
                word_doc_name=word_name,
                word_doc_path=word_path,
                word_count=word_count,
                excel_active=excel_active,
                excel_workbook_name=wb_name,
                excel_workbook_path=wb_path,
                excel_active_sheet=active_sheet,
                excel_sheets=tuple(sheets),
                excel_selection=sel_addr,
            )
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def _resolve_worksheet(self, e_app: Any, sheet: str | None) -> Any:
        wb = e_app.ActiveWorkbook
        self._assert_safe_doc(str(wb.Name or ""), str(wb.FullName or ""), "excel.exe")
        if sheet and sheet.strip():
            return wb.Worksheets.Item(sheet.strip())
        return e_app.ActiveSheet

    def read_content(
        self,
        *,
        app: Literal["word", "excel"],
        cell_range: str | None = None,
        sheet: str | None = None,
        max_chars: int = 4000,
        max_rows: int = 30,
        max_cols: int = 15,
    ) -> dict[str, Any]:
        """Read text from active Word doc/selection or cells from active Excel worksheet."""
        import comtypes

        comtypes.CoInitialize()
        try:
            if app == "word":
                w_app = self._get_active_word()
                if w_app is None:
                    raise LookupError("Microsoft Word has no open document right now.")
                doc = w_app.ActiveDocument
                self._assert_safe_doc(str(doc.Name or ""), str(doc.FullName or ""), "winword.exe")
                sel_text = ""
                with contextlib.suppress(Exception):
                    sel_text = str(w_app.Selection.Text or "").strip()
                full_text = str(doc.Content.Text or "").replace("\r\x07", "\n").replace("\r", "\n")
                clipped = full_text[:max_chars]
                return {
                    "app": "word",
                    "doc_name": sanitize_untrusted_text(str(doc.Name or "")),
                    "selection": sanitize_untrusted_text(sel_text[:500]),
                    "content": sanitize_untrusted_text(clipped),
                    "truncated": len(full_text) > max_chars,
                }

            e_app = self._get_active_excel()
            if e_app is None:
                raise LookupError("Microsoft Excel has no open workbook right now.")
            ws = self._resolve_worksheet(e_app, sheet)
            rng = ws.Range(cell_range.strip()) if cell_range else ws.UsedRange
            raw_val = rng.Value() if callable(getattr(rng, "Value", None)) else rng.Value
            rows_out: list[list[Any]] = []
            if isinstance(raw_val, tuple):
                for row in raw_val[:max_rows]:
                    if isinstance(row, tuple):
                        rows_out.append(
                            [
                                sanitize_untrusted_text(str(v)) if isinstance(v, str) else v
                                for v in row[:max_cols]
                            ]
                        )
                    else:
                        rows_out.append(
                            [sanitize_untrusted_text(str(row)) if isinstance(row, str) else row]
                        )
            elif raw_val is not None:
                rows_out.append(
                    [sanitize_untrusted_text(str(raw_val)) if isinstance(raw_val, str) else raw_val]
                )
            return {
                "app": "excel",
                "workbook_name": sanitize_untrusted_text(str(e_app.ActiveWorkbook.Name or "")),
                "sheet": sanitize_untrusted_text(str(ws.Name or "")),
                "range": cell_range or str(rng.Address(False, False)),
                "row_count": len(rows_out),
                "rows": rows_out,
            }
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def word_edit(
        self,
        *,
        mode: Literal["append_text", "replace_selection"],
        text: str,
    ) -> dict[str, Any]:
        """Insert or append text inside active Microsoft Word document."""
        import comtypes

        comtypes.CoInitialize()
        try:
            w_app = self._get_active_word()
            if w_app is None:
                raise LookupError("Microsoft Word has no open document right now.")
            doc = w_app.ActiveDocument
            self._assert_safe_doc(str(doc.Name or ""), str(doc.FullName or ""), "winword.exe")
            if mode == "append_text":
                doc.Content.InsertAfter(text)
            else:
                w_app.Selection.TypeText(text)
            return {
                "app": "word",
                "mode": mode,
                "doc_name": sanitize_untrusted_text(str(doc.Name or "")),
                "written_chars": len(text),
            }
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def excel_set_cell(
        self,
        *,
        cell: str,
        value: str | int | float,
        sheet: str | None = None,
    ) -> dict[str, Any]:
        """Write one cell value inside active Microsoft Excel worksheet."""
        import comtypes

        comtypes.CoInitialize()
        try:
            e_app = self._get_active_excel()
            if e_app is None:
                raise LookupError("Microsoft Excel has no open workbook right now.")
            ws = self._resolve_worksheet(e_app, sheet)
            ws.Range(cell.strip().upper()).Value = value
            return {
                "app": "excel",
                "sheet": sanitize_untrusted_text(str(ws.Name or "")),
                "cell": cell.strip().upper(),
                "value": value,
            }
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()

    def excel_write_range(
        self,
        *,
        start_cell: str,
        rows: list[list[str | int | float]],
        sheet: str | None = None,
    ) -> dict[str, Any]:
        """Write a bounded 2D grid starting at `start_cell` inside Excel."""
        import comtypes

        row0, col0 = _parse_cell_coords(start_cell)
        comtypes.CoInitialize()
        try:
            e_app = self._get_active_excel()
            if e_app is None:
                raise LookupError("Microsoft Excel has no open workbook right now.")
            ws = self._resolve_worksheet(e_app, sheet)
            written = 0
            for r_off, row_vals in enumerate(rows):
                for c_off, val in enumerate(row_vals):
                    ws.Cells(row0 + r_off, col0 + c_off).Value = val
                    written += 1
            return {
                "app": "excel",
                "sheet": sanitize_untrusted_text(str(ws.Name or "")),
                "start_cell": start_cell.strip().upper(),
                "rows_written": len(rows),
                "cells_written": written,
            }
        finally:
            with contextlib.suppress(Exception):
                comtypes.CoUninitialize()


class OfficeBridgeArgs(BaseModel):
    """Arguments accepted by office_bridge."""

    action: Literal[
        "status",
        "read",
        "append_text",
        "replace_selection",
        "set_cell",
        "write_range",
    ] = Field(default="status", description="Action across open Microsoft Word or Excel.")
    app: Literal["word", "excel"] | None = Field(
        default=None,
        description="Target application ('word' or 'excel'); required except for status.",
    )
    text: str | None = Field(
        default=None, max_length=4000, description="Text for Word append_text / replace_selection."
    )
    cell: str | None = Field(
        default=None, description="Cell address like 'B2' (for set_cell / write_range)."
    )
    cell_range: str | None = Field(
        default=None, description="Optional Excel range like 'A1:D15' when action='read'."
    )
    cell_value: str | int | float | None = Field(
        default=None, description="Value to write for action='set_cell'."
    )
    rows: list[list[str | int | float]] | None = Field(
        default=None, description="2D table of values (max 30x15) for action='write_range'."
    )
    sheet: str | None = Field(default=None, description="Optional Excel worksheet name.")
    max_chars: int = Field(default=4000, ge=200, le=12000, description="Max chars for Word read.")


class OfficeBridgeTool(BaseTool):
    """Inspects, reads, and edits open Microsoft Word documents and Excel sheets via COM."""

    name = "office_bridge"
    description = (
        "Inspect and read active Microsoft Word documents or Excel worksheets (`Tier 1 SAFE`), "
        "or insert text and update Excel cells/ranges (`Tier 2 CONFIRM`)."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = OfficeBridgeArgs
    untrusted_external_output = True

    def __init__(self, backend: OfficeBackend | None = None) -> None:
        self._backend = backend or WindowsOfficeBackend()

    def effective_risk_tier(self, args: OfficeBridgeArgs) -> RiskTier:
        return RiskTier.SAFE if args.action in {"status", "read"} else RiskTier.CONFIRM

    def validate_safety(self, args: OfficeBridgeArgs) -> str | None:
        if args.action == "status":
            return None
        if args.action == "read":
            if args.app is None:
                return "Specify app='word' or app='excel' for action='read'."
            if args.cell_range and not _RANGE_ADDR_RE.match(args.cell_range.strip()):
                return f"Invalid Excel cell_range '{args.cell_range}'."
            return None
        if args.action in {"append_text", "replace_selection"}:
            if args.app not in {None, "word"}:
                return f"Action '{args.action}' is only supported for app='word'."
            if not (args.text and args.text.strip()):
                return f"Provide non-empty 'text' for action='{args.action}'."
            return None
        if args.action == "set_cell":
            if args.app not in {None, "excel"}:
                return "Action 'set_cell' is only supported for app='excel'."
            if not (args.cell and _CELL_ADDR_RE.match(args.cell.strip())):
                return "Provide a valid Excel cell like 'A1' or 'C12'."
            if args.cell_value is None:
                return "Provide 'cell_value' for action='set_cell'."
            if _has_dangerous_excel_formula(args.cell_value):
                return "Blocked dangerous external/DDE formula expression in Excel cell."
            return None
        # write_range
        if args.app not in {None, "excel"}:
            return "Action 'write_range' is only supported for app='excel'."
        if not (args.cell and _CELL_ADDR_RE.match(args.cell.strip())):
            return "Provide a valid starting cell in 'cell' (e.g. 'A1') for 'write_range'."
        if not args.rows or len(args.rows) > 30 or any(len(r) > 15 for r in args.rows):
            return "Provide between 1 and 30 rows with at most 15 columns for 'write_range'."
        for row in args.rows:
            for item in row:
                if _has_dangerous_excel_formula(item):
                    return "Blocked dangerous external/DDE formula expression in Excel range."
        return None

    async def execute(self, args: OfficeBridgeArgs) -> ToolResult:
        try:
            if args.action == "status":
                st = await asyncio.to_thread(self._backend.get_status)
                return ToolResult(success=True, data=st.to_dict())
            if args.action == "read":
                if args.app is None:
                    raise ValueError("Missing 'app' for Office read action.")
                data = await asyncio.to_thread(
                    self._backend.read_content,
                    app=args.app,
                    cell_range=args.cell_range,
                    sheet=args.sheet,
                    max_chars=args.max_chars,
                )
                return ToolResult(success=True, data=data)
            if args.action in {"append_text", "replace_selection"}:
                if args.text is None:
                    raise ValueError(f"Missing 'text' for Office '{args.action}' action.")
                data = await asyncio.to_thread(
                    self._backend.word_edit,
                    mode=args.action,
                    text=args.text,
                )
                return ToolResult(success=True, data=data)
            if args.action == "set_cell":
                if args.cell is None or args.cell_value is None:
                    raise ValueError("Missing 'cell' or 'cell_value' for Office set_cell action.")
                data = await asyncio.to_thread(
                    self._backend.excel_set_cell,
                    cell=args.cell,
                    value=args.cell_value,
                    sheet=args.sheet,
                )
                return ToolResult(success=True, data=data)
            if args.cell is None or args.rows is None:
                raise ValueError("Missing 'cell' or 'rows' for Office write_range action.")
            data = await asyncio.to_thread(
                self._backend.excel_write_range,
                start_cell=args.cell,
                rows=args.rows,
                sheet=args.sheet,
            )
            return ToolResult(success=True, data=data)
        except Exception as exc:
            return ToolResult(success=False, error=f"Office COM bridge failed: {exc}")
