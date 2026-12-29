"""Global Windows RegisterHotKey integration for toggling the JARVIS Native Studio window."""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes
import sys
from collections.abc import Callable

from PySide6 import QtCore

from jarvis.config.logging_setup import get_logger

logger = get_logger("jarvis.native_app.hotkeys")

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MODIFIER_MAP: dict[str, int] = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "alt": MOD_ALT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "super": MOD_WIN,
}

_SPECIAL_VK_MAP: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


def parse_hotkey(hotkey: str) -> tuple[int, int]:
    """Parse a shortcut like 'Ctrl+Shift+J' into Win32 (modifiers, virtual_key)."""
    parts = [tok.strip() for tok in hotkey.split("+") if tok.strip()]
    if not parts:
        raise ValueError("Hotkey string cannot be empty.")

    modifiers = 0
    vk: int | None = None

    for raw_token in parts:
        lower = raw_token.lower()
        if lower in _MODIFIER_MAP:
            modifiers |= _MODIFIER_MAP[lower]
            continue

        if vk is not None:
            raise ValueError(f"Hotkey '{hotkey}' specifies multiple non-modifier keys.")

        if lower in _SPECIAL_VK_MAP:
            vk = _SPECIAL_VK_MAP[lower]
        elif len(raw_token) == 1 and raw_token.isalnum():
            vk = ord(raw_token.upper())
        else:
            raise ValueError(f"Unsupported key '{raw_token}' in hotkey '{hotkey}'.")

    if vk is None:
        raise ValueError(f"Hotkey '{hotkey}' does not contain a trigger key.")
    if modifiers == 0:
        raise ValueError(f"Global hotkey '{hotkey}' must include at least one modifier.")

    return (modifiers | MOD_NOREPEAT, vk)


class GlobalHotkeyFilter(QtCore.QAbstractNativeEventFilter):
    """Native Qt event filter dispatching Win32 WM_HOTKEY events cleanly."""

    def __init__(
        self,
        hotkey: str,
        on_triggered: Callable[[], None],
        *,
        hotkey_id: int = 0x4A57,
    ) -> None:
        super().__init__()
        self._hotkey = hotkey
        self._on_triggered = on_triggered
        self._hotkey_id = hotkey_id
        self._registered = False
        self._installed_app: QtCore.QCoreApplication | None = None
        self._modifiers, self._vk = parse_hotkey(hotkey)

    @property
    def registered(self) -> bool:
        """Return True when the OS global hotkey is actively registered."""
        return self._registered

    def register(self, app: QtCore.QCoreApplication) -> bool:
        """Register the Win32 hotkey and attach the native event filter."""
        if sys.platform != "win32":
            return False
        user32 = ctypes.windll.user32
        ok = bool(user32.RegisterHotKey(None, self._hotkey_id, self._modifiers, self._vk))
        if not ok:
            logger.warning("native_hotkey_register_failed", hotkey=self._hotkey)
            return False
        app.installNativeEventFilter(self)
        self._installed_app = app
        self._registered = True
        logger.info("native_hotkey_registered", hotkey=self._hotkey)
        return True

    def unregister(self) -> None:
        """Remove native event filter and release the Win32 hotkey registration."""
        if self._installed_app is not None:
            with contextlib.suppress(Exception):
                self._installed_app.removeNativeEventFilter(self)
            self._installed_app = None
        if self._registered and sys.platform == "win32":
            with contextlib.suppress(Exception):
                ctypes.windll.user32.UnregisterHotKey(None, self._hotkey_id)
            self._registered = False

    def nativeEventFilter(self, event_type: object, message: object) -> tuple[bool, int]:
        """Handle Windows WM_HOTKEY messages on the Qt main loop."""
        try:
            et = bytes(event_type) if not isinstance(event_type, bytes) else event_type
        except Exception:
            return (False, 0)
        if b"windows_generic_MSG" not in et or message is None:
            return (False, 0)
        try:
            msg = ctypes.wintypes.MSG.from_address(int(message))  # type: ignore[arg-type]
        except Exception:
            return (False, 0)
        if msg.message == WM_HOTKEY and int(msg.wParam) == self._hotkey_id:
            self._on_triggered()
            return (True, 0)
        return (False, 0)
