"""Tier-2 gated Windows UI automation tools (Win32 ctypes SendInput, no unsigned DLLs)."""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, EmptyArgs, ToolResult

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1

_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_WHEEL_DELTA = 120

_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004
_VK_RETURN = 0x0D

_KEY_SYNONYMS: dict[str, str] = {
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "lalt": "alt",
    "ralt": "alt",
    "lshift": "shift",
    "rshift": "shift",
    "windows": "win",
    "lwin": "win",
    "super": "win",
    "return": "enter",
    "escape": "esc",
    "delete": "del",
    "pgup": "pageup",
    "pgdn": "pagedown",
}

_VK_MAP: dict[str, int] = {
    "ctrl": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{chr(c): ord(chr(c).upper()) for c in range(ord("a"), ord("z") + 1)},
    **{str(d): ord(str(d)) for d in range(10)},
}

_BLOCKED_HOTKEYS: tuple[frozenset[str], ...] = (
    frozenset({"ctrl", "alt", "del"}),
    frozenset({"win", "r"}),
    frozenset({"win", "x"}),
    frozenset({"win", "l"}),
    frozenset({"ctrl", "shift", "esc"}),
)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


@dataclass(frozen=True)
class UIInfo:
    """Primary screen resolution and current mouse cursor coordinates."""

    screen_width: int
    screen_height: int
    cursor_x: int
    cursor_y: int


class UIAutomationBackend(Protocol):
    """Injectable mouse/keyboard automation backend."""

    def get_ui_info(self) -> UIInfo:
        """Return screen width, height, and current cursor (x, y)."""

    def mouse_click(
        self,
        *,
        x: int,
        y: int,
        button: Literal["left", "right", "middle"],
        clicks: int,
    ) -> None:
        """Move cursor to (x, y) and click."""

    def type_text(self, text: str, *, press_enter: bool) -> None:
        """Type Unicode text using simulated keystrokes."""

    def press_hotkey(self, keys: list[str]) -> None:
        """Press and release a key or modifier combination."""

    def scroll_screen(self, *, clicks: int, x: int | None, y: int | None) -> None:
        """Scroll vertical mouse wheel (`clicks` > 0 up, < 0 down)."""


class WindowsUIAutomationBackend:
    """Native Win32 SendInput implementation supporting Unicode typing and DPI coordinates."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32
        self._user32.SendInput.argtypes = [
            ctypes.wintypes.UINT,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        ]
        self._user32.SendInput.restype = ctypes.wintypes.UINT

    def _send_inputs(self, items: list[_INPUT]) -> None:
        if not items:
            return
        arr = (_INPUT * len(items))(*items)
        sent = self._user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))
        if sent != len(items):
            raise OSError(f"Win32 SendInput injected {sent}/{len(items)} events.")

    def get_ui_info(self) -> UIInfo:
        """Query primary screen size and cursor position via user32."""
        width = int(self._user32.GetSystemMetrics(0))
        height = int(self._user32.GetSystemMetrics(1))
        pt = ctypes.wintypes.POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        return UIInfo(
            screen_width=width,
            screen_height=height,
            cursor_x=int(pt.x),
            cursor_y=int(pt.y),
        )

    def mouse_click(
        self,
        *,
        x: int,
        y: int,
        button: Literal["left", "right", "middle"],
        clicks: int,
    ) -> None:
        """Move to (x, y) and inject left/right/middle click(s)."""
        self._user32.SetCursorPos(int(x), int(y))
        down_up = {
            "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
            "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
            "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
        }[button]

        events: list[_INPUT] = []
        for _ in range(clicks):
            for flag in down_up:
                events.append(
                    _INPUT(
                        type=_INPUT_MOUSE,
                        union=_INPUT_UNION(mi=_MOUSEINPUT(dwFlags=flag)),
                    )
                )
        self._send_inputs(events)

    def type_text(self, text: str, *, press_enter: bool) -> None:
        """Inject UTF-16LE KEYEVENTF_UNICODE events (handles English & Tamil script)."""
        events: list[_INPUT] = []
        normalized = text.replace("\r\n", "\n")
        for ch in normalized:
            if ch == "\n":
                for flags in (0, _KEYEVENTF_KEYUP):
                    events.append(
                        _INPUT(
                            type=_INPUT_KEYBOARD,
                            union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=_VK_RETURN, dwFlags=flags)),
                        )
                    )
                continue
            utf16_bytes = ch.encode("utf-16-le")
            for idx in range(0, len(utf16_bytes), 2):
                code_unit = int.from_bytes(utf16_bytes[idx : idx + 2], "little")
                for flags in (_KEYEVENTF_UNICODE, _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP):
                    events.append(
                        _INPUT(
                            type=_INPUT_KEYBOARD,
                            union=_INPUT_UNION(
                                ki=_KEYBDINPUT(wVk=0, wScan=code_unit, dwFlags=flags)
                            ),
                        )
                    )

        if press_enter:
            for flags in (0, _KEYEVENTF_KEYUP):
                events.append(
                    _INPUT(
                        type=_INPUT_KEYBOARD,
                        union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=_VK_RETURN, dwFlags=flags)),
                    )
                )
        self._send_inputs(events)

    def press_hotkey(self, keys: list[str]) -> None:
        """Press keys down in order and release in reverse order."""
        vks = [_VK_MAP[_normalize_key(k)] for k in keys]
        events: list[_INPUT] = []
        for vk in vks:
            events.append(
                _INPUT(type=_INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=0)))
            )
        for vk in reversed(vks):
            events.append(
                _INPUT(
                    type=_INPUT_KEYBOARD,
                    union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=_KEYEVENTF_KEYUP)),
                )
            )
        self._send_inputs(events)

    def scroll_screen(self, *, clicks: int, x: int | None, y: int | None) -> None:
        """Move cursor if coordinates supplied and send vertical MOUSEEVENTF_WHEEL."""
        if x is not None and y is not None:
            self._user32.SetCursorPos(int(x), int(y))
        delta = ctypes.wintypes.DWORD((int(clicks) * _WHEEL_DELTA) & 0xFFFFFFFF)
        self._send_inputs(
            [
                _INPUT(
                    type=_INPUT_MOUSE,
                    union=_INPUT_UNION(mi=_MOUSEINPUT(mouseData=delta, dwFlags=_MOUSEEVENTF_WHEEL)),
                )
            ]
        )


def _normalize_key(raw: str) -> str:
    cleaned = raw.strip().lower()
    return _KEY_SYNONYMS.get(cleaned, cleaned)


def _validate_coordinates(x: int, y: int, info: UIInfo) -> str | None:
    if not (0 <= x < info.screen_width and 0 <= y < info.screen_height):
        return (
            f"Coordinates ({x}, {y}) are outside screen bounds "
            f"(0..{info.screen_width - 1}, 0..{info.screen_height - 1})."
        )
    return None


class GetUIInfoTool(BaseTool):
    """Returns screen dimensions and current mouse cursor coordinates."""

    name = "get_ui_info"
    description = "Get primary Windows screen resolution and current mouse cursor coordinates."
    risk_tier = RiskTier.SAFE
    args_schema = EmptyArgs

    def __init__(self, backend: UIAutomationBackend | None = None) -> None:
        self._backend = backend or WindowsUIAutomationBackend()

    async def execute(self, _args: EmptyArgs) -> ToolResult:
        info = await asyncio.to_thread(self._backend.get_ui_info)
        return ToolResult(
            success=True,
            data={
                "screen_width": info.screen_width,
                "screen_height": info.screen_height,
                "cursor_x": info.cursor_x,
                "cursor_y": info.cursor_y,
            },
        )


class MouseClickArgs(BaseModel):
    """Arguments accepted by mouse_click."""

    x: int = Field(ge=0, description="Horizontal screen pixel coordinate.")
    y: int = Field(ge=0, description="Vertical screen pixel coordinate.")
    button: Literal["left", "right", "middle"] = Field(default="left", description="Mouse button.")
    clicks: int = Field(default=1, ge=1, le=2, description="1 for single click, 2 for double.")


class MouseClickTool(BaseTool):
    """Clicks at (x, y) on screen after Tier-2 confirmation."""

    name = "mouse_click"
    description = (
        "Move the mouse cursor to (x, y) and click. Always requires explicit user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = MouseClickArgs

    def __init__(self, backend: UIAutomationBackend | None = None) -> None:
        self._backend = backend or WindowsUIAutomationBackend()

    async def execute(self, args: MouseClickArgs) -> ToolResult:
        info = await asyncio.to_thread(self._backend.get_ui_info)
        err = _validate_coordinates(args.x, args.y, info)
        if err is not None:
            return ToolResult(success=False, error=err)
        await asyncio.to_thread(
            self._backend.mouse_click,
            x=args.x,
            y=args.y,
            button=args.button,
            clicks=args.clicks,
        )
        return ToolResult(
            success=True,
            data={"x": args.x, "y": args.y, "button": args.button, "clicks": args.clicks},
        )


class TypeTextArgs(BaseModel):
    """Arguments accepted by type_text."""

    text: str = Field(min_length=1, max_length=1000, description="Text to type into active window.")
    press_enter: bool = Field(default=False, description="Press Enter after typing.")


class TypeTextTool(BaseTool):
    """Types Unicode text into the currently focused window after Tier-2 confirmation."""

    name = "type_text"
    description = (
        "Type text (English, Tamil, or symbols) into the focused Windows window. "
        "Requires user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = TypeTextArgs

    def __init__(self, backend: UIAutomationBackend | None = None) -> None:
        self._backend = backend or WindowsUIAutomationBackend()

    def summarize_call(self, args: TypeTextArgs) -> str:
        preview = args.text if len(args.text) <= 40 else f"{args.text[:37]}..."
        return f"Type text {preview!r} (press_enter={args.press_enter})"

    async def execute(self, args: TypeTextArgs) -> ToolResult:
        await asyncio.to_thread(
            self._backend.type_text,
            args.text,
            press_enter=args.press_enter,
        )
        return ToolResult(
            success=True,
            data={"typed_chars": len(args.text), "press_enter": args.press_enter},
        )


class PressHotkeyArgs(BaseModel):
    """Arguments accepted by press_hotkey."""

    keys: list[str] = Field(
        min_length=1,
        max_length=4,
        description="Key sequence/chord, e.g. ['ctrl', 'c'], ['alt', 'tab'], or ['enter'].",
    )


class PressHotkeyTool(BaseTool):
    """Presses a keyboard key or shortcut chord after Tier-2 confirmation."""

    name = "press_hotkey"
    description = (
        "Press a keyboard key or shortcut chord (e.g. ctrl+c, alt+tab). "
        "Requires confirmation and blocks dangerous OS shortcuts."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = PressHotkeyArgs

    def __init__(self, backend: UIAutomationBackend | None = None) -> None:
        self._backend = backend or WindowsUIAutomationBackend()

    def validate_safety(self, args: PressHotkeyArgs) -> str | None:
        normalized = [_normalize_key(k) for k in args.keys if k.strip()]
        if not normalized:
            return "Hotkey list cannot be empty."
        unknown = [k for k in normalized if k not in _VK_MAP]
        if unknown:
            return f"Unsupported key name(s): {', '.join(unknown)}."
        key_set = frozenset(normalized)
        for blocked in _BLOCKED_HOTKEYS:
            if blocked.issubset(key_set):
                combo = "+".join(normalized)
                return f"Hotkey combination '{combo}' is blocked by security policy."
        return None

    async def execute(self, args: PressHotkeyArgs) -> ToolResult:
        normalized = [_normalize_key(k) for k in args.keys if k.strip()]
        await asyncio.to_thread(self._backend.press_hotkey, normalized)
        return ToolResult(success=True, data={"keys": normalized})


class ScrollScreenArgs(BaseModel):
    """Arguments accepted by scroll_screen."""

    clicks: int = Field(
        ge=-20,
        le=20,
        description="Vertical wheel ticks (positive scrolls up, negative scrolls down).",
    )
    x: int | None = Field(default=None, ge=0, description="Optional X pixel before scrolling.")
    y: int | None = Field(default=None, ge=0, description="Optional Y pixel before scrolling.")


class ScrollScreenTool(BaseTool):
    """Scrolls vertically at current or specified coordinates after Tier-2 confirmation."""

    name = "scroll_screen"
    description = (
        "Scroll the mouse wheel up (positive) or down (negative) on screen. "
        "Requires user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = ScrollScreenArgs

    def __init__(self, backend: UIAutomationBackend | None = None) -> None:
        self._backend = backend or WindowsUIAutomationBackend()

    async def execute(self, args: ScrollScreenArgs) -> ToolResult:
        if args.clicks == 0:
            return ToolResult(success=False, error="'clicks' must be non-zero.")
        if (args.x is None) != (args.y is None):
            return ToolResult(success=False, error="Provide both 'x' and 'y', or neither.")
        if args.x is not None and args.y is not None:
            info = await asyncio.to_thread(self._backend.get_ui_info)
            err = _validate_coordinates(args.x, args.y, info)
            if err is not None:
                return ToolResult(success=False, error=err)
        await asyncio.to_thread(self._backend.scroll_screen, clicks=args.clicks, x=args.x, y=args.y)
        return ToolResult(success=True, data={"clicks": args.clicks, "x": args.x, "y": args.y})
