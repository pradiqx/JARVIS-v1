"""Strict plain-ASCII terminal renderers (zero ANSI escape codes, zero boxes/clicks)."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def strip_ansi(text: str) -> str:
    """Ensure strings contain zero ANSI terminal escape codes."""
    return _ANSI_RE.sub("", text)


def single_line_cell(value: Any, *, max_width: int = 56) -> str:
    """Normalize arbitrary cell values to a single crisp line within max_width."""
    if value is None:
        raw = ""
    elif isinstance(value, bool):
        raw = "yes" if value else "no"
    elif isinstance(value, (dict, list)):
        raw = json.dumps(value, ensure_ascii=False)
    else:
        raw = str(value)
    cleaned = strip_ansi(" ".join(raw.replace("\r", " ").replace("\n", " ").split()))
    if max_width > 3 and len(cleaned) > max_width:
        return cleaned[: max_width - 3] + "..."
    return cleaned


def render_kv(
    pairs: Sequence[tuple[str, Any]],
    *,
    title: str = "",
    max_val_width: int = 100,
) -> str:
    """Render aligned plain-text `Key : Value` lines with optional section underline."""
    lines: list[str] = []
    if title:
        clean_title = strip_ansi(title)
        lines.append(clean_title)
        lines.append("-" * len(clean_title))
    if not pairs:
        lines.append("(none)")
        return "\n".join(lines)
    width = max(len(str(k)) for k, _ in pairs)
    for k, v in pairs:
        val_txt = (
            single_line_cell(v, max_width=max_val_width)
            if not isinstance(v, (int, float))
            else str(v)
        )
        lines.append(f"{str(k):<{width}} : {val_txt}")
    return "\n".join(lines)


def render_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    title: str = "",
    max_col_width: int = 52,
    empty_message: str = "(no rows)",
) -> str:
    """Render clean plain-ASCII pipe-delimited table with uniform column alignment."""
    lines: list[str] = []
    if title:
        clean_title = strip_ansi(title)
        lines.append(clean_title)
        lines.append("=" * len(clean_title))
    if not rows:
        lines.append(empty_message)
        return "\n".join(lines)

    cols = len(headers)
    norm_rows: list[list[str]] = []
    for row in rows:
        cells = [
            single_line_cell(row[i] if i < len(row) else "", max_width=max_col_width)
            for i in range(cols)
        ]
        norm_rows.append(cells)

    widths = [len(str(h)) for h in headers]
    for r in norm_rows:
        for idx, cell in enumerate(r):
            widths[idx] = max(widths[idx], len(cell))

    header_line = " | ".join(f"{str(headers[i]):<{widths[i]}}" for i in range(cols))
    sep_line = "-+-".join("-" * widths[i] for i in range(cols))
    lines.append(header_line)
    lines.append(sep_line)
    for r in norm_rows:
        lines.append(" | ".join(f"{r[i]:<{widths[i]}}" for i in range(cols)))
    return "\n".join(lines)


def render_json(payload: Any) -> str:
    """Serialize structured JSON cleanly for --json CLI output."""
    return json.dumps(payload, indent=2, ensure_ascii=False)
