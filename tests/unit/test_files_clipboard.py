"""Unit tests for PathGuard-protected file operations, Recycle Bin, and clipboard tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.config.settings import ToolsConfig, load_settings
from jarvis.security import RiskTier
from jarvis.tools.builtin.files_clipboard import (
    ClipboardArgs,
    ClipboardTool,
    DeleteFileArgs,
    DeleteFileTool,
    ListDirectoryArgs,
    ListDirectoryTool,
    MoveCopyFileArgs,
    MoveCopyFileTool,
    OrganizeFolderArgs,
    OrganizeFolderTool,
    ReadTextFileArgs,
    ReadTextFileTool,
    SearchFilesArgs,
    SearchFilesTool,
    WriteTextFileArgs,
    WriteTextFileTool,
)


class _FakeFileBackend:
    def __init__(self) -> None:
        self.recycled: list[Path] = []

    def recycle_path(self, path: Path) -> None:
        self.recycled.append(path)


class _FakeClipboardBackend:
    def __init__(self, initial: str = "") -> None:
        self.text = initial

    def read_text(self) -> str:
        return self.text

    def write_text(self, text: str) -> None:
        self.text = text


async def test_search_list_and_read_files_skip_protected_entries(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("GEMINI_API_KEY=secret", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret", encoding="utf-8")
    (tmp_path / "notes").mkdir()
    sample = tmp_path / "notes" / "todo.txt"
    lines = ["Line 1", "Vanakkam JARVIS"] + [f"Extra line {i}" for i in range(3, 28)]
    sample.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cfg = ToolsConfig(file_read_max_lines=20, file_read_max_chars=1000)

    list_res = await ListDirectoryTool(cfg).execute(ListDirectoryArgs(path=str(tmp_path)))
    assert list_res.success is True
    names = [entry["name"] for entry in list_res.data["entries"]]
    assert names == ["notes"]  # .env and .git filtered cleanly

    search_res = await SearchFilesTool(cfg).execute(
        SearchFilesArgs(directory=str(tmp_path), pattern="*.txt", content_query="vanakkam")
    )
    assert search_res.data["count"] == 1
    assert search_res.data["matches"][0]["name"] == "todo.txt"

    read_res = await ReadTextFileTool(cfg).execute(
        ReadTextFileArgs(path=str(sample), start_line=2, max_lines=50)
    )
    assert read_res.success is True
    assert read_res.data["returned_lines"] == 20  # capped by file_read_max_lines
    assert read_res.data["truncated"] is True
    assert "Vanakkam JARVIS" in read_res.data["content"]


async def test_write_move_delete_and_organize_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)

    work = tmp_path / "workspace"
    work.mkdir()
    target_file = work / "draft.txt"

    writer = WriteTextFileTool()
    assert writer.risk_tier == RiskTier.CONFIRM

    r_create = await writer.execute(
        WriteTextFileArgs(path=str(target_file), content="Hello", mode="create")
    )
    assert r_create.success is True
    r_dup = await writer.execute(
        WriteTextFileArgs(path=str(target_file), content="Again", mode="create")
    )
    assert r_dup.success is False
    await writer.execute(WriteTextFileArgs(path=str(target_file), content=" World", mode="append"))
    assert target_file.read_text(encoding="utf-8") == "Hello World"

    # Copy & move
    mover = MoveCopyFileTool()
    copied = work / "copy.txt"
    await mover.execute(
        MoveCopyFileArgs(source=str(target_file), destination=str(copied), action="copy")
    )
    assert copied.exists() and target_file.exists()

    # Delete goes to Recycle Bin backend and refuses deleting root workspace
    file_backend = _FakeFileBackend()
    deleter = DeleteFileTool(policy=settings.security, backend=file_backend)
    assert deleter.validate_safety(DeleteFileArgs(path=str(tmp_path))) is not None
    assert deleter.validate_safety(DeleteFileArgs(path=str(copied))) is None
    r_del = await deleter.execute(DeleteFileArgs(path=str(copied)))
    assert r_del.success is True
    assert file_backend.recycled == [copied.resolve()]

    # Organize folder: dry_run=True is Tier 1 SAFE; dry_run=False is Tier 2 CONFIRM
    (work / "photo.png").write_bytes(b"png")
    (work / "script.py").write_text("print(1)", encoding="utf-8")
    organizer = OrganizeFolderTool(jarvis_home=tmp_path)
    assert organizer.validate_safety(OrganizeFolderArgs(directory=str(tmp_path))) is not None

    dry_args = OrganizeFolderArgs(directory=str(work), dry_run=True)
    assert organizer.effective_risk_tier(dry_args) == RiskTier.SAFE
    r_dry = await organizer.execute(dry_args)
    assert r_dry.data["moved_count"] == 4
    assert (work / "photo.png").exists()

    apply_args = OrganizeFolderArgs(directory=str(work), dry_run=False)
    assert organizer.effective_risk_tier(apply_args) == RiskTier.CONFIRM
    await organizer.execute(apply_args)
    assert (work / "Images" / "photo.png").exists()
    assert (work / "Code" / "script.py").exists()
    assert (work / "Documents" / "draft.txt").exists()


async def test_clipboard_read_write_and_truncation() -> None:
    backend = _FakeClipboardBackend(initial="வணக்கம் JARVIS")
    tool = ClipboardTool(tools_config=ToolsConfig(file_read_max_chars=1000), backend=backend)
    assert tool.risk_tier == RiskTier.SAFE

    r_read = await tool.execute(ClipboardArgs(action="read"))
    assert r_read.success is True
    assert r_read.data["text"] == "வணக்கம் JARVIS"

    r_write = await tool.execute(ClipboardArgs(action="write", text="Copied OK"))
    assert r_write.success is True
    assert backend.text == "Copied OK"

    r_missing = await tool.execute(ClipboardArgs(action="write"))
    assert r_missing.success is False
