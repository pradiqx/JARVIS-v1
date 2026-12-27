"""Lightweight pure-Win32 System Tray and Global Hotkey package (zero Qt)."""

from jarvis.tray.win32_tray import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    Win32TrayDaemon,
    parse_hotkey,
)

__all__ = [
    "MOD_ALT",
    "MOD_CONTROL",
    "MOD_NOREPEAT",
    "MOD_SHIFT",
    "MOD_WIN",
    "Win32TrayDaemon",
    "parse_hotkey",
]
