"""Unit tests for native desktop global hotkey parsing and Win32 message filter."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import inspect
import os
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from jarvis.native_app import app as native_app_mod
from jarvis.native_app.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    WM_HOTKEY,
    GlobalHotkeyFilter,
    parse_hotkey,
)


def test_parse_hotkey_valid_and_invalid_combinations() -> None:
    mods, vk = parse_hotkey("Ctrl+Shift+J")
    assert mods == (MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT)
    assert vk == ord("J")

    mods2, vk2 = parse_hotkey("Alt+F4")
    assert mods2 == (MOD_ALT | MOD_NOREPEAT)
    assert vk2 == 0x73

    mods3, vk3 = parse_hotkey("Win+Space")
    assert mods3 == (MOD_WIN | MOD_NOREPEAT)
    assert vk3 == 0x20

    for bad in ("", "J", "Ctrl+Shift", "Ctrl+A+B", "Ctrl+UnknownKey"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_global_hotkey_filter_register_dispatch_and_unregister(monkeypatch: Any) -> None:
    calls: list[tuple[Any, ...]] = []
    triggered: list[int] = []

    class _FakeUser32:
        def __init__(self, succeed: bool = True) -> None:
            self.succeed = succeed

        def RegisterHotKey(self, hwnd: Any, hotkey_id: int, modifiers: int, vk: int) -> int:
            calls.append(("register", hwnd, hotkey_id, modifiers, vk))
            return 1 if self.succeed else 0

        def UnregisterHotKey(self, hwnd: Any, hotkey_id: int) -> int:
            calls.append(("unregister", hwnd, hotkey_id))
            return 1

    class _FakeWindll:
        def __init__(self, user32: Any) -> None:
            self.user32 = user32

    monkeypatch.setattr("jarvis.native_app.hotkeys.sys.platform", "win32")
    monkeypatch.setattr(ctypes, "windll", _FakeWindll(_FakeUser32(True)), raising=False)

    app = native_app_mod.ensure_qt_application(["--offscreen"])
    filt = GlobalHotkeyFilter("Ctrl+Shift+J", lambda: triggered.append(1), hotkey_id=0x4A57)

    try:
        assert filt.register(app) is True
        assert filt.registered is True
        assert calls[0] == (
            "register",
            None,
            0x4A57,
            MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
            ord("J"),
        )

        # Non-matching event type passes through safely
        assert filt.nativeEventFilter(b"other_event", 0) == (False, 0)

        # Simulated WM_HOTKEY message triggers callback
        msg = ctypes.wintypes.MSG()
        msg.message = WM_HOTKEY
        msg.wParam = 0x4A57
        handled, code = filt.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))
        assert handled is True
        assert code == 0
        assert triggered == [1]

        # Non-matching wParam is ignored
        msg.wParam = 0x9999
        assert filt.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg)) == (False, 0)
        assert triggered == [1]
    finally:
        filt.unregister()

    assert filt.registered is False
    assert ("unregister", None, 0x4A57) in calls


def test_global_hotkey_filter_handles_registration_failure_and_app_wiring(
    monkeypatch: Any,
) -> None:
    class _FailingUser32:
        def RegisterHotKey(self, *_args: Any) -> int:
            return 0

        def UnregisterHotKey(self, *_args: Any) -> int:
            return 1

    class _FakeWindll:
        user32 = _FailingUser32()

    monkeypatch.setattr("jarvis.native_app.hotkeys.sys.platform", "win32")
    monkeypatch.setattr(ctypes, "windll", _FakeWindll(), raising=False)

    app = native_app_mod.ensure_qt_application(["--offscreen"])
    filt = GlobalHotkeyFilter("Ctrl+Alt+J", lambda: None)
    assert filt.register(app) is False
    assert filt.registered is False

    # Verify JarvisNativeApp uses the current register(app) signature with no bogus hwnd kwarg
    src = inspect.getsource(native_app_mod.JarvisNativeApp.run)
    assert "hotkey_filter.register(app)" in src
    assert "hwnd=hwnd" not in src
