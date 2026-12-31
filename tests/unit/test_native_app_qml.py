"""Offscreen Qt 6 QML compilation, font-scale, zero-dummy-text, and navigation tests."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from jarvis.config.settings import load_settings
from jarvis.native_app import (
    NativeBridge,
    create_native_engine,
    ensure_qt_application,
    resolve_native_qml_dir,
)


def test_qml_files_enforce_integer_pixelsize_and_calm_copy() -> None:
    qml_dir = resolve_native_qml_dir()
    qml_files = sorted(qml_dir.glob("*.qml"))
    assert len(qml_files) >= 24

    banned_tokens = (
        "ArcReactor",
        "font.pointSize",
        "lorem ipsum",
        "john@example.com",
        "Jane Doe",
    )
    decimal_pixel_re = re.compile(r"font\.pixelSize\s*:\s*\d+\.\d+")

    for qml in qml_files:
        text = qml.read_text(encoding="utf-8")
        assert not decimal_pixel_re.search(text), f"Fractional pixelSize found in {qml.name}"
        for tok in banned_tokens:
            assert tok not in text, f"Forbidden token '{tok}' found in {qml.name}"


def test_qml_loads_offscreen_with_zero_warnings_and_switches_tabs_and_themes(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = ensure_qt_application(["--offscreen"])
    settings = load_settings(anchor_caches=False)
    settings.ensure_runtime_dirs()

    bridge = NativeBridge(settings)
    warnings: list[str] = []
    engine, root = create_native_engine(bridge, warnings_sink=warnings)

    try:
        assert int(root.property("width")) == 1240
        assert int(root.property("height")) == 800
        assert root.property("trayActive") is False

        # Walk through all 7 tabs (Home + 6 Studio tabs), slide-over chat drawer, dark mode & back
        for idx in range(7):
            bridge.setActiveTab(idx)
            app.processEvents()
            assert bridge.activeTab == idx

        bridge.setConversationOpen(True)
        app.processEvents()
        assert bridge.conversationOpen is True

        bridge.setDarkMode(True)
        app.processEvents()
        assert bridge.isDark is True

        bridge.setDarkMode(False)
        app.processEvents()
        assert bridge.isDark is False

        # Exercise Ctrl+K Command Palette search & tab jump
        palette_items = bridge.searchCommandPalette("audio")
        assert any(item["actionType"] == "tab" and item["payload"] == "1" for item in palette_items)
        bridge.executeCommandPaletteItem("tab", "0")
        app.processEvents()
        assert bridge.activeTab == 0

        # Exercise queued confirmation modal display & step-2 phrase gate
        bridge._on_main_confirm_required(
            "req-qml-1",
            "delete_file",
            "restricted",
            "Move report.txt to Windows Recycle Bin",
            '{\n  "path": "D:/docs/report.txt"\n}',
            2,
            2,
            "Double check the filename before continuing.",
        )
        app.processEvents()
        assert bridge.hasPendingConfirmation is True
        assert bridge.pendingRiskTier == "restricted"

        bridge._on_main_confirm_resolved("req-qml-1")
        app.processEvents()
        assert bridge.hasPendingConfirmation is False

        # Exercise Security & Onboarding property bindings while loaded in QML
        from PySide6.QtCore import QObject

        bridge.setActiveTab(5)
        app.processEvents()
        for child in root.findChildren(QObject):
            if child.metaObject().className().startswith("SecurityMemoryTab"):
                child.setProperty("subTab", 1)
                break
        app.processEvents()
        bridge.setDarkMode(True)
        app.processEvents()
        bridge.setDarkMode(False)
        app.processEvents()
        bridge.setActiveTab(0)
        app.processEvents()

        # Exercise Inch 29 Mini-Orb toggle and RichResultCard delegate rendering
        assert bridge.miniOrbVisible is False
        bridge.toggleMiniOrb()
        app.processEvents()
        assert bridge.miniOrbVisible is True
        bridge.setMiniOrbVisible(False)
        app.processEvents()
        assert bridge.miniOrbVisible is False

        bridge._on_main_tool_activity(
            "result",
            "get_weather",
            True,
            "Chennai 31 C Clear",
            '{"location": "Chennai", "temperature_c": 31, "condition": "Clear"}',
        )
        app.processEvents()
        assert bridge.transcriptModel.rowCount() >= 1

        # Exercise Inch 30 Onboarding Wizard opening cleanly with zero QML warnings
        bridge.openOnboardingWizard()
        app.processEvents()

        # Exercise Feature Guide drawer (F1 / '?'), RichResultCard reminder date & UiConfirmDialog
        bridge.setGuideOpen(True)
        app.processEvents()
        bridge.askFeatureGuide("where can I change action tiers to 1?")
        app.processEvents()
        assert bridge.guideMessagesModel.rowCount() == 2

        bridge._on_main_tool_activity(
            "result",
            "add_reminder",
            True,
            "Reminder set",
            '{"title": "Call Mom", "trigger_at": "2026-12-30 09:00"}',
        )
        app.processEvents()
        bridge.setGuideOpen(False)
        app.processEvents()

        assert warnings == [], f"Unexpected QML warnings: {warnings}"
    finally:
        bridge.detach()
        engine.deleteLater()
        app.processEvents()
