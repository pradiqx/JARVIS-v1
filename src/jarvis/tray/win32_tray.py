"""Pure-Win32 System Tray icon & global Ctrl+Shift+J hotkey daemon (zero Qt dependency)."""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes
import os
import threading
from collections.abc import Callable
from pathlib import Path

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.tray.win32")

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_WM_DESTROY = 0x0002
_WM_CLOSE = 0x0010
_WM_COMMAND = 0x0111
_WM_HOTKEY = 0x0312
_WM_USER = 0x0400
_WM_TRAYICON = _WM_USER + 20
_WM_LBUTTONDBLCLK = 0x0203
_WM_RBUTTONUP = 0x0205
_WM_LBUTTONUP = 0x0202

_NIM_ADD = 0x00000000
_NIM_DELETE = 0x00000002
_NIF_MESSAGE = 0x00000001
_NIF_ICON = 0x00000002
_NIF_TIP = 0x00000004

_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_TPM_LEFTALIGN = 0x0000
_TPM_RIGHTBUTTON = 0x0002
_MF_STRING = 0x0000
_MF_SEPARATOR = 0x0800

_CMD_OPEN = 1001
_CMD_WAKE_SLEEP = 1002
_CMD_MUTE = 1003
_CMD_VISION = 1004
_CMD_QUIT = 1005
_CMD_OPEN_BROWSER = 1006
_CMD_COPY_URL = 1007
_HOTKEY_ID = 0x4A41

_KEY_VK: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "return": 0x0D,
    "enter": 0x0D,
    "escape": 0x1B,
    "esc": 0x1B,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c): c for c in range(ord("0"), ord("9") + 1)},
}


def parse_hotkey(spec: str) -> tuple[int, int]:
    """Parse hotkey string like 'Ctrl+Shift+J' into Win32 (modifiers, virtual_key)."""
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        raise ValueError("Hotkey string cannot be empty.")
    mods = MOD_NOREPEAT
    vk: int | None = None
    for part in parts:
        if part in {"ctrl", "control"}:
            mods |= MOD_CONTROL
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part == "alt":
            mods |= MOD_ALT
        elif part in {"win", "meta", "super"}:
            mods |= MOD_WIN
        else:
            key = part.upper() if len(part) == 1 else part
            vk = _KEY_VK.get(key)
            if vk is None:
                raise ValueError(f"Unsupported hotkey key '{part}'.")
    if vk is None:
        raise ValueError(f"Hotkey '{spec}' missing non-modifier key.")
    return (mods, vk)


class Win32TrayDaemon:
    """Runs lightweight stdlib ctypes Tray Icon & RegisterHotKey message loop on Windows."""

    def __init__(
        self,
        *,
        icon_path: Path,
        hotkey: str = "Ctrl+Shift+J",
        on_open_panel: Callable[[], None] | None = None,
        on_open_browser: Callable[[], None] | None = None,
        on_copy_url: Callable[[], None] | None = None,
        on_toggle_sleep: Callable[[], None] | None = None,
        on_toggle_mute: Callable[[], None] | None = None,
        on_toggle_vision: Callable[[], None] | None = None,
        on_quit: Callable[[], None] | None = None,
    ) -> None:
        self._icon_path = icon_path
        self._hotkey = hotkey
        self._on_open_panel = on_open_panel
        self._on_open_browser = on_open_browser
        self._on_copy_url = on_copy_url
        self._on_toggle_sleep = on_toggle_sleep
        self._on_toggle_mute = on_toggle_mute
        self._on_toggle_vision = on_toggle_vision
        self._on_quit = on_quit

        self._thread: threading.Thread | None = None
        self._hwnd: int = 0
        self._running = False
        self._ready = threading.Event()
        self._hotkey_registered = False

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def hotkey(self) -> str:
        return self._hotkey

    def trigger_action(self, command: str) -> None:
        """Invoke tray action cleanly on daemon callbacks."""
        mapping: dict[str, Callable[[], None] | None] = {
            "open": self._on_open_panel,
            "open_browser": self._on_open_browser,
            "copy_url": self._on_copy_url,
            "sleep": self._on_toggle_sleep,
            "mute": self._on_toggle_mute,
            "vision": self._on_toggle_vision,
            "quit": self._on_quit,
        }
        cb = mapping.get(command)
        if cb is not None:
            with contextlib.suppress(Exception):
                cb()

    def start(self) -> None:
        """Start hidden Win32 tray window & global hotkey thread on Windows."""
        if os.name != "nt" or self._running:
            return
        self._running = True
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_pump, name="jarvis-win32-tray", daemon=True
        )
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        """Cleanly remove tray icon, unregister hotkey, and close message window."""
        self._running = False
        if os.name == "nt" and self._hwnd:
            with contextlib.suppress(Exception):
                ctypes.windll.user32.PostMessageW(self._hwnd, _WM_CLOSE, 0, 0)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = 0

    def _run_pump(self) -> None:
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32

        lresult = ctypes.c_ssize_t
        wndproc_type = ctypes.WINFUNCTYPE(
            lresult,
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
        )

        class _WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.UINT),
                ("style", ctypes.wintypes.UINT),
                ("lpfnWndProc", wndproc_type),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.wintypes.HINSTANCE),
                ("hIcon", ctypes.wintypes.HICON),
                ("hCursor", ctypes.wintypes.HANDLE),
                ("hbrBackground", ctypes.wintypes.HBRUSH),
                ("lpszMenuName", ctypes.wintypes.LPCWSTR),
                ("lpszClassName", ctypes.wintypes.LPCWSTR),
                ("hIconSm", ctypes.wintypes.HICON),
            ]

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", ctypes.c_uint32),
                ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class _NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.wintypes.DWORD),
                ("hWnd", ctypes.wintypes.HWND),
                ("uID", ctypes.wintypes.UINT),
                ("uFlags", ctypes.wintypes.UINT),
                ("uCallbackMessage", ctypes.wintypes.UINT),
                ("hIcon", ctypes.wintypes.HICON),
                ("szTip", ctypes.wintypes.WCHAR * 128),
                ("dwState", ctypes.wintypes.DWORD),
                ("dwStateMask", ctypes.wintypes.DWORD),
                ("szInfo", ctypes.wintypes.WCHAR * 256),
                ("uVersion", ctypes.wintypes.UINT),
                ("szInfoTitle", ctypes.wintypes.WCHAR * 64),
                ("dwInfoFlags", ctypes.wintypes.DWORD),
                ("guidItem", _GUID),
                ("hBalloonIcon", ctypes.wintypes.HICON),
            ]

        user32.DefWindowProcW.restype = lresult
        user32.DefWindowProcW.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
        ]

        def _show_menu(hwnd: int) -> None:
            menu = user32.CreatePopupMenu()
            if not menu:
                return
            try:
                user32.AppendMenuW(
                    menu, _MF_STRING, _CMD_OPEN, f"Open Control Studio ({self._hotkey})"
                )
                user32.AppendMenuW(menu, _MF_STRING, _CMD_OPEN_BROWSER, "Open in Browser Tab")
                user32.AppendMenuW(menu, _MF_STRING, _CMD_COPY_URL, "Copy Dashboard Login URL")
                user32.AppendMenuW(menu, _MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, _MF_STRING, _CMD_WAKE_SLEEP, "Wake / Sleep")
                user32.AppendMenuW(menu, _MF_STRING, _CMD_MUTE, "Toggle Mute Mic")
                user32.AppendMenuW(menu, _MF_STRING, _CMD_VISION, "Toggle Screen Vision")
                user32.AppendMenuW(menu, _MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, _MF_STRING, _CMD_QUIT, "Quit JARVIS")

                pt = ctypes.wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                user32.TrackPopupMenu(
                    menu, _TPM_LEFTALIGN | _TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None
                )
                user32.PostMessageW(hwnd, 0, 0, 0)
            finally:
                user32.DestroyMenu(menu)

        def _wnd_proc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == _WM_TRAYICON:
                ev = lparam & 0xFFFF
                if ev in {_WM_LBUTTONDBLCLK, _WM_LBUTTONUP}:
                    self.trigger_action("open")
                elif ev == _WM_RBUTTONUP:
                    _show_menu(hwnd)
                return 0
            if msg == _WM_HOTKEY and wparam == _HOTKEY_ID:
                self.trigger_action("open")
                return 0
            if msg == _WM_COMMAND:
                cmd = wparam & 0xFFFF
                if cmd == _CMD_OPEN:
                    self.trigger_action("open")
                elif cmd == _CMD_OPEN_BROWSER:
                    self.trigger_action("open_browser")
                elif cmd == _CMD_COPY_URL:
                    self.trigger_action("copy_url")
                elif cmd == _CMD_WAKE_SLEEP:
                    self.trigger_action("sleep")
                elif cmd == _CMD_MUTE:
                    self.trigger_action("mute")
                elif cmd == _CMD_VISION:
                    self.trigger_action("vision")
                elif cmd == _CMD_QUIT:
                    self.trigger_action("quit")
                return 0
            if msg == _WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == _WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        wnd_proc_cb = wndproc_type(_wnd_proc)
        h_inst = kernel32.GetModuleHandleW(None)
        cls_name = f"JarvisTray_{id(self)}"

        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = wnd_proc_cb
        wc.hInstance = h_inst
        wc.lpszClassName = cls_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        hwnd = user32.CreateWindowExW(
            0, cls_name, "JARVIS Tray", 0, 0, 0, 0, 0, None, None, h_inst, None
        )
        self._hwnd = int(hwnd or 0)
        if not self._hwnd:
            self._ready.set()
            return

        h_icon = 0
        if self._icon_path.exists():
            h_icon = int(
                user32.LoadImageW(
                    None,
                    str(self._icon_path),
                    _IMAGE_ICON,
                    32,
                    32,
                    _LR_LOADFROMFILE,
                )
                or 0
            )
        if not h_icon:
            h_icon = int(user32.LoadIconW(None, ctypes.cast(32512, ctypes.wintypes.LPCWSTR)) or 0)

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = _NIF_MESSAGE | _NIF_ICON | _NIF_TIP
        nid.uCallbackMessage = _WM_TRAYICON
        nid.hIcon = h_icon
        nid.szTip = f"JARVIS Studio ({self._hotkey})"[:127]
        shell32.Shell_NotifyIconW(_NIM_ADD, ctypes.byref(nid))

        with contextlib.suppress(ValueError):
            mods, vk = parse_hotkey(self._hotkey)
            self._hotkey_registered = bool(user32.RegisterHotKey(self._hwnd, _HOTKEY_ID, mods, vk))

        self._ready.set()
        msg_struct = ctypes.wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg_struct))
            user32.DispatchMessageW(ctypes.byref(msg_struct))

        if self._hotkey_registered:
            with contextlib.suppress(Exception):
                user32.UnregisterHotKey(self._hwnd, _HOTKEY_ID)
            self._hotkey_registered = False
        with contextlib.suppress(Exception):
            shell32.Shell_NotifyIconW(_NIM_DELETE, ctypes.byref(nid))
        with contextlib.suppress(Exception):
            user32.UnregisterClassW(cls_name, h_inst)
        self._running = False


__all__ = [
    "MOD_ALT",
    "MOD_CONTROL",
    "MOD_NOREPEAT",
    "MOD_SHIFT",
    "MOD_WIN",
    "Win32TrayDaemon",
    "parse_hotkey",
]
