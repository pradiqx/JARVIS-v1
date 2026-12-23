"""PathGuard-protected file management, Recycle Bin deletion, and Unicode clipboard tools."""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import os
import shutil
import time
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from jarvis.config.settings import SecurityPolicyConfig, ToolsConfig
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import BaseTool, ToolResult

_PROTECTED_FILENAMES = frozenset(
    {
        ".env",
        "security_policy.yaml",
        "mcp_servers.json",
        "jarvis_memory.db",
        "jarvis_memory.db-wal",
        "jarvis_memory.db-shm",
        "desktop.ini",
    }
)
_PROTECTED_SUFFIXES = frozenset({".pem", ".key", ".pfx", ".p12", ".kdbx"})
_PROTECTED_DIRS = frozenset({".git", ".ssh", ".gnupg", ".venv", "__pycache__"})

_EXTENSION_CATEGORIES: dict[str, str] = {
    ".png": "Images",
    ".jpg": "Images",
    ".jpeg": "Images",
    ".gif": "Images",
    ".webp": "Images",
    ".svg": "Images",
    ".bmp": "Images",
    ".ico": "Images",
    ".pdf": "Documents",
    ".doc": "Documents",
    ".docx": "Documents",
    ".txt": "Documents",
    ".md": "Documents",
    ".rtf": "Documents",
    ".ppt": "Documents",
    ".pptx": "Documents",
    ".csv": "Spreadsheets",
    ".tsv": "Spreadsheets",
    ".xls": "Spreadsheets",
    ".xlsx": "Spreadsheets",
    ".ods": "Spreadsheets",
    ".py": "Code",
    ".js": "Code",
    ".ts": "Code",
    ".tsx": "Code",
    ".jsx": "Code",
    ".json": "Code",
    ".yaml": "Code",
    ".yml": "Code",
    ".toml": "Code",
    ".html": "Code",
    ".css": "Code",
    ".sql": "Code",
    ".zip": "Archives",
    ".tar": "Archives",
    ".gz": "Archives",
    ".7z": "Archives",
    ".rar": "Archives",
    ".mp3": "Audio",
    ".wav": "Audio",
    ".flac": "Audio",
    ".m4a": "Audio",
    ".ogg": "Audio",
    ".mp4": "Video",
    ".mkv": "Video",
    ".mov": "Video",
    ".avi": "Video",
    ".webm": "Video",
}

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.wintypes.HWND),
        ("wFunc", ctypes.wintypes.UINT),
        ("pFrom", ctypes.c_void_p),
        ("pTo", ctypes.c_void_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", ctypes.wintypes.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.wintypes.LPCWSTR),
    ]


class FileOpsBackend(Protocol):
    """Injectable filesystem/Recycle Bin backend for safe testing."""

    def recycle_path(self, path: Path) -> None:
        """Move a file or directory to the Windows Recycle Bin."""


class ClipboardBackend(Protocol):
    """Injectable Windows Unicode clipboard backend."""

    def read_text(self) -> str:
        """Read current Unicode text from clipboard."""

    def write_text(self, text: str) -> None:
        """Copy Unicode text onto clipboard."""


class WindowsFileOpsBackend:
    """Native Win32 Recycle Bin implementation via SHFileOperationW."""

    def recycle_path(self, path: Path) -> None:
        """Send `path` to Windows Recycle Bin using FOF_ALLOWUNDO."""
        resolved = path.resolve(strict=True)
        # Double-null terminated UTF-16 string required by SHFileOperationW
        p_from_buf = ctypes.create_unicode_buffer(f"{resolved}\0")
        op = _SHFILEOPSTRUCTW(
            hwnd=None,
            wFunc=_FO_DELETE,
            pFrom=ctypes.addressof(p_from_buf),
            pTo=None,
            fFlags=_FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_NOERRORUI | _FOF_SILENT,
            fAnyOperationsAborted=False,
            hNameMappings=None,
            lpszProgressTitle=None,
        )
        shell32 = ctypes.windll.shell32
        shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
        shell32.SHFileOperationW.restype = ctypes.c_int
        rc = shell32.SHFileOperationW(ctypes.byref(op))
        if rc != 0 or op.fAnyOperationsAborted:
            raise OSError(f"Recycle Bin operation failed for '{resolved}' (code={rc}).")


class WindowsClipboardBackend:
    """Win32 CF_UNICODETEXT clipboard reader/writer with explicit 64-bit ctypes signatures."""

    def __init__(self) -> None:
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._configure_prototypes()

    def _configure_prototypes(self) -> None:
        u32 = self._user32
        k32 = self._kernel32
        u32.OpenClipboard.argtypes = [ctypes.wintypes.HWND]
        u32.OpenClipboard.restype = ctypes.wintypes.BOOL
        u32.CloseClipboard.argtypes = []
        u32.CloseClipboard.restype = ctypes.wintypes.BOOL
        u32.EmptyClipboard.argtypes = []
        u32.EmptyClipboard.restype = ctypes.wintypes.BOOL
        u32.IsClipboardFormatAvailable.argtypes = [ctypes.wintypes.UINT]
        u32.IsClipboardFormatAvailable.restype = ctypes.wintypes.BOOL
        u32.GetClipboardData.argtypes = [ctypes.wintypes.UINT]
        u32.GetClipboardData.restype = ctypes.c_void_p
        u32.SetClipboardData.argtypes = [ctypes.wintypes.UINT, ctypes.c_void_p]
        u32.SetClipboardData.restype = ctypes.c_void_p

        k32.GlobalAlloc.argtypes = [ctypes.wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.restype = ctypes.wintypes.BOOL
        k32.GlobalFree.argtypes = [ctypes.c_void_p]
        k32.GlobalFree.restype = ctypes.c_void_p

    def _open_with_retry(self) -> None:
        for _ in range(4):
            if self._user32.OpenClipboard(None):
                return
            time.sleep(0.02)
        raise OSError("Windows clipboard is busy and could not be opened.")

    def read_text(self) -> str:
        """Read CF_UNICODETEXT from Windows clipboard, or empty string if no text."""
        self._open_with_retry()
        try:
            if not self._user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return ""
            handle = self._user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = self._kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                self._kernel32.GlobalUnlock(handle)
        finally:
            self._user32.CloseClipboard()

    def write_text(self, text: str) -> None:
        """Write Unicode string into Windows clipboard."""
        encoded = text.encode("utf-16-le") + b"\x00\x00"
        self._open_with_retry()
        h_mem: int | None = None
        try:
            self._user32.EmptyClipboard()
            h_mem = self._kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(encoded))
            if not h_mem:
                raise MemoryError("GlobalAlloc failed for clipboard text.")
            ptr = self._kernel32.GlobalLock(h_mem)
            if not ptr:
                raise MemoryError("GlobalLock failed for clipboard text.")
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                self._kernel32.GlobalUnlock(h_mem)
            if not self._user32.SetClipboardData(_CF_UNICODETEXT, h_mem):
                raise OSError("SetClipboardData failed.")
            h_mem = None  # Ownership transferred to Windows clipboard
        finally:
            if h_mem:
                self._kernel32.GlobalFree(h_mem)
            self._user32.CloseClipboard()


def _resolve_user_path(raw_path: str) -> Path:
    return Path(raw_path.strip()).expanduser().resolve(strict=False)


def _is_protected_entry(path: Path) -> bool:
    name = path.name.lower()
    if name in _PROTECTED_FILENAMES or name.startswith(".env."):
        return True
    if path.suffix.lower() in _PROTECTED_SUFFIXES:
        return True
    return any(part.lower() in _PROTECTED_DIRS for part in path.parts)


def _norm_case_path(path: Path) -> str:
    return os.path.normcase(str(path.resolve(strict=False)))


class SearchFilesArgs(BaseModel):
    """Arguments accepted by search_files."""

    directory: str = Field(description="Directory inside allowed_roots to search.")
    pattern: str = Field(
        default="*",
        description="Filename glob pattern (e.g. '*.py', '*report*', '*.pdf').",
    )
    content_query: str | None = Field(
        default=None,
        description="Optional case-insensitive text substring to match inside small text files.",
    )
    recursive: bool = Field(default=True, description="Whether to search subdirectories.")


class SearchFilesTool(BaseTool):
    """Searches files by name glob and optional text inside allowed_roots."""

    name = "search_files"
    description = (
        "Search files inside an allowed Windows folder by filename glob and optional text content."
    )
    risk_tier = RiskTier.SAFE
    args_schema = SearchFilesArgs
    path_arg_names = ("directory",)

    def __init__(self, tools_config: ToolsConfig | None = None) -> None:
        self._max_results = (tools_config or ToolsConfig()).file_search_max_results

    async def execute(self, args: SearchFilesArgs) -> ToolResult:
        root = _resolve_user_path(args.directory)
        if not root.exists() or not root.is_dir():
            return ToolResult(success=False, error=f"Directory not found: {root}")

        def _scan() -> list[dict[str, Any]]:
            iterator = root.rglob(args.pattern) if args.recursive else root.glob(args.pattern)
            needle = args.content_query.lower().strip() if args.content_query else None
            matches: list[dict[str, Any]] = []
            for item in iterator:
                if _is_protected_entry(item):
                    continue
                if needle:
                    if not item.is_file() or item.stat().st_size > 1_000_000:
                        continue
                    try:
                        text = item.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if needle not in text.lower():
                        continue
                try:
                    stat = item.stat()
                    matches.append(
                        {
                            "path": str(item),
                            "name": item.name,
                            "is_dir": item.is_dir(),
                            "size_bytes": 0 if item.is_dir() else stat.st_size,
                        }
                    )
                except OSError:
                    continue
                if len(matches) >= self._max_results:
                    break
            return matches

        items = await asyncio.to_thread(_scan)
        return ToolResult(
            success=True,
            data={"directory": str(root), "count": len(items), "matches": items},
        )


class ListDirectoryArgs(BaseModel):
    """Arguments accepted by list_directory."""

    path: str = Field(description="Directory path inside allowed_roots to inspect.")
    include_hidden: bool = Field(
        default=False,
        description="Include dotfiles (still excludes protected secrets/configs).",
    )


class ListDirectoryTool(BaseTool):
    """Lists files and folders in an allowed directory."""

    name = "list_directory"
    description = "List files and folders inside an allowed Windows directory."
    risk_tier = RiskTier.SAFE
    args_schema = ListDirectoryArgs
    path_arg_names = ("path",)

    def __init__(self, tools_config: ToolsConfig | None = None) -> None:
        self._max_results = (tools_config or ToolsConfig()).file_search_max_results

    async def execute(self, args: ListDirectoryArgs) -> ToolResult:
        target = _resolve_user_path(args.path)
        if not target.exists() or not target.is_dir():
            return ToolResult(success=False, error=f"Directory not found: {target}")

        def _list() -> tuple[list[dict[str, Any]], int]:
            entries: list[dict[str, Any]] = []
            total = 0
            for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if _is_protected_entry(child):
                    continue
                if not args.include_hidden and child.name.startswith("."):
                    continue
                total += 1
                if len(entries) < self._max_results:
                    try:
                        stat = child.stat()
                        entries.append(
                            {
                                "name": child.name,
                                "type": "dir" if child.is_dir() else "file",
                                "size_bytes": 0 if child.is_dir() else stat.st_size,
                            }
                        )
                    except OSError:
                        continue
            return entries, total

        entries, total = await asyncio.to_thread(_list)
        return ToolResult(
            success=True,
            data={
                "path": str(target),
                "shown": len(entries),
                "total": total,
                "entries": entries,
            },
        )


class ReadTextFileArgs(BaseModel):
    """Arguments accepted by read_text_file."""

    path: str = Field(description="Path to a readable text file inside allowed_roots.")
    start_line: int = Field(default=1, ge=1, description="1-based starting line number.")
    max_lines: int = Field(default=200, ge=1, le=1000, description="Maximum lines to read.")


class ReadTextFileTool(BaseTool):
    """Reads bounded text lines from a file inside allowed_roots."""

    name = "read_text_file"
    description = (
        "Read text lines from a file inside allowed folders with line and character limits."
    )
    risk_tier = RiskTier.SAFE
    args_schema = ReadTextFileArgs
    path_arg_names = ("path",)

    def __init__(self, tools_config: ToolsConfig | None = None) -> None:
        cfg = tools_config or ToolsConfig()
        self._max_lines_cap = cfg.file_read_max_lines
        self._max_chars_cap = cfg.file_read_max_chars

    async def execute(self, args: ReadTextFileArgs) -> ToolResult:
        target = _resolve_user_path(args.path)
        if not target.exists() or not target.is_file():
            return ToolResult(success=False, error=f"File not found: {target}")

        line_limit = min(args.max_lines, self._max_lines_cap)

        def _read() -> tuple[str, int, int, bool]:
            collected: list[str] = []
            char_count = 0
            truncated = False
            total_lines = 0
            with target.open("r", encoding="utf-8", errors="replace") as fh:
                for line_no, line in enumerate(fh, start=1):
                    total_lines = line_no
                    if line_no < args.start_line:
                        continue
                    if len(collected) >= line_limit:
                        truncated = True
                        continue
                    if char_count + len(line) > self._max_chars_cap:
                        remaining = max(0, self._max_chars_cap - char_count)
                        if remaining > 0:
                            collected.append(line[:remaining])
                        truncated = True
                        break
                    collected.append(line)
                    char_count += len(line)
            return "".join(collected), total_lines, len(collected), truncated

        content, total_lines, returned_lines, truncated = await asyncio.to_thread(_read)
        return ToolResult(
            success=True,
            data={
                "path": str(target),
                "start_line": args.start_line,
                "returned_lines": returned_lines,
                "total_lines": total_lines,
                "truncated": truncated,
                "content": content,
            },
        )


class WriteTextFileArgs(BaseModel):
    """Arguments accepted by write_text_file."""

    path: str = Field(description="Destination text file path inside allowed_roots.")
    content: str = Field(description="Text content to write.")
    mode: Literal["create", "overwrite", "append"] = Field(
        default="create",
        description="'create' (fail if exists), 'overwrite', or 'append'.",
    )


class WriteTextFileTool(BaseTool):
    """Creates, overwrites, or appends text files after Tier-2 confirmation."""

    name = "write_text_file"
    description = (
        "Create, overwrite, or append text to a file inside allowed folders. "
        "Requires explicit user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = WriteTextFileArgs
    path_arg_names = ("path",)

    def summarize_call(self, args: WriteTextFileArgs) -> str:
        return f"Write ({args.mode}, {len(args.content)} chars) to '{args.path}'"

    async def execute(self, args: WriteTextFileArgs) -> ToolResult:
        target = _resolve_user_path(args.path)
        if args.mode == "create" and target.exists():
            return ToolResult(
                success=False,
                error=f"File already exists: '{target}'. Use mode='overwrite' or 'append'.",
            )

        def _write() -> int:
            target.parent.mkdir(parents=True, exist_ok=True)
            if args.mode == "append":
                with target.open("a", encoding="utf-8") as fh:
                    fh.write(args.content)
            else:
                target.write_text(args.content, encoding="utf-8")
            return target.stat().st_size

        size_bytes = await asyncio.to_thread(_write)
        return ToolResult(
            success=True,
            data={"path": str(target), "mode": args.mode, "size_bytes": size_bytes},
        )


class MoveCopyFileArgs(BaseModel):
    """Arguments accepted by move_copy_file."""

    source: str = Field(description="Source file or directory path inside allowed_roots.")
    destination: str = Field(description="Destination path inside allowed_roots.")
    action: Literal["move", "copy"] = Field(
        default="move",
        description="Operation: 'move' (rename/move) or 'copy'.",
    )
    overwrite: bool = Field(
        default=False,
        description="Overwrite destination if a file already exists there.",
    )


class MoveCopyFileTool(BaseTool):
    """Moves, renames, or copies files/folders inside allowed_roots after confirmation."""

    name = "move_copy_file"
    description = (
        "Move, rename, or copy a file or folder inside allowed directories. "
        "Requires user confirmation."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = MoveCopyFileArgs
    path_arg_names = ("source", "destination")

    async def execute(self, args: MoveCopyFileArgs) -> ToolResult:
        src = _resolve_user_path(args.source)
        dst = _resolve_user_path(args.destination)
        if not src.exists():
            return ToolResult(success=False, error=f"Source does not exist: {src}")
        if dst.exists() and dst.is_dir():
            dst = dst / src.name
        if dst.exists() and not args.overwrite:
            return ToolResult(
                success=False,
                error=f"Destination already exists: '{dst}'. Set overwrite=true to replace.",
            )

        def _perform() -> None:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if args.action == "move":
                if dst.exists() and args.overwrite and dst.is_file():
                    dst.unlink()
                shutil.move(str(src), str(dst))
            elif src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=args.overwrite)
            else:
                shutil.copy2(src, dst)

        await asyncio.to_thread(_perform)
        return ToolResult(
            success=True,
            data={"action": args.action, "source": str(src), "destination": str(dst)},
        )


class DeleteFileArgs(BaseModel):
    """Arguments accepted by delete_file."""

    path: str = Field(description="File or folder inside allowed_roots to send to Recycle Bin.")


class DeleteFileTool(BaseTool):
    """Sends a file or folder to the Windows Recycle Bin after Tier-2 confirmation."""

    name = "delete_file"
    description = (
        "Move a file or folder inside allowed directories to the Windows Recycle Bin. "
        "Requires user confirmation and refuses deleting root folders."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = DeleteFileArgs
    path_arg_names = ("path",)

    def __init__(
        self,
        policy: SecurityPolicyConfig,
        backend: FileOpsBackend | None = None,
    ) -> None:
        self._protected_roots = {
            _norm_case_path(Path(r).expanduser()) for r in policy.allowed_roots
        }
        self._backend = backend or WindowsFileOpsBackend()

    def validate_safety(self, args: DeleteFileArgs) -> str | None:
        resolved = _resolve_user_path(args.path)
        if _norm_case_path(resolved) in self._protected_roots or resolved.parent == resolved:
            return f"Deleting root workspace directory '{resolved}' is blocked."
        return None

    async def execute(self, args: DeleteFileArgs) -> ToolResult:
        target = _resolve_user_path(args.path)
        if not target.exists():
            return ToolResult(success=False, error=f"Path not found: {target}")
        await asyncio.to_thread(self._backend.recycle_path, target)
        return ToolResult(
            success=True,
            data={"recycled": str(target), "destination": "Windows Recycle Bin"},
        )


class OrganizeFolderArgs(BaseModel):
    """Arguments accepted by organize_folder."""

    directory: str = Field(
        description="Target user folder (e.g. Downloads or Desktop) inside allowed_roots."
    )
    dry_run: bool = Field(
        default=True,
        description="If true, preview planned file moves without modifying disk (Tier 1).",
    )


class OrganizeFolderTool(BaseTool):
    """Groups loose files into category subfolders (dry-run Tier 1; move Tier 2)."""

    name = "organize_folder"
    description = (
        "Organize loose files in a folder into category subfolders (Images, Documents, "
        "Spreadsheets, Code, Archives, Audio, Video, Other). Use dry_run=true to preview."
    )
    risk_tier = RiskTier.CONFIRM
    args_schema = OrganizeFolderArgs
    path_arg_names = ("directory",)

    def __init__(self, jarvis_home: Path) -> None:
        self._jarvis_home_norm = _norm_case_path(jarvis_home)

    def effective_risk_tier(self, args: OrganizeFolderArgs) -> RiskTier:
        return RiskTier.SAFE if args.dry_run else RiskTier.CONFIRM

    def validate_safety(self, args: OrganizeFolderArgs) -> str | None:
        resolved = _resolve_user_path(args.directory)
        if _norm_case_path(resolved) == self._jarvis_home_norm:
            return "Organizing the JARVIS project root directory directly is blocked."
        return None

    async def execute(self, args: OrganizeFolderArgs) -> ToolResult:
        root = _resolve_user_path(args.directory)
        if not root.exists() or not root.is_dir():
            return ToolResult(success=False, error=f"Directory not found: {root}")

        def _plan_or_apply() -> list[dict[str, str]]:
            moves: list[dict[str, str]] = []
            for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if not item.is_file():
                    continue
                if _is_protected_entry(item) or item.name.startswith("."):
                    continue
                if item.suffix.lower() in {".lnk", ".url", ".exe", ".msi"}:
                    continue
                category = _EXTENSION_CATEGORIES.get(item.suffix.lower(), "Other")
                dest_dir = root / category
                dest = dest_dir / item.name
                if not args.dry_run:
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    counter = 1
                    while dest.exists():
                        dest = dest_dir / f"{item.stem} ({counter}){item.suffix}"
                        counter += 1
                    shutil.move(str(item), str(dest))
                moves.append({"file": item.name, "category": category, "destination": str(dest)})
            return moves

        planned = await asyncio.to_thread(_plan_or_apply)
        return ToolResult(
            success=True,
            data={
                "directory": str(root),
                "dry_run": args.dry_run,
                "moved_count": len(planned),
                "items": planned[:50],
            },
        )


class ClipboardArgs(BaseModel):
    """Arguments accepted by clipboard."""

    action: Literal["read", "write"] = Field(description="Operation: 'read' or 'write'.")
    text: str | None = Field(
        default=None,
        description="Text to place on the Windows clipboard when action='write'.",
    )


class ClipboardTool(BaseTool):
    """Reads or writes Unicode text on the Windows clipboard."""

    name = "clipboard"
    description = "Read from or copy Unicode text to the Windows clipboard."
    risk_tier = RiskTier.SAFE
    args_schema = ClipboardArgs

    def __init__(
        self,
        tools_config: ToolsConfig | None = None,
        backend: ClipboardBackend | None = None,
    ) -> None:
        self._max_chars = (tools_config or ToolsConfig()).file_read_max_chars
        self._backend = backend or WindowsClipboardBackend()

    async def execute(self, args: ClipboardArgs) -> ToolResult:
        if args.action == "read":
            text = await asyncio.to_thread(self._backend.read_text)
            truncated = len(text) > self._max_chars
            return ToolResult(
                success=True,
                data={
                    "text": text[: self._max_chars],
                    "length": len(text),
                    "truncated": truncated,
                },
            )
        if args.text is None:
            return ToolResult(success=False, error="'text' is required when action='write'.")
        await asyncio.to_thread(self._backend.write_text, args.text)
        return ToolResult(success=True, data={"copied_chars": len(args.text)})
