"""Calm, low-latency Qt 6 Native Desktop Control Panel (`--app`) for JARVIS."""

from jarvis.native_app.app import (
    JarvisNativeApp,
    create_native_engine,
    ensure_qt_application,
    resolve_native_qml_dir,
)
from jarvis.native_app.bridge import NativeBridge
from jarvis.native_app.hotkeys import GlobalHotkeyFilter, parse_hotkey
from jarvis.native_app.models import RecordListModel, TranscriptEntry, TranscriptListModel
from jarvis.native_app.tray import NativeTrayManager, build_studio_tray_icon

__all__ = [
    "GlobalHotkeyFilter",
    "JarvisNativeApp",
    "NativeBridge",
    "NativeTrayManager",
    "RecordListModel",
    "TranscriptEntry",
    "TranscriptListModel",
    "build_studio_tray_icon",
    "create_native_engine",
    "ensure_qt_application",
    "parse_hotkey",
    "resolve_native_qml_dir",
]
