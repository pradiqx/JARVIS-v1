"""Unit tests for Windows app launcher, URL validation, and window focus/close tools."""

from __future__ import annotations

import os
from pathlib import Path

from jarvis.config.settings import ToolsConfig
from jarvis.security import RiskTier
from jarvis.tools.base import EmptyArgs
from jarvis.tools.builtin.apps_launcher import (
    AppQueryArgs,
    CloseAppTool,
    FocusAppTool,
    ListRunningAppsTool,
    OpenAppArgs,
    OpenAppTool,
    OpenUrlArgs,
    OpenUrlTool,
    RunningWindow,
)


class _FakeAppBackend:
    def __init__(self, shortcuts: dict[str, str] | None = None) -> None:
        self.shortcuts = shortcuts or {}
        self.launched: list[str] = []
        self.opened_urls: list[str] = []
        self.focused_hwnds: list[int] = []
        self.closed_hwnds: list[int] = []
        self.windows: list[RunningWindow] = [
            RunningWindow(
                pid=1111, process_name="notepad.exe", title="Untitled - Notepad", hwnd=10
            ),
            RunningWindow(pid=2222, process_name="chrome.exe", title="Docs - Chrome", hwnd=20),
            RunningWindow(pid=3333, process_name="explorer.exe", title="Program Manager", hwnd=30),
            RunningWindow(pid=os.getpid(), process_name="python.exe", title="JARVIS", hwnd=40),
        ]

    def find_start_menu_shortcut(self, app_name: str) -> str | None:
        return self.shortcuts.get(app_name.strip().lower())

    def launch_target(self, target: str) -> None:
        self.launched.append(target)

    def open_url(self, url: str) -> None:
        self.opened_urls.append(url)

    def list_running_windows(self) -> list[RunningWindow]:
        return list(self.windows)

    def focus_window(self, hwnd: int) -> bool:
        self.focused_hwnds.append(hwnd)
        return True

    def close_window(self, hwnd: int) -> bool:
        self.closed_hwnds.append(hwnd)
        return True


async def test_open_app_aliases_start_menu_unlisted_and_blocked(tmp_path: Path) -> None:
    backend = _FakeAppBackend(shortcuts={"discord": r"C:\Users\Test\Start Menu\Discord.lnk"})
    tool = OpenAppTool(tools_config=ToolsConfig(), backend=backend)

    # Known alias -> Tier 1 SAFE
    a_notepad = OpenAppArgs(app_name="notepad")
    assert tool.validate_safety(a_notepad) is None
    assert tool.effective_risk_tier(a_notepad) == RiskTier.SAFE
    assert tool.extra_path_values(a_notepad) == ()
    r1 = await tool.execute(a_notepad)
    assert r1.success is True
    assert backend.launched[-1] == "notepad.exe"

    # Start Menu shortcut -> Tier 1 SAFE
    a_discord = OpenAppArgs(app_name="Discord")
    assert tool.effective_risk_tier(a_discord) == RiskTier.SAFE
    r2 = await tool.execute(a_discord)
    assert r2.success is True
    assert backend.launched[-1].endswith("Discord.lnk")

    # Unlisted explicit path -> Tier 2 CONFIRM + PathGuard path check
    unlisted = str(tmp_path / "custom_app.exe")
    a_unlisted = OpenAppArgs(app_name=unlisted)
    assert tool.effective_risk_tier(a_unlisted) == RiskTier.CONFIRM
    assert tool.extra_path_values(a_unlisted) == (unlisted,)
    r3 = await tool.execute(a_unlisted)
    assert r3.success is True

    # Blocked shell & script binaries
    for dangerous in ("powershell", "C:\\Windows\\System32\\cmd.exe", "run.bat", "regedit.exe"):
        err = tool.validate_safety(OpenAppArgs(app_name=dangerous))
        assert err is not None, f"Expected block for {dangerous}"


async def test_open_url_validates_scheme() -> None:
    backend = _FakeAppBackend()
    tool = OpenUrlTool(backend=backend)
    assert tool.validate_safety(OpenUrlArgs(url="https://python.org")) is None
    assert tool.validate_safety(OpenUrlArgs(url="file:///C:/Windows/win.ini")) is not None
    assert tool.validate_safety(OpenUrlArgs(url="javascript:alert(1)")) is not None

    res = await tool.execute(OpenUrlArgs(url="https://python.org"))
    assert res.success is True
    assert backend.opened_urls == ["https://python.org"]


async def test_list_focus_and_close_app_protects_critical_processes() -> None:
    backend = _FakeAppBackend()

    list_res = await ListRunningAppsTool(backend=backend).execute(EmptyArgs())
    assert list_res.data["count"] == 4

    focus_res = await FocusAppTool(backend=backend).execute(AppQueryArgs(app_name="chrome"))
    assert focus_res.success is True
    assert backend.focused_hwnds == [20]

    close_tool = CloseAppTool(backend=backend)
    assert close_tool.risk_tier == RiskTier.CONFIRM
    assert close_tool.validate_safety(AppQueryArgs(app_name="explorer")) is not None
    assert close_tool.validate_safety(AppQueryArgs(app_name="csrss.exe")) is not None

    # Refuses closing JARVIS's own process even if queried
    self_res = await close_tool.execute(AppQueryArgs(app_name="python"))
    assert self_res.success is False
    assert backend.closed_hwnds == []

    # Closes regular desktop app cleanly
    ok_res = await close_tool.execute(AppQueryArgs(app_name="notepad"))
    assert ok_res.success is True
    assert backend.closed_hwnds == [10]
