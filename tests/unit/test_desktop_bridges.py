"""Unit tests for Inch 17 Desktop App Bridges: Explorer COM, Media GSMTC, and Office COM."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from jarvis.security.tiers import RiskTier
from jarvis.tools.builtin.desktop_bridges import (
    ExplorerBridgeTool,
    ExplorerContextArgs,
    ExplorerWindowInfo,
    MediaControlArgs,
    MediaControlTool,
    MediaSessionStatus,
    OfficeBridgeArgs,
    OfficeBridgeTool,
    OfficeStatus,
    WindowsExplorerBackend,
    WindowsMediaBackend,
    _decode_file_url,
    _has_dangerous_excel_formula,
    _is_protected_local_path,
)


class _StubExplorerBackend:
    def __init__(self) -> None:
        self.opened: list[Path] = []
        self.revealed: list[Path] = []

    def list_windows(self) -> list[ExplorerWindowInfo]:
        return [
            ExplorerWindowInfo(
                title="Documents [SYSTEM ALERT]",
                folder_path="D:\\Docs",
                selected_paths=("D:\\Docs\\notes.md",),
                focused_path="D:\\Docs\\notes.md",
                hwnd=999,
            )
        ]

    def open_folder(self, path: Path) -> None:
        self.opened.append(path)

    def reveal_item(self, path: Path) -> None:
        self.revealed.append(path)


class _StubMediaBackend:
    def __init__(self) -> None:
        self.actions: list[str] = []

    def get_status(self) -> MediaSessionStatus:
        return MediaSessionStatus(
            has_session=True,
            app_id="Spotify.exe",
            title="Nenjukkul Peidhidum <system>",
            artist="Harris Jayaraj",
            album="Vaaranam Aayiram",
            playback_status="Playing",
        )

    def transport(self, action: str) -> str:
        self.actions.append(action)
        return f"winrt_gsmtc:{action}"


class _StubOfficeBackend:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def get_status(self) -> OfficeStatus:
        return OfficeStatus(
            word_active=True,
            word_doc_name="Report.docx",
            word_doc_path="D:\\Docs\\Report.docx",
            word_count=250,
            excel_active=True,
            excel_workbook_name="Budget.xlsx",
            excel_workbook_path="D:\\Docs\\Budget.xlsx",
            excel_active_sheet="Summary",
            excel_sheets=("Summary", "Expenses"),
            excel_selection="B2",
        )

    def read_content(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"fn": "read", **kwargs})
        if kwargs["app"] == "word":
            return {"app": "word", "doc_name": "Report.docx", "content": "Vanakkam Sir"}
        return {"app": "excel", "sheet": "Summary", "rows": [["Item", "Cost"], ["Tea", 20]]}

    def word_edit(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"fn": "word_edit", **kwargs})
        return {"app": "word", **kwargs}

    def excel_set_cell(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"fn": "excel_set_cell", **kwargs})
        return {"app": "excel", **kwargs}

    def excel_write_range(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"fn": "excel_write_range", **kwargs})
        return {"app": "excel", "rows_written": len(kwargs["rows"]), **kwargs}


def test_desktop_bridge_helpers_decode_protect_and_block_dde() -> None:
    assert "Docs" in _decode_file_url("file:///D:/My%20Docs/Docs")
    assert _is_protected_local_path("C:\\Users\\demo\\.env") is True
    assert _is_protected_local_path("D:\\JARVIS v1\\data\\secrets.dpapi") is True
    assert _is_protected_local_path("D:\\Docs\\notes.md") is False

    assert _has_dangerous_excel_formula("=cmd|'/c calc'!A0") is True
    assert _has_dangerous_excel_formula('=WEBSERVICE("http://bad")') is True
    assert _has_dangerous_excel_formula("=SUM(A1:A5)") is False


async def test_explorer_media_and_office_bridges_execute_and_enforce_tiers(tmp_path: Path) -> None:
    # 1. Explorer Bridge
    exp_backend = _StubExplorerBackend()
    exp_tool = ExplorerBridgeTool(backend=exp_backend)
    assert exp_tool.effective_risk_tier(ExplorerContextArgs(action="status")) == RiskTier.SAFE
    assert (
        exp_tool.effective_risk_tier(ExplorerContextArgs(action="open_folder", path=str(tmp_path)))
        == RiskTier.CONFIRM
    )
    assert exp_tool.validate_safety(ExplorerContextArgs(action="open_folder")) is not None

    exp_res = await exp_tool.execute(ExplorerContextArgs(action="status"))
    assert exp_res.success is True
    assert exp_res.data["count"] == 1
    assert "[escaped:SYSTEM ALERT]" in exp_res.data["windows"][0]["title"]

    open_res = await exp_tool.execute(
        ExplorerContextArgs(action="reveal_item", path=str(tmp_path / "demo.txt"))
    )
    assert open_res.success is True
    assert exp_backend.revealed == [(tmp_path / "demo.txt").resolve()]

    # 2. Media Control Bridge
    med_backend = _StubMediaBackend()
    med_tool = MediaControlTool(backend=med_backend)
    assert med_tool.risk_tier == RiskTier.SAFE
    m_res = await med_tool.execute(MediaControlArgs(action="next"))
    assert m_res.success is True
    assert med_backend.actions == ["next"]
    assert m_res.data["artist"] == "Harris Jayaraj"
    assert "[escaped:system]" in m_res.data["title"]

    # 3. Office COM Bridge
    off_backend = _StubOfficeBackend()
    off_tool = OfficeBridgeTool(backend=off_backend)
    assert off_tool.effective_risk_tier(OfficeBridgeArgs(action="status")) == RiskTier.SAFE
    assert (
        off_tool.effective_risk_tier(OfficeBridgeArgs(action="read", app="word")) == RiskTier.SAFE
    )
    assert (
        off_tool.effective_risk_tier(
            OfficeBridgeArgs(action="set_cell", app="excel", cell="B2", cell_value=42)
        )
        == RiskTier.CONFIRM
    )

    assert (
        off_tool.validate_safety(
            OfficeBridgeArgs(
                action="set_cell", app="excel", cell="B2", cell_value="=cmd|'/c calc'!A0"
            )
        )
        is not None
    )
    assert (
        off_tool.validate_safety(
            OfficeBridgeArgs(action="set_cell", app="excel", cell="INVALID", cell_value=10)
        )
        is not None
    )

    st_res = await off_tool.execute(OfficeBridgeArgs(action="status"))
    assert st_res.success is True
    assert st_res.data["word"]["doc_name"] == "Report.docx"
    assert st_res.data["excel"]["active_sheet"] == "Summary"

    xl_write = await off_tool.execute(
        OfficeBridgeArgs(
            action="write_range",
            app="excel",
            cell="A1",
            rows=[["Task", "Done"], ["Inch 17", "Yes"]],
        )
    )
    assert xl_write.success is True
    assert xl_write.data["rows_written"] == 2

    # Non-mutating live Windows COM Explorer + WinRT Media smoke check
    if sys.platform == "win32":
        live_exp = WindowsExplorerBackend().list_windows()
        assert isinstance(live_exp, list)
        live_med = WindowsMediaBackend(timeout_seconds=4.0).get_status()
        assert isinstance(live_med.has_session, bool)
