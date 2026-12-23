"""PySide6 QML Desktop HUD, Floating Orb, Tray, and Global Hotkey package."""

from jarvis.gui.app import QML_DIR, JarvisGuiApp, create_qml_engine, run_gui_app
from jarvis.gui.bridge import (
    AuditListModel,
    JarvisBridge,
    MCPServerListItem,
    MCPServerListModel,
    MemoryListItem,
    MemoryListModel,
    PluginListItem,
    PluginListModel,
    TranscriptEntry,
    TranscriptListModel,
)
from jarvis.gui.hotkeys import GlobalHotkeyFilter, parse_hotkey
from jarvis.gui.tray import TrayManager, build_orb_icon

__all__ = [
    "QML_DIR",
    "AuditListModel",
    "GlobalHotkeyFilter",
    "JarvisBridge",
    "JarvisGuiApp",
    "MCPServerListItem",
    "MCPServerListModel",
    "MemoryListItem",
    "MemoryListModel",
    "PluginListItem",
    "PluginListModel",
    "TranscriptEntry",
    "TranscriptListModel",
    "TrayManager",
    "build_orb_icon",
    "create_qml_engine",
    "parse_hotkey",
    "run_gui_app",
]
