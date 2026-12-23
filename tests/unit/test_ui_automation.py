"""Unit tests for Tier-2 gated Windows UI automation tools."""

from __future__ import annotations

from typing import Literal

from jarvis.security import RiskTier
from jarvis.tools.base import EmptyArgs
from jarvis.tools.builtin.ui_automation import (
    GetUIInfoTool,
    MouseClickArgs,
    MouseClickTool,
    PressHotkeyArgs,
    PressHotkeyTool,
    ScrollScreenArgs,
    ScrollScreenTool,
    TypeTextArgs,
    TypeTextTool,
    UIInfo,
)


class _FakeUIBackend:
    def __init__(self) -> None:
        self.info = UIInfo(screen_width=1920, screen_height=1080, cursor_x=400, cursor_y=300)
        self.clicks: list[tuple[int, int, str, int]] = []
        self.typed: list[tuple[str, bool]] = []
        self.hotkeys: list[list[str]] = []
        self.scrolls: list[tuple[int, int | None, int | None]] = []

    def get_ui_info(self) -> UIInfo:
        return self.info

    def mouse_click(
        self,
        *,
        x: int,
        y: int,
        button: Literal["left", "right", "middle"],
        clicks: int,
    ) -> None:
        self.clicks.append((x, y, button, clicks))

    def type_text(self, text: str, *, press_enter: bool) -> None:
        self.typed.append((text, press_enter))

    def press_hotkey(self, keys: list[str]) -> None:
        self.hotkeys.append(keys)

    def scroll_screen(self, *, clicks: int, x: int | None, y: int | None) -> None:
        self.scrolls.append((clicks, x, y))


async def test_ui_automation_tools_and_bounds_checking() -> None:
    backend = _FakeUIBackend()

    info_tool = GetUIInfoTool(backend=backend)
    assert info_tool.risk_tier == RiskTier.SAFE
    info_res = await info_tool.execute(EmptyArgs())
    assert info_res.data == {
        "screen_width": 1920,
        "screen_height": 1080,
        "cursor_x": 400,
        "cursor_y": 300,
    }

    click_tool = MouseClickTool(backend=backend)
    assert click_tool.risk_tier == RiskTier.CONFIRM
    ok_click = await click_tool.execute(MouseClickArgs(x=500, y=200, button="left", clicks=2))
    assert ok_click.success is True
    assert backend.clicks == [(500, 200, "left", 2)]

    bad_click = await click_tool.execute(MouseClickArgs(x=2500, y=200))
    assert bad_click.success is False

    type_tool = TypeTextTool(backend=backend)
    assert type_tool.risk_tier == RiskTier.CONFIRM
    r_type = await type_tool.execute(TypeTextArgs(text="வணக்கம் Sir", press_enter=True))
    assert r_type.success is True
    assert backend.typed == [("வணக்கம் Sir", True)]

    scroll_tool = ScrollScreenTool(backend=backend)
    assert scroll_tool.risk_tier == RiskTier.CONFIRM
    assert (await scroll_tool.execute(ScrollScreenArgs(clicks=0))).success is False
    assert (await scroll_tool.execute(ScrollScreenArgs(clicks=-3, x=100, y=100))).success is True
    assert backend.scrolls == [(-3, 100, 100)]


async def test_press_hotkey_blocks_dangerous_system_combos() -> None:
    backend = _FakeUIBackend()
    tool = PressHotkeyTool(backend=backend)
    assert tool.risk_tier == RiskTier.CONFIRM

    # Safe hotkeys pass
    assert tool.validate_safety(PressHotkeyArgs(keys=["ctrl", "c"])) is None
    res = await tool.execute(PressHotkeyArgs(keys=["Control", "c"]))
    assert res.success is True
    assert backend.hotkeys == [["ctrl", "c"]]

    # Dangerous OS combos & unknown keys blocked
    for blocked in (
        ["ctrl", "alt", "delete"],
        ["windows", "r"],
        ["win", "x"],
        ["win", "l"],
        ["ctrl", "shift", "escape"],
        ["ctrl", "nonexistent_key"],
    ):
        assert tool.validate_safety(PressHotkeyArgs(keys=blocked)) is not None
