"""Pure-Python & stdlib multi-format document extraction and provenance-aware chunking."""

from __future__ import annotations

import ast
import csv
import io
import re
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from defusedxml import ElementTree as ET

from jarvis.config.logging_setup import get_logger
from jarvis.core.native_accel import rs_module

logger = get_logger("jarvis.rag.extractors")

TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".txt",
        ".md",
        ".markdown",
        ".rst",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".log",
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".css",
        ".sql",
        ".ps1",
        ".sh",
        ".xml",
    }
)

SUPPORTED_DOC_EXTENSIONS: frozenset[str] = (
    TEXT_EXTENSIONS | {".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".bmp"}
)
IMAGE_EXTENSIONS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".bmp"})
CODE_EXTENSIONS: frozenset[str] = frozenset(
    {".py", ".ts", ".tsx", ".js", ".jsx", ".qml", ".ps1", ".rs", ".go"}
)
_CODE_SYMBOL_RE = re.compile(
    r"^(?:export\s+)?(?:async\s+)?(?:function|class|fn|func|component)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_PPTX_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")

_DEFAULT_MAX_BYTES = 25 * 1024 * 1024
_MD_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


class ExtractionError(RuntimeError):
    """Raised when a document cannot be decoded or safely parsed."""


@dataclass(frozen=True)
class ExtractedSection:
    """Single extracted document page or logical section preserving citation labels."""

    section_label: str
    text: str
    page_number: int | None = None


@dataclass(frozen=True)
class DocumentChunkDraft:
    """Chunk ready for SQLite storage and embedding generation."""

    chunk_index: int
    section_label: str
    page_number: int | None
    text: str


def is_supported_doc(path: Path) -> bool:
    """Return True if path has a supported RAG document extension."""
    return path.suffix.lower() in SUPPORTED_DOC_EXTENSIONS


def _clean_text(raw: str) -> str:
    lines = [line.rstrip() for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    normalized: list[str] = []
    blank_run = 0
    for line in lines:
        stripped = line.strip()
        if not stripped:
            blank_run += 1
            if blank_run <= 1 and normalized:
                normalized.append("")
            continue
        blank_run = 0
        normalized.append(stripped)
    return "\n".join(normalized).strip()


def _read_decoded_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_markdown(path: Path) -> list[ExtractedSection]:
    content = _read_decoded_text(path)
    sections: list[ExtractedSection] = []
    cur_label = "Overview"
    buf: list[str] = []

    for raw_line in content.splitlines():
        m = _MD_HEADING_RE.match(raw_line.strip())
        if m:
            body = _clean_text("\n".join(buf))
            if body:
                sections.append(ExtractedSection(section_label=cur_label, text=body))
            cur_label = m.group(2).strip()[:80] or "Section"
            buf = [raw_line.strip()]
        else:
            buf.append(raw_line)

    tail = _clean_text("\n".join(buf))
    if tail:
        sections.append(ExtractedSection(section_label=cur_label, text=tail))
    return sections


def _extract_csv_or_tsv(path: Path) -> list[ExtractedSection]:
    text = _read_decoded_text(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [[cell.strip() for cell in row] for row in reader if any(c.strip() for c in row)]
    if not rows:
        return []
    header = rows[0]
    sections: list[ExtractedSection] = []
    batch_size = 40
    data_rows = rows[1:] if len(rows) > 1 else rows
    for start in range(0, len(data_rows), batch_size):
        chunk_rows = data_rows[start : start + batch_size]
        lines: list[str] = []
        if len(rows) > 1:
            lines.append(" | ".join(header))
        lines.extend(" | ".join(r) for r in chunk_rows)
        label = f"Rows {start + 1}-{start + len(chunk_rows)}"
        cleaned = _clean_text("\n".join(lines))
        if cleaned:
            sections.append(ExtractedSection(section_label=label, text=cleaned))
    return sections


def _extract_pdf(path: Path) -> list[ExtractedSection]:
    try:
        import pypdf
    except ImportError as exc:
        raise ExtractionError(f"pypdf unavailable for PDF extraction: {exc}") from exc

    try:
        reader = pypdf.PdfReader(str(path))
        if reader.is_encrypted:
            try:
                res = reader.decrypt("")
            except Exception as exc:
                raise ExtractionError("Encrypted PDF cannot be read without password.") from exc
            if res == 0:
                raise ExtractionError("Encrypted PDF cannot be read without password.")
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Failed to parse PDF '{path.name}': {exc}") from exc

    sections: list[ExtractedSection] = []
    for idx, page in enumerate(reader.pages, start=1):
        with_err = ""
        try:
            with_err = page.extract_text() or ""
        except Exception as exc:
            logger.debug("pdf_page_extract_skipped", path=str(path), page=idx, error=repr(exc))
            continue
        cleaned = _clean_text(with_err)
        if cleaned:
            sections.append(
                ExtractedSection(
                    section_label=f"Page {idx}",
                    text=cleaned,
                    page_number=idx,
                )
            )
    return sections


def _validate_zip_limits(zf: zipfile.ZipFile, max_uncompressed_bytes: int) -> None:
    total = sum(max(0, info.file_size) for info in zf.infolist())
    if total > max_uncompressed_bytes:
        raise ExtractionError(
            f"Archive expanded size ({total} bytes) exceeds limit ({max_uncompressed_bytes} bytes)."
        )


def _extract_docx(path: Path, *, max_uncompressed_bytes: int) -> list[ExtractedSection]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _validate_zip_limits(zf, max_uncompressed_bytes)
            if "word/document.xml" not in zf.namelist():
                raise ExtractionError("Missing word/document.xml inside DOCX archive.")
            xml_bytes = zf.read("word/document.xml")
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Invalid DOCX file '{path.name}': {exc}") from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ExtractionError(f"Malformed DOCX XML in '{path.name}': {exc}") from exc

    ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    sections: list[ExtractedSection] = []
    current_label = "Document"
    paragraphs: list[str] = []

    for para in root.iter(f"{ns_w}p"):
        texts = [node.text for node in para.iter(f"{ns_w}t") if node.text]
        line = "".join(texts).strip()
        if not line:
            continue
        p_style = para.find(f".//{ns_w}pStyle")
        style_val = p_style.attrib.get(f"{ns_w}val", "") if p_style is not None else ""
        if "heading" in style_val.lower() and paragraphs:
            body = _clean_text("\n".join(paragraphs))
            if body:
                sections.append(ExtractedSection(section_label=current_label, text=body))
            current_label = line[:80]
            paragraphs = [line]
        else:
            if "heading" in style_val.lower() and not paragraphs:
                current_label = line[:80]
            paragraphs.append(line)

    tail = _clean_text("\n".join(paragraphs))
    if tail:
        sections.append(ExtractedSection(section_label=current_label, text=tail))
    return sections


def _col_ref_to_index(ref: str) -> int:
    col = 0
    for ch in ref:
        if "A" <= ch.upper() <= "Z":
            col = col * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return max(0, col - 1)


def _extract_xlsx(path: Path, *, max_uncompressed_bytes: int) -> list[ExtractedSection]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _validate_zip_limits(zf, max_uncompressed_bytes)
            names = set(zf.namelist())
            shared: list[str] = []
            if "xl/sharedStrings.xml" in names:
                ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in ss_root:
                    if not si.tag.endswith("si"):
                        continue
                    parts = [
                        elem.text or ""
                        for elem in si.iter()
                        if elem.tag.endswith("}t") or elem.tag == "t"
                    ]
                    shared.append("".join(parts))

            sheet_entries: list[tuple[str, str]] = []
            if "xl/workbook.xml" in names:
                wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                rel_map: dict[str, str] = {}
                if "xl/_rels/workbook.xml.rels" in names:
                    rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                    for rel in rels_root:
                        rid = rel.attrib.get("Id", "")
                        target = rel.attrib.get("Target", "").lstrip("/")
                        if target and not target.startswith("xl/"):
                            target = f"xl/{target}"
                        if rid and target:
                            rel_map[rid] = target
                ns_r = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                for idx, sh in enumerate(wb_root.iter(), start=1):
                    if not sh.tag.endswith("}sheet") and sh.tag != "sheet":
                        continue
                    sh_name = sh.attrib.get("name", f"Sheet{idx}").strip() or f"Sheet{idx}"
                    rid = sh.attrib.get(ns_r, "")
                    target = rel_map.get(rid) or f"xl/worksheets/sheet{len(sheet_entries) + 1}.xml"
                    if target in names:
                        sheet_entries.append((sh_name, target))

            if not sheet_entries:
                sheet_files = sorted(
                    n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
                )
                sheet_entries = [(Path(sf).stem, sf) for sf in sheet_files]

            sections: list[ExtractedSection] = []
            for sheet_name, target in sheet_entries:
                sh_root = ET.fromstring(zf.read(target))
                row_lines: list[str] = []
                for row in sh_root.iter():
                    if not row.tag.endswith("}row") and row.tag != "row":
                        continue
                    cells: dict[int, str] = {}
                    for c in row:
                        if not c.tag.endswith("}c") and c.tag != "c":
                            continue
                        ref = c.attrib.get("r", "A1")
                        col_idx = _col_ref_to_index(ref)
                        c_type = c.attrib.get("t", "")
                        val_text = ""
                        for child in c:
                            if child.tag.endswith("}v") or child.tag == "v":
                                raw_v = child.text or ""
                                if c_type == "s" and raw_v.isdigit():
                                    si_idx = int(raw_v)
                                    val_text = (
                                        shared[si_idx] if 0 <= si_idx < len(shared) else raw_v
                                    )
                                else:
                                    val_text = raw_v
                            elif (child.tag.endswith("}is") or child.tag == "is") and not val_text:
                                val_text = "".join(
                                    t.text or ""
                                    for t in child.iter()
                                    if t.tag.endswith("}t") or t.tag == "t"
                                )
                        if val_text.strip():
                            cells[col_idx] = val_text.strip()
                    if cells:
                        max_col = max(cells)
                        ordered = [cells.get(i, "") for i in range(max_col + 1)]
                        row_lines.append(" | ".join(ordered))
                cleaned = _clean_text("\n".join(row_lines))
                if cleaned:
                    sections.append(
                        ExtractedSection(section_label=f"Sheet: {sheet_name[:60]}", text=cleaned)
                    )
            return sections
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Invalid XLSX file '{path.name}': {exc}") from exc


def _extract_code_sections(path: Path) -> list[ExtractedSection]:
    raw = _read_decoded_text(path)
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ext = path.suffix.lower()

    if ext == ".py":
        try:
            tree = ast.parse(raw)
            ranges: list[tuple[str, int, int]] = []
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    ranges.append((f"def {node.name}", node.lineno, node.end_lineno or node.lineno))
                elif isinstance(node, ast.ClassDef):
                    ranges.append(
                        (f"class {node.name}", node.lineno, node.end_lineno or node.lineno)
                    )
            if ranges:
                sections: list[ExtractedSection] = []
                first_start = ranges[0][1]
                if first_start > 1:
                    preamble = _clean_text("\n".join(lines[: first_start - 1]))
                    if preamble:
                        sections.append(
                            ExtractedSection(section_label="Module header", text=preamble)
                        )
                for label, s_line, e_line in ranges:
                    block = _clean_text("\n".join(lines[s_line - 1 : e_line]))
                    if block:
                        sections.append(ExtractedSection(section_label=label, text=block))
                if sections:
                    return sections
        except SyntaxError:
            pass

    sections = []
    cur_label = f"Code ({path.name})"
    buf: list[str] = []
    for line in lines:
        m = _CODE_SYMBOL_RE.match(line.lstrip())
        if m:
            if buf:
                body = _clean_text("\n".join(buf))
                if body:
                    sections.append(ExtractedSection(section_label=cur_label, text=body))
            cur_label = f"symbol {m.group(1)}"[:80]
            buf = [line]
        else:
            buf.append(line)
    tail = _clean_text("\n".join(buf))
    if tail:
        sections.append(ExtractedSection(section_label=cur_label, text=tail))
    return sections


def _extract_pptx(path: Path, *, max_uncompressed_bytes: int) -> list[ExtractedSection]:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            _validate_zip_limits(zf, max_uncompressed_bytes)
            slide_entries: list[tuple[int, str]] = []
            for name in zf.namelist():
                m = _PPTX_SLIDE_RE.match(name)
                if m:
                    slide_entries.append((int(m.group(1)), name))
            slide_entries.sort(key=lambda item: item[0])
            sections: list[ExtractedSection] = []
            for idx, entry in slide_entries:
                root = ET.fromstring(zf.read(entry))
                texts = [
                    elem.text.strip()
                    for elem in root.iter()
                    if (elem.tag.endswith("}t") or elem.tag == "t")
                    and elem.text
                    and elem.text.strip()
                ]
                cleaned = _clean_text("\n".join(texts))
                if cleaned:
                    sections.append(
                        ExtractedSection(
                            section_label=f"Slide {idx}",
                            text=cleaned,
                            page_number=idx,
                        )
                    )
            return sections
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Invalid PPTX file '{path.name}': {exc}") from exc


def _extract_image_ocr(
    path: Path, *, ocr_fn: Callable[[Path], str] | None = None
) -> list[ExtractedSection]:
    if ocr_fn is None:
        from jarvis.tools.builtin.winrt_ocr import WinRtOcrBackend

        raw_text = WinRtOcrBackend().recognize_image_file(path)
    else:
        raw_text = ocr_fn(path)
    cleaned = _clean_text(raw_text)
    if not cleaned:
        return []
    return [ExtractedSection(section_label="Image OCR", text=cleaned)]


def extract_document_sections(
    path: Path,
    *,
    max_file_size_bytes: int = _DEFAULT_MAX_BYTES,
    image_ocr_fn: Callable[[Path], str] | None = None,
) -> list[ExtractedSection]:
    """Extract structured sections from a local file without native C extension risks."""
    if not path.exists() or not path.is_file():
        raise ExtractionError(f"File does not exist: {path}")
    size = path.stat().st_size
    if size > max_file_size_bytes:
        raise ExtractionError(
            f"File '{path.name}' ({size} bytes) exceeds limit ({max_file_size_bytes} bytes)."
        )

    ext = path.suffix.lower()
    if not is_supported_doc(path):
        raise ExtractionError(f"Unsupported file extension '{ext or '<none>'}'.")

    if ext == ".pdf":
        return _extract_pdf(path)
    zip_limit = max(max_file_size_bytes * 4, 50 * 1024 * 1024)
    if ext == ".docx":
        return _extract_docx(path, max_uncompressed_bytes=zip_limit)
    if ext == ".xlsx":
        return _extract_xlsx(path, max_uncompressed_bytes=zip_limit)
    if ext == ".pptx":
        return _extract_pptx(path, max_uncompressed_bytes=zip_limit)
    if ext in IMAGE_EXTENSIONS:
        return _extract_image_ocr(path, ocr_fn=image_ocr_fn)
    if ext in {".md", ".markdown"}:
        return _extract_markdown(path)
    if ext in {".csv", ".tsv"}:
        return _extract_csv_or_tsv(path)
    if ext in CODE_EXTENSIONS:
        return _extract_code_sections(path)

    cleaned = _clean_text(_read_decoded_text(path))
    if not cleaned:
        return []
    return [ExtractedSection(section_label="Body", text=cleaned)]


def _split_long_block(text: str, chunk_chars: int, overlap_chars: int) -> list[str]:
    if len(text) <= chunk_chars:
        return [text]

    rs = rs_module()
    if rs is not None:
        try:
            return list(rs.chunk_text_fast(text, chunk_chars, overlap_chars))
        except OSError:
            pass

    pieces: list[str] = []
    start = 0
    step_floor = max(80, chunk_chars - overlap_chars)
    total = len(text)

    while start < total:
        end = min(total, start + chunk_chars)
        if end < total:
            # Prefer clean break near paragraph, newline, sentence, or space
            min_cut = start + int(chunk_chars * 0.55)
            cut = -1
            for sep in ("\n\n", "\n", ". ", " "):
                pos = text.rfind(sep, min_cut, end)
                if pos > cut:
                    cut = pos + len(sep)
            if cut > start:
                end = cut
        chunk = text[start:end].strip()
        if chunk:
            pieces.append(chunk)
        if end >= total:
            break
        next_start = max(start + step_floor, end - overlap_chars)
        start = min(total, next_start)
    return pieces


def chunk_sections(
    sections: Sequence[ExtractedSection],
    *,
    chunk_chars: int = 900,
    overlap_chars: int = 160,
) -> list[DocumentChunkDraft]:
    """Split extracted sections into overlapping chunks while preserving citation labels."""
    drafts: list[DocumentChunkDraft] = []
    chunk_idx = 0
    effective_overlap = min(overlap_chars, max(0, chunk_chars // 2))
    for sec in sections:
        clean = _clean_text(sec.text)
        if not clean:
            continue
        for piece in _split_long_block(
            clean, chunk_chars=chunk_chars, overlap_chars=effective_overlap
        ):
            drafts.append(
                DocumentChunkDraft(
                    chunk_index=chunk_idx,
                    section_label=sec.section_label,
                    page_number=sec.page_number,
                    text=piece,
                )
            )
            chunk_idx += 1
    return drafts


__all__ = [
    "CODE_EXTENSIONS",
    "IMAGE_EXTENSIONS",
    "SUPPORTED_DOC_EXTENSIONS",
    "TEXT_EXTENSIONS",
    "DocumentChunkDraft",
    "ExtractedSection",
    "ExtractionError",
    "chunk_sections",
    "extract_document_sections",
    "is_supported_doc",
]
