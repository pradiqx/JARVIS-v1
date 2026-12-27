"""Unit tests for pure-Win32 ctypes Tray icon & global hotkey daemon."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.tray import (
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    Win32TrayDaemon,
    parse_hotkey,
)


def test_parse_hotkey_ctrl_shift_j_and_validation() -> None:
    mods, vk = parse_hotkey("Ctrl+Shift+J")
    assert mods == (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
    assert vk == ord("J")

    with pytest.raises(ValueError):
        parse_hotkey("")
    with pytest.raises(ValueError):
        parse_hotkey("Ctrl+Shift")
    with pytest.raises(ValueError):
        parse_hotkey("Ctrl+UnknownKey99")


def test_win32_tray_daemon_callbacks_dispatch_cleanly(tmp_path: Path) -> None:
    hits: list[str] = []
    daemon = Win32TrayDaemon(
        icon_path=tmp_path / "missing.ico",
        hotkey="Ctrl+Shift+J",
        on_open_panel=lambda: hits.append("open"),
        on_open_browser=lambda: hits.append("open_browser"),
        on_copy_url=lambda: hits.append("copy_url"),
        on_toggle_sleep=lambda: hits.append("sleep"),
        on_toggle_mute=lambda: hits.append("mute"),
        on_toggle_vision=lambda: hits.append("vision"),
        on_quit=lambda: hits.append("quit"),
    )
    for act in ("open", "open_browser", "copy_url", "sleep", "mute", "vision", "quit"):
        daemon.trigger_action(act)
    assert hits == ["open", "open_browser", "copy_url", "sleep", "mute", "vision", "quit"]
