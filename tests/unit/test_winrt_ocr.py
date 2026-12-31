"""Tests for Inch 28 WinRT OCR (`read_screen_text`), RAG v2 & proactive memory consolidation."""

from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from jarvis.config.settings import VisionConfig, load_settings
from jarvis.core.event_bus import EventBus
from jarvis.core.events import MemoryConflictEvent, RagUpdatedEvent
from jarvis.memory.consolidation import ConsolidationPayload, ExtractedFact, MemoryConsolidator
from jarvis.memory.memory_manager import MemoryManager
from jarvis.memory.working_memory import WorkingMemory
from jarvis.rag.extractors import (
    IMAGE_EXTENSIONS,
    SUPPORTED_DOC_EXTENSIONS,
    chunk_sections,
    extract_document_sections,
)
from jarvis.rag.workspace import RagWorkspaceManager
from jarvis.tools.builtin import register_default_tools
from jarvis.tools.builtin.screen_vision import RawCapture
from jarvis.tools.builtin.winrt_ocr import ReadScreenTextArgs, ReadScreenTextTool, WinRtOcrBackend
from jarvis.tools.registry import ToolRegistry
from jarvis.workflows.templates import build_workflow_from_template


class _StubCaptureBackend:
    def __init__(self, *, title: str, process: str, locked: bool = False) -> None:
        self._title = title
        self._process = process
        self._locked = locked

    def is_workstation_locked(self) -> bool:
        return self._locked

    def capture_target(self, target: str) -> RawCapture:
        img = Image.new("RGB", (64, 32), color=(255, 255, 255))
        return RawCapture(
            rgb_bytes=img.tobytes(),
            width=64,
            height=32,
            target_label=target,
            window_title=self._title,
            process_name=self._process,
        )


def _build_minimal_pptx(path: Path, slides: list[str]) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for idx, slide_text in enumerate(slides, start=1):
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>{slide_text}</a:t>"
                "</a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
            )
            zf.writestr(f"ppt/slides/slide{idx}.xml", xml.encode("utf-8"))
    path.write_bytes(buf.getvalue())


async def test_read_screen_text_tool_privacy_and_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    ocr = WinRtOcrBackend(ocr_runner=lambda _p: "Invoice #4821\nTotal: Rs. 1,250")

    safe_tool = ReadScreenTextTool(
        capture_backend=_StubCaptureBackend(title="Notepad - budget.txt", process="notepad.exe"),  # type: ignore[arg-type]
        ocr_backend=ocr,
        vision_config=VisionConfig(),
    )
    res_ok = await safe_tool.execute(ReadScreenTextArgs(target="active_window"))
    assert res_ok.success is True
    assert "Invoice #4821" in res_ok.data["text"]
    assert res_ok.data["char_count"] > 10

    # Sensitive window MUST be blocked before OCR runs
    sensitive_tool = ReadScreenTextTool(
        capture_backend=_StubCaptureBackend(title="1Password Vault", process="1Password.exe"),  # type: ignore[arg-type]
        ocr_backend=ocr,
        vision_config=VisionConfig(),
    )
    res_blocked = await sensitive_tool.execute(ReadScreenTextArgs(target="active_window"))
    assert res_blocked.success is False
    assert "privacy guard" in (res_blocked.error or "").lower()

    # Registered cleanly inside default catalog
    reg = ToolRegistry()
    register_default_tools(reg, settings, lambda _r: None)
    assert reg.get("read_screen_text") is not None


async def test_rag_v2_ast_code_pptx_image_ocr_and_watched_folder_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.ensure_runtime_dirs()
    settings.memory.enable_embeddings = False

    docs_dir = settings.jarvis_home / "watched_docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    # Allow watched_docs inside security roots cleanly for test
    settings.security.allowed_roots.append(docs_dir.as_posix())
    settings.rag.watched_folders = [str(docs_dir)]

    # 1. Python AST & TypeScript symbol boundary extractors
    py_file = docs_dir / "sample_mod.py"
    py_file.write_text(
        '"""Module header comment."""\n\n'
        "def compute_tax(amount: float) -> float:\n"
        "    return amount * 0.18\n\n"
        "class InvoicePrinter:\n"
        "    def format_line(self) -> str:\n"
        '        return "ok"\n',
        encoding="utf-8",
    )
    py_sections = extract_document_sections(py_file)
    labels = [s.section_label for s in py_sections]
    assert "def compute_tax" in labels
    assert "class InvoicePrinter" in labels
    assert len(chunk_sections(py_sections, chunk_chars=500, overlap_chars=50)) >= 2

    ts_file = docs_dir / "helper.ts"
    ts_file.write_text(
        "export async function fetchOrder() { return 1; }\n"
        "export class OrderService { run() {} }\n",
        encoding="utf-8",
    )
    ts_labels = [s.section_label for s in extract_document_sections(ts_file)]
    assert "symbol fetchOrder" in ts_labels
    assert "symbol OrderService" in ts_labels

    # 2. PPTX slide extractor & Image OCR extractor
    pptx_file = docs_dir / "roadmap.pptx"
    _build_minimal_pptx(pptx_file, ["Q1 Architecture Goals", "Q2 Offline Voice"])
    pptx_sections = extract_document_sections(pptx_file)
    assert [s.section_label for s in pptx_sections] == ["Slide 1", "Slide 2"]
    assert "Offline Voice" in pptx_sections[1].text

    img_file = docs_dir / "whiteboard.png"
    Image.new("RGB", (32, 32), color=(255, 255, 255)).save(img_file)
    assert ".png" in IMAGE_EXTENSIONS and ".pptx" in SUPPORTED_DOC_EXTENSIONS

    bus = EventBus()
    rag_events: list[RagUpdatedEvent] = []
    bus.subscribe(RagUpdatedEvent, lambda e: rag_events.append(e))

    mgr = MemoryManager(settings, event_bus=bus)
    rag = RagWorkspaceManager(
        settings,
        db=mgr.db,
        embedder=mgr.embedder,
        event_bus=bus,
        image_ocr_fn=lambda p: f"Diagram text from {p.name}",
    )
    # Debounced watched folder sync indexes Python, TS, PPTX, and PNG image
    summary1 = await rag.sync_watched_folders(settle_delay_seconds=0.02)
    assert summary1.indexed_count == 4
    assert any(ev.operation == "reindex" for ev in rag_events)

    matches_ocr = await rag.search("Diagram text")
    assert any(m.filename == "whiteboard.png" for m in matches_ocr)

    matches_pptx = await rag.search("Offline Voice")
    assert any(
        m.filename == "roadmap.pptx" and m.section_label == "Slide 2" for m in matches_pptx
    )

    # Second sync with unchanged mtime does not re-index
    summary2 = await rag.sync_watched_folders(settle_delay_seconds=0.0)
    assert summary2.indexed_count == 0


async def test_proactive_rollover_consolidation_conflict_event_and_briefing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    settings = load_settings(env_file=tmp_path / ".env", anchor_caches=False)
    settings.ensure_runtime_dirs()
    settings.memory.enable_embeddings = False
    settings.memory.working_memory_max_turns = 8  # triggers rollover cleanly after eviction

    class _StubConsolidator(MemoryConsolidator):
        def __init__(self) -> None:
            self.calls = 0

        async def extract(
            self, transcript: str, *, prefer_offline: bool = False
        ) -> tuple[ConsolidationPayload | None, str]:
            _ = (transcript, prefer_offline)
            self.calls += 1
            return (
                ConsolidationPayload(
                    episode_summary="User discussed preferred city.",
                    topics=["preferences"],
                    facts=[
                        ExtractedFact(
                            key="favorite_tea",
                            value="masala chai",
                            category="preference",
                            confidence=0.92,
                        )
                    ],
                ),
                "stub",
            )

    bus = EventBus()
    conflicts: list[MemoryConflictEvent] = []
    bus.subscribe(MemoryConflictEvent, lambda e: conflicts.append(e))

    consolidator = _StubConsolidator()
    mm = MemoryManager(settings, event_bus=bus, consolidator=consolidator)
    # Record existing high-confidence fact -> subsequent contradictory remember emits conflict
    await mm.remember_fact(
        key="home_city", value="Chennai", category="identity", confidence=0.95
    )
    await mm.remember_fact(
        key="home_city", value="Coimbatore", category="identity", confidence=0.9
    )
    await asyncio.sleep(0.02)
    assert len(conflicts) == 1
    assert conflicts[0].old_value == "Chennai"
    assert conflicts[0].new_value == "Coimbatore"

    # WorkingMemory eviction triggers incremental micro-consolidation automatically
    for idx in range(14):
        await mm.record_turn(
            speaker=("user" if idx % 2 == 0 else "jarvis"),
            text=f"Conversation turn {idx}",
        )
    assert consolidator.calls >= 1
    assert mm.profile.get_fact("favorite_tea") is not None

    # Salience context contains preferences
    ctx = mm.build_session_context()
    assert "favorite_tea" in ctx
    assert "Coimbatore" in ctx

    # Verify morning briefing workflow template includes calendar & gmail steps
    wf = build_workflow_from_template("morning_briefing", settings)
    step_ids = [s.id for s in wf.steps]
    assert {"weather", "tasks", "calendar", "gmail", "briefing", "announce"} <= set(step_ids)


def test_working_memory_rollover_batch_helper() -> None:
    wm = WorkingMemory(max_turns=5)
    for i in range(7):
        wm.add_turn(speaker="user", text=f"Turn {i}")
    # 2 evicted so below min_turns=4
    assert wm.consume_rollover_batch(min_turns=4) == []
    for i in range(7, 10):
        wm.add_turn(speaker="jarvis", text=f"Turn {i}")
    batch = wm.consume_rollover_batch(min_turns=4)
    assert len(batch) == 5
    assert "User: Turn 0" in WorkingMemory.format_turns(batch)
    assert wm.consume_rollover_batch(min_turns=1) == []
